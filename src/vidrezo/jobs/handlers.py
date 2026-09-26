from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection

from vidrezo.api import store as api_store
from vidrezo.config import Config
from vidrezo.domain import candidate as candidate_domain
from vidrezo.domain.jobs import JobKind
from vidrezo.domain.magic_link import expiry
from vidrezo.domain.source_video import part_count
from vidrezo.engine import analysis as analysis_engine
from vidrezo.engine import mail
from vidrezo.engine import segmentation as segmentation_engine
from vidrezo.engine import source_video as source_video_engine
from vidrezo.ports import (
    Ports,
    PreviewProxyEncode,
    PreviewProxyFailed,
    PreviewProxySpec,
    SourceFetchRefused,
    Word,
)
from vidrezo.ports.segmentation import (
    CritiqueResult,
    MalformedSegmentationResponse,
    Segmentation,
    SegmentationResult,
    TranscriptLine,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobContext:
    job_id: UUID
    attempt: int
    payload: dict[str, Any]
    message: dict[str, Any]  # queue body — carries what is never persisted, e.g. the raw token
    ports: Ports
    config: Config
    conn: Connection
    # Re-extends the queue message's visibility. A handler whose work can outlast
    # server.jobs.visibility_seconds calls it between steps, or a second worker sees the
    # message, finds the Job RUNNING, and acks it away (KAN-93: one call per chunk).
    heartbeat: Callable[[], None] = lambda: None


JobHandler = Callable[[JobContext], None]


def record_vendor_cost(context: JobContext, microcents: int) -> None:
    """Adds a paid vendor call to this attempt's cost and commits it at once, so a later
    failure in the same attempt cannot roll back what was already spent."""
    if microcents:
        api_store.add_job_vendor_cost(context.conn, job_id=context.job_id, microcents=microcents)
        context.conn.commit()


@dataclass(frozen=True)
class MeteredSegmentation:
    """KAN-123: the Segmentation port as a handler sees it -- each call's reported cost,
    malformed-but-billed ones included, is recorded on the attempt via
    `record_vendor_cost`. Any Job kind that segments wraps its port in this."""

    inner: Segmentation
    context: JobContext

    def segment(self, **kwargs: Any) -> SegmentationResult:
        return self._metered(self.inner.segment, **kwargs)

    def critique(self, **kwargs: Any) -> CritiqueResult:
        return self._metered(self.inner.critique, **kwargs)

    def _metered(self, call: Callable[..., Any], **kwargs: Any) -> Any:
        try:
            result = call(**kwargs)
        except MalformedSegmentationResponse as error:
            record_vendor_cost(self.context, error.vendor_cost_microcents)
            raise
        record_vendor_cost(self.context, result.vendor_cost_microcents)
        return result


def handle_mail(context: JobContext) -> None:
    mail.send_sign_in_mail(
        mailer=context.ports.mailer,
        config=context.config,
        email=context.message["email"],
        token=context.message["token"],
        has_account=context.message["has_account"],
    )


def handle_import(context: JobContext) -> None:
    """The one `import` Job kind, branching on the Source Video's own origin (D1): an
    upload-origin row still finalizes its multipart upload and probes it (KAN-89's path,
    unchanged); an import-origin row fetches the platform URL instead. Both converge on
    the same record_probe_result write and the same stage_for terminal states — there is
    still exactly one `import` Job kind, not a sixth.
    """
    source_video_id = UUID(context.payload["source_video_id"])
    row = api_store.get_source_video(context.conn, source_video_id=source_video_id)

    if row.kind == "upload":
        _handle_upload_finalize(context, row)
    else:
        _handle_platform_fetch(context, row)


def _handle_upload_finalize(context: JobContext, row: api_store.SourceVideoRow) -> None:
    expected_part_count = part_count(
        row.declared_bytes, context.config.public["source_video"]["part_size_bytes"]
    )
    outcome = source_video_engine.complete_and_probe(
        blob_store=context.ports.blob_store,
        media=context.ports.media,
        config=context.config,
        key=context.payload["blob_key"],
        upload_id=context.payload["upload_id"],
        expected_part_count=expected_part_count,
    )
    api_store.record_probe_result(
        context.conn,
        source_video_id=row.id,
        duration_seconds=outcome.duration_seconds,
        receive_failed_reason=outcome.receive_failed_reason,
    )


def _handle_platform_fetch(context: JobContext, row: api_store.SourceVideoRow) -> None:
    now = context.ports.clock.now()
    try:
        result = source_video_engine.fetch_and_probe(
            source_fetch=context.ports.source_fetch,
            config=context.config,
            url=row.source_url,
            blob_key=row.blob_key,
        )
    except SourceFetchRefused as refusal:
        # D4: a refused import is a soft success, not a raised exception — the runner
        # must mark the Job SUCCEEDED, same as a too-long upload, so the creator sees the
        # configured "upload instead" copy (AC4) rather than a bare receive_failed with
        # no message (what a raised exception here would produce — see TestImportRefusal).
        api_store.insert_import_attempt(
            context.conn,
            source_video_id=row.id,
            account_id=row.account_id,
            platform=row.platform,
            client=refusal.client,
            outcome="refused",
            bytes_fetched=0,
            now=now,
        )
        api_store.record_probe_result(
            context.conn,
            source_video_id=row.id,
            duration_seconds=None,
            receive_failed_reason=context.config.public["copy"]["import"]["refused"],
        )
        return

    # Repair cycle 1, blocker 2/should-fix 5: the fetch itself succeeded (outcome stays
    # "succeeded" — this is not a platform refusal, so it must not pollute AC7's per-
    # platform bot-wall signal), but fetch_and_probe may still have found the result over
    # the 5 GB/3-hour Source Video limits, in which case receive_failed_reason carries
    # that message and the Source Video reaches receive_failed exactly like an oversized
    # or overlong upload does.
    if result.receive_failed_reason is not None:
        # Repair cycle 2: the fetch already `put` the object at row.blob_key (the port
        # writes it before returning, same as YtDlpSourceFetch) — reject it here and
        # nothing would ever remove it, a permanent storage leak. fetch_and_probe (the
        # engine) knows the verdict but is ports-only-by-parameter and has no blob_store
        # of its own; this handler is what already owns context.ports, so the cleanup
        # belongs here, not there. Same precedent and same best-effort swallow as
        # _create_upload's multipart-abort (api/routes/source_video.py:128-138): if the
        # delete itself fails, the rejection this cleanup is a side effect of must still
        # be what gets recorded below.
        try:
            context.ports.blob_store.delete(row.blob_key)
        except Exception:
            pass

    api_store.insert_import_attempt(
        context.conn,
        source_video_id=row.id,
        account_id=row.account_id,
        platform=row.platform,
        client=result.client,
        outcome="succeeded",
        bytes_fetched=result.bytes_fetched,
        now=now,
    )
    api_store.record_probe_result(
        context.conn,
        source_video_id=row.id,
        duration_seconds=result.duration_seconds,
        receive_failed_reason=result.receive_failed_reason,
    )


def handle_analysis(context: JobContext) -> None:
    """Transcribes the Analysis's Source Video, one chunk at a time, then segments it
    (KAN-94). Each paid transcript chunk commits with its cost on this attempt's Job row
    before the next vendor call, so a failure on chunk N leaves chunks 0..N-1 cached and
    paid-for — a retry (a new Analysis, `retry_of` the failed one) copies them over and
    calls the vendor only for what is missing, and the failed attempt still records what
    it spent. The segmentation phase (`_segment_analysis`) only starts once every chunk
    is transcribed and committed, since Candidates rank globally across all of them. The
    Source Video's preview proxy (ADR 0005) encodes alongside all of it.
    """
    conn = context.conn
    analysis = api_store.get_analysis(conn, analysis_id=UUID(context.payload["analysis_id"]))
    source_video = api_store.get_source_video(conn, source_video_id=analysis.source_video_id)
    proxy = _start_preview_proxy(context, source_video)
    try:
        _transcribe_and_segment(context, analysis, source_video)
        if proxy is not None:
            _finish_preview_proxy(context, source_video, analysis, proxy)
    finally:
        if proxy is not None:
            proxy.cancel()


PREVIEW_PROXY_CONTENT_TYPE = "video/mp4"


def _start_preview_proxy(
    context: JobContext, source_video: api_store.SourceVideoRow
) -> PreviewProxyEncode | None:
    """ADR 0005: one proxy per Source Video, encoded alongside transcription and
    segmentation. None when an earlier Analysis already made it, or when the encode could
    not even start -- a missing proxy never fails the Analysis."""
    if source_video.preview_proxy_key is not None:
        return None
    preview = context.config.setting("preview")
    max_encode_seconds = (
        preview["max_encode_floor_seconds"]
        + source_video.duration_seconds * preview["max_encode_seconds_per_source_second"]
    )
    try:
        return context.ports.media.start_preview_proxy(
            source_video.blob_key,
            spec=PreviewProxySpec(
                width=preview["width"],
                height=preview["height"],
                video_bitrate_bps=preview["video_bitrate_bps"],
                audio_bitrate_bps=preview["audio_bitrate_bps"],
                gop_seconds=preview["gop_seconds"],
                x264_preset=preview["x264_preset"],
                audio_channels=preview["audio_channels"],
                bufsize_multiplier=preview["bufsize_multiplier"],
                input_stall_timeout_seconds=preview["input_stall_timeout_seconds"],
                max_encode_seconds=max_encode_seconds,
            ),
        )
    except Exception:
        log.warning("preview proxy did not start for %s", source_video.id, exc_info=True)
        return None


def _finish_preview_proxy(
    context: JobContext,
    source_video: api_store.SourceVideoRow,
    analysis: api_store.AnalysisRow,
    proxy: PreviewProxyEncode,
) -> None:
    """Only the encode's own failure or timeout means "preview unavailable"; anything else
    out of `wait` (a heartbeat error) propagates like any other handler error. Each
    Analysis uploads under its own key and the set-once write picks the winner, so a proxy
    already being range-read is never overwritten."""
    try:
        proxy.wait(heartbeat=context.heartbeat)
    except PreviewProxyFailed:
        log.warning("preview proxy failed for %s", source_video.id, exc_info=True)
        return
    conn = context.conn
    current = api_store.get_source_video(conn, source_video_id=source_video.id)
    conn.commit()
    if current.preview_proxy_key is not None:
        return
    key = f"preview-proxies/{source_video.id}/{analysis.id}.mp4"
    try:
        with proxy.open() as output:
            context.ports.blob_store.put(key, output, content_type=PREVIEW_PROXY_CONTENT_TYPE)
    except Exception:
        log.warning("preview proxy upload failed for %s", source_video.id, exc_info=True)
        return
    recorded = api_store.record_preview_proxy(conn, source_video_id=source_video.id, key=key)
    conn.commit()
    if not recorded:
        try:
            context.ports.blob_store.delete(key)
        except Exception:
            log.warning("could not delete unused preview proxy %s", key, exc_info=True)


def _transcribe_and_segment(
    context: JobContext,
    analysis: api_store.AnalysisRow,
    source_video: api_store.SourceVideoRow,
) -> None:
    conn = context.conn
    source_video_retention_days, _clip_days = api_store.retention_for_account(
        conn, account_id=analysis.account_id
    )
    windows = analysis_engine.plan_chunks(
        config=context.config, duration_seconds=source_video.duration_seconds
    )
    cached = api_store.transcript_chunk_windows(conn, analysis_id=analysis.id)
    if not cached and analysis.retry_of is not None:
        api_store.copy_transcript_chunks(
            conn, from_analysis_id=analysis.retry_of, to_analysis_id=analysis.id
        )
        conn.commit()
        cached = api_store.transcript_chunk_windows(conn, analysis_id=analysis.id)
    if any(windows[index : index + 1] != [window] for index, window in cached.items()):
        # The chunk plan changed since those chunks were paid for (a retuned byte cap or
        # encode): keeping them would leave gaps or overlaps nobody asked for.
        api_store.delete_transcript_chunks(conn, analysis_id=analysis.id)
        conn.commit()
        cached = {}

    for chunk_index, window in enumerate(windows):
        if chunk_index in cached:
            continue
        context.heartbeat()
        # Re-read per chunk: the creator may correct the language mid-Analysis, and a
        # language detected on chunk 0 is the hint for every later chunk.
        language = api_store.get_source_video(conn, source_video_id=source_video.id).language
        chunk = analysis_engine.transcribe_chunk(
            media=context.ports.media,
            transcription=context.ports.transcription,
            config=context.config,
            key=source_video.blob_key,
            window=window,
            language_hint=language,
        )
        now = context.ports.clock.now()
        api_store.insert_transcript_chunk(
            conn,
            analysis_id=analysis.id,
            chunk_index=chunk_index,
            start_seconds=chunk.start_seconds,
            end_seconds=chunk.end_seconds,
            language=chunk.language,
            words=[{"text": w.text, "start": w.start, "end": w.end} for w in chunk.words],
            vendor_cost_microcents=chunk.vendor_cost_microcents,
            cost_source=chunk.cost_source,
            job_id=context.job_id,
            now=now,
            expires_at=expiry(now, source_video_retention_days * 86_400),
        )
        api_store.add_job_vendor_cost(
            conn, job_id=context.job_id, microcents=chunk.vendor_cost_microcents
        )
        if chunk.language:
            api_store.record_detected_language(
                conn, source_video_id=source_video.id, language=chunk.language
            )
        conn.commit()

    _segment_analysis(context, analysis)


def _segment_analysis(context: JobContext, analysis: api_store.AnalysisRow) -> None:
    """Segmentation phase: one Segmentation call per transcript chunk (all of them
    already cached/committed by the loop above), the guard chain (KAN-95, D6 order),
    Candidates ranked globally across chunks (spec-mvp.md: "Chunks rank globally"), an
    optional critic pass per Candidate (D3, off by default), then persisted in one
    transaction. Idempotent the same way the transcript cache is: guarded on
    `analysis.model` (D13 fix 3) -- a marker `record_segmentation_params` writes
    unconditionally, including on a zero-Candidate outcome, in the same transaction as
    the Candidate inserts below, so a transport failure mid-phase leaves no marker (a
    retry re-segments) but a completed phase, even one that persisted zero Candidates,
    is never re-run and never re-pays the vendor. The old guard
    (`candidates_for_analysis(...)`) was fooled by exactly that zero-Candidate case,
    since an empty list is falsy.

    KAN-95/D6 order: match (per chunk, below) -> word snap -> duration clamp -> overlap
    dedupe over every chunk's Candidates together -> global top-N (`rank_globally`, so
    the shortfall count stays honest) -> critic (re-word-snapped if it moved a
    boundary) -> pause snap -> scene-change snap. Any post-truncation nudge
    (critic/pause/scene) that would break the duration window or reintroduce an
    overlap against any OTHER Candidate's current span -- already finalized
    (higher-score) or not yet processed (lower-score, D9 repair) -- is reverted,
    recorded as reverted in `guard_moves`, never dropped (D6/D9) -- only guard 1/2/3,
    pre-truncation, can drop a Candidate outright.
    """
    conn = context.conn
    if analysis.model is not None:
        return

    found = _find_candidates(
        context,
        analysis,
        lo_seconds=analysis.clip_lo_seconds,
        hi_seconds=analysis.clip_hi_seconds,
        reserved_spans=[],
    )

    # Settled failed (refunded) by another observer while this attempt ran: its result
    # is discarded, or the creator gets Candidates for free next to a retry CTA.
    # terminal.settle takes the same row lock before counting Candidates.
    if not api_store.lock_analysis_if_confirmed(conn, analysis_id=analysis.id):
        conn.rollback()
        return

    _insert_candidates(context, analysis, found, first_rank=1)

    # Written unconditionally -- even on a zero-Candidate outcome (D4) -- in the same
    # transaction as the Candidate inserts above. This is the idempotency marker (D13
    # fix 3), not just provenance: it is what `analysis.model is not None` checks
    # above before ever calling the vendor again, and it is how the Candidates route
    # can say "Segmentation ran, 0 of N" instead of leaving the creator wondering.
    api_store.record_segmentation_params(
        conn,
        analysis_id=analysis.id,
        model=found.model,
        prompt_version=found.prompt_version,
        critic_enabled=found.critic_enabled,
    )
    conn.commit()


@dataclass(frozen=True)
class _FoundCandidates:
    ranked: list[tuple[segmentation_engine.GuardedCandidate, dict[str, Any] | None]]
    model: str
    prompt_version: str
    critic_enabled: bool


def _find_candidates(
    context: JobContext,
    analysis: api_store.AnalysisRow,
    *,
    lo_seconds: int,
    hi_seconds: int,
    reserved_spans: list[tuple[float, float]],
) -> _FoundCandidates:
    """Every vendor call of the Candidate-finding phase, shared by the Analysis Job and
    the Segmentation Re-run (KAN-105): reads the cached transcript only, persists
    nothing. `reserved_spans` are Candidates already decided (kept/rejected): nothing
    overlapping one is proposed again, and no nudge may move onto one."""
    conn = context.conn
    segmentation = MeteredSegmentation(context.ports.segmentation, context)
    source_video = api_store.get_source_video(conn, source_video_id=analysis.source_video_id)
    chunks = api_store.transcript_chunks(conn, analysis_id=analysis.id)
    language = source_video.language or ""
    words_per_line = context.config.setting("segmentation", "words_per_line")
    critic_enabled = context.config.setting("segmentation", "critic_enabled")
    model = context.config.setting("segmentation", "active_model")
    prompt_version = context.config.setting("segmentation", "prompt_version")
    quote_match_threshold = context.config.setting("segmentation", "quote_match_threshold")
    title_max_len = context.config.setting("segmentation", "title_max_len")
    reason_max_len = context.config.setting("segmentation", "reason_max_len")
    pad_seconds = context.config.setting("segmentation", "word_snap_pad_seconds")
    # review r2 nit: a dedicated tunable, not word_snap_pad_seconds reused a second
    # time for a conceptually different guard -- retuning guard 1's own pad no longer
    # silently changes guard 4's too.
    pause_pad_seconds = context.config.setting("segmentation", "pause_snap_pad_seconds")
    duration_clamp_retries = context.config.setting("segmentation", "duration_clamp_retries")
    pause_min_gap_seconds = context.config.setting("segmentation", "pause_snap_min_gap_seconds")
    pause_max_shift_seconds = context.config.setting("segmentation", "pause_snap_max_shift_seconds")
    scene_window_seconds = context.config.setting("segmentation", "scene_snap_window_seconds")

    malformed_retries = context.config.setting("segmentation", "malformed_retries")
    all_candidates: list[segmentation_engine.MatchedCandidate] = []
    words_by_chunk: dict[int, list[Word]] = {}
    for chunk in chunks:
        # review r3 nit: sorted once, here -- the single point a chunk's words enter
        # both line-building and the whole guard chain -- so every domain helper that
        # scans `words` in list order (`_word_containing` chief among them) can assume
        # chronological order without each one re-defending against a vendor response
        # that (implausibly, but not by contract) comes back out of order.
        words = sorted(
            (Word(text=w["text"], start=w["start"], end=w["end"]) for w in chunk.words),
            key=lambda w: w.start,
        )
        words_by_chunk[chunk.chunk_index] = words
        lines = segmentation_engine.build_lines(words, words_per_line=words_per_line)
        # D11 (repair cycle 2): a malformed/unparseable response for this chunk is
        # re-asked up to malformed_retries times; still malformed, this chunk
        # contributes zero Candidates and the phase continues (spec-mvp.md :233 --
        # an Analysis fails only when it ends with zero usable Candidates overall). A
        # transport/vendor error (anything else) is not caught here -- it propagates,
        # failing this whole Job attempt; nothing has been persisted yet (insertion
        # only happens below, after every chunk and the global ranking are done), so
        # the retry redoes the phase from scratch with no duplicates.
        matched: list[segmentation_engine.MatchedCandidate] = []
        for attempt in range(malformed_retries + 1):
            # Same reasoning as the transcription loop above: one Segmentation call
            # can outlast server.jobs.visibility_seconds (900s default) on its own,
            # so this phase re-extends visibility per call, retries included.
            context.heartbeat()
            if not lines:
                matched = []
                break
            # D13 fix 1: only the port call itself is inside this try/except --
            # matching (segmentation_engine.match_candidates, below, outside it) is
            # this feature's own domain logic, not vendor output, and must fail
            # loudly like any other engine bug rather than being silently
            # reclassified as "the vendor sent bad data".
            try:
                result = segmentation.segment(
                    lines=[
                        TranscriptLine(line.index, line.start, line.end, line.text)
                        for line in lines
                    ],
                    language=language,
                    lo_seconds=lo_seconds,
                    hi_seconds=hi_seconds,
                    candidate_count=analysis.candidate_count,
                )
            except MalformedSegmentationResponse:
                matched = []
                if attempt == malformed_retries:
                    break
                continue
            matched = segmentation_engine.match_candidates(
                result.candidates,
                lines=lines,
                flat_words=words,
                chunk_index=chunk.chunk_index,
                quote_match_threshold=quote_match_threshold,
                title_max_len=title_max_len,
                reason_max_len=reason_max_len,
            )
            break
        all_candidates.extend(matched)

    # KAN-95/D6: word snap -> duration clamp (dropping what still doesn't fit) ->
    # overlap dedupe (also the seam-dedupe mechanism, spec-mvp.md :229), across every
    # chunk's Candidates together, before global top-N truncates -- AC3's shortfall
    # count must reflect what guards actually dropped, not what truncation happened to
    # keep.
    guarded_candidates = segmentation_engine.apply_pre_rank_guards(
        all_candidates,
        words_by_chunk=words_by_chunk,
        pad_seconds=pad_seconds,
        lo_seconds=lo_seconds,
        hi_seconds=hi_seconds,
        duration_clamp_retries=duration_clamp_retries,
        source_duration_seconds=source_video.duration_seconds,
    )
    guarded_candidates = [
        g
        for g in guarded_candidates
        if not _overlaps_any(g.start_seconds, g.end_seconds, reserved_spans)
    ]
    ranked = segmentation_engine.rank_globally(
        guarded_candidates, candidate_count=analysis.candidate_count
    )

    # D9 repair: `current_spans[i]` is Candidate `ranked[i]`'s own CURRENT span --
    # its pre-nudge guarded span until it's this Candidate's turn, its fully-nudged
    # final span afterward. Every guard call below checks its nudge against every
    # OTHER index's current span (D9: "finalized or not yet processed"), not only the
    # higher-score ones already locked in -- so a higher-score Candidate's own nudge
    # that would land on a lower-score Candidate's still-untouched span is rejected up
    # front, instead of leaving the lower Candidate to discover the collision later
    # with nothing of its own left to revert.
    current_spans: list[tuple[float, float]] = [(c.start_seconds, c.end_seconds) for c in ranked]
    persisted: list[tuple[segmentation_engine.GuardedCandidate, dict[str, Any] | None]] = []
    for index, candidate in enumerate(ranked):
        words = words_by_chunk[candidate.chunk_index]
        current = candidate
        critic_verdict = None
        other_spans = [
            *reserved_spans,
            *(span for i, span in enumerate(current_spans) if i != index),
        ]
        if critic_enabled:
            context.heartbeat()
            # D11: a critic error keeps the Candidate with its generator boundaries
            # unchanged, not discarded -- unlike the generator above, this is not
            # narrowed to malformed-content errors, since ADR 0003 treats the critic
            # as purely additive (off by default; extend-only when on), so its own
            # failure -- of any kind -- can never cost a Candidate that already stood
            # on its own.
            try:
                # The critic sees the guard-adjusted boundaries as "original", not the
                # raw match -- it may only extend further from where the Candidate
                # already stands after word snap/duration clamp.
                as_matched = dataclasses.replace(
                    current.candidate,
                    start_seconds=current.start_seconds,
                    end_seconds=current.end_seconds,
                )
                verdict = segmentation_engine.critique_candidate(
                    segmentation=segmentation,
                    words=words,
                    candidate=as_matched,
                    language=language,
                    words_per_line=words_per_line,
                    quote_match_threshold=quote_match_threshold,
                    title_max_len=title_max_len,
                    reason_max_len=reason_max_len,
                )
                # review r1 MAJOR: `verdict` only encodes the critic's own extend-only
                # decision -- it has no way to know whether apply_boundary_nudge then
                # rejected that proposal for colliding with another Candidate or
                # breaking the duration window. Derive the persisted critic_verdict
                # from what was actually accepted (the guard_moves entries this exact
                # call appends), not from `verdict` alone, so it can never claim an
                # extension that never actually landed.
                pre_critic_move_count = len(current.guard_moves)
                current = segmentation_engine.apply_boundary_nudge(
                    current,
                    "critic",
                    verdict.start_seconds,
                    verdict.end_seconds,
                    words=words,
                    lo_seconds=lo_seconds,
                    hi_seconds=hi_seconds,
                    other_spans=other_spans,
                )
                critic_moves = current.guard_moves[pre_critic_move_count:]
                critic_verdict = verdict.as_provenance()
                if any(move.get("reverted") for move in critic_moves):
                    critic_verdict["reverted"] = True
                    critic_verdict["start_extended"] = False
                    critic_verdict["end_extended"] = False
            except Exception as error:
                critic_verdict = {"error": True, "reason": str(error)[:200]}

        pause_start, pause_end, _ = candidate_domain.snap_to_pause(
            current.start_seconds,
            current.end_seconds,
            words,
            min_gap_seconds=pause_min_gap_seconds,
            max_shift_seconds=pause_max_shift_seconds,
            pad_seconds=pause_pad_seconds,
        )
        current = segmentation_engine.apply_boundary_nudge(
            current,
            "pause_snap",
            pause_start,
            pause_end,
            words=words,
            lo_seconds=lo_seconds,
            hi_seconds=hi_seconds,
            other_spans=other_spans,
        )

        # D7: opened once per Candidate boundary pair (start window, end window), not
        # once per Analysis -- KAN-95 brief S3's own measured recommendation at this
        # window size.
        start_window = (
            max(0.0, current.start_seconds - scene_window_seconds),
            current.start_seconds + scene_window_seconds,
        )
        end_window = (
            max(0.0, current.end_seconds - scene_window_seconds),
            current.end_seconds + scene_window_seconds,
        )
        # review r3 BLOCKER: scene-snap is the same kind of additive, optional
        # refinement as the critic (ADR 0003 -- a pure nudge that can never drop a
        # Candidate on its own) -- a transient adapter failure (network blip on the
        # signed URL, opencv/PySceneDetect erroring on a window) must not fail the
        # whole Analysis after word-snap/duration-clamp/dedupe/pause-snap already
        # produced a usable Candidate (spec-mvp.md :233). Keep the Candidate at its
        # pre-scene-snap boundaries and record the failure in guard_moves, same shape
        # as the critic's own error record, and continue -- never re-raise.
        try:
            scene_start, scene_end = context.ports.media.scene_cuts(
                source_video.blob_key, windows=[start_window, end_window]
            )
        except Exception as error:
            current = dataclasses.replace(
                current,
                guard_moves=[
                    *current.guard_moves,
                    {"guard": "scene_snap", "error": True, "reason": str(error)[:200]},
                ],
            )
        else:
            scene_new_start = candidate_domain.snap_to_scene(
                current.start_seconds, scene_start.cuts
            )
            scene_new_end = candidate_domain.snap_to_scene(current.end_seconds, scene_end.cuts)
            current = segmentation_engine.apply_boundary_nudge(
                current,
                "scene_snap",
                scene_new_start,
                scene_new_end,
                words=words,
                lo_seconds=lo_seconds,
                hi_seconds=hi_seconds,
                other_spans=other_spans,
                always_record=True,  # D7: CPU cost is recorded whether or not it moved.
                extra_by_boundary={
                    "start": {"cpu_s": round(scene_start.cpu_seconds, 4)},
                    "end": {"cpu_s": round(scene_end.cpu_seconds, 4)},
                },
            )

        current_spans[index] = (current.start_seconds, current.end_seconds)
        persisted.append((current, critic_verdict))

    return _FoundCandidates(
        ranked=persisted,
        model=model,
        prompt_version=prompt_version,
        critic_enabled=critic_enabled,
    )


def _overlaps_any(start: float, end: float, spans: list[tuple[float, float]]) -> bool:
    return any(start < other_end and other_start < end for other_start, other_end in spans)


def _insert_candidates(
    context: JobContext,
    analysis: api_store.AnalysisRow,
    found: _FoundCandidates,
    *,
    first_rank: int,
) -> None:
    now = context.ports.clock.now()
    for rank, (current, critic_verdict) in enumerate(found.ranked, start=first_rank):
        matched = current.candidate
        api_store.insert_candidate(
            context.conn,
            candidate_id=uuid4(),
            analysis_id=analysis.id,
            chunk_index=matched.chunk_index,
            rank=rank,
            start_line_idx=matched.start_line_idx,
            end_line_idx=matched.end_line_idx,
            title=matched.title,
            reason=matched.reason,
            score=matched.score,
            start_quote=matched.start_quote,
            end_quote=matched.end_quote,
            start_seconds=current.start_seconds,
            end_seconds=current.end_seconds,
            match_start_ratio=matched.match_start_ratio,
            match_end_ratio=matched.match_end_ratio,
            snap=segmentation_engine.summarize_guard_moves(current.guard_moves),
            model=found.model,
            prompt_version=found.prompt_version,
            critic_verdict=critic_verdict,
            guard_moves=current.guard_moves,
            job_id=context.job_id,
            now=now,
        )


def handle_segmentation_rerun(context: JobContext) -> None:
    """KAN-105: a fresh proposed set from the Analysis's cached transcript -- no
    transcription call, no Credit. Kept and rejected Candidates (and whatever hangs off
    them) are never touched: only still-proposed ones are replaced, in the same
    transaction that inserts the new set. Finding nothing replaces nothing; the runner
    then settles this Job failed, which gives the allowance back."""
    conn = context.conn
    analysis = api_store.get_analysis(conn, analysis_id=UUID(context.payload["analysis_id"]))
    if (
        analysis is None
        or api_store.get_source_video(conn, source_video_id=analysis.source_video_id) is None
    ):
        return  # taken down meanwhile: zero Candidates, so the runner settles it failed
    found = _find_candidates(
        context,
        analysis,
        lo_seconds=context.payload["lo_seconds"],
        hi_seconds=context.payload["hi_seconds"],
        reserved_spans=api_store.decided_candidate_spans(conn, analysis_id=analysis.id),
    )
    if not found.ranked:
        conn.rollback()
        return
    # Re-read under the Analysis row lock: a Keep landing mid-run is honoured, not undone.
    api_store.lock_analysis_row(conn, analysis_id=analysis.id)
    decided = api_store.decided_candidate_spans(conn, analysis_id=analysis.id)
    found = dataclasses.replace(
        found,
        ranked=[
            (current, verdict)
            for current, verdict in found.ranked
            if not _overlaps_any(current.start_seconds, current.end_seconds, decided)
        ],
    )
    if not found.ranked:
        conn.rollback()
        return
    api_store.delete_proposed_candidates(conn, analysis_id=analysis.id)
    first_rank = api_store.max_candidate_rank(conn, analysis_id=analysis.id) + 1
    _insert_candidates(context, analysis, found, first_rank=first_rank)
    conn.commit()


HANDLERS: dict[str, JobHandler] = {
    JobKind.MAIL: handle_mail,
    JobKind.IMPORT: handle_import,
    JobKind.ANALYSIS: handle_analysis,
    JobKind.SEGMENTATION_RERUN: handle_segmentation_rerun,
}
