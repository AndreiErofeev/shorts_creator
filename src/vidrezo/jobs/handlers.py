from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from psycopg import Connection

from vidrezo.api import store as api_store
from vidrezo.config import Config
from vidrezo.domain.jobs import JobKind
from vidrezo.domain.source_video import part_count
from vidrezo.engine import mail
from vidrezo.engine import source_video as source_video_engine
from vidrezo.ports import Ports, SourceFetchRefused


@dataclass(frozen=True)
class JobContext:
    job_id: UUID
    attempt: int
    payload: dict[str, Any]
    message: dict[str, Any]  # queue body — carries what is never persisted, e.g. the raw token
    ports: Ports
    config: Config
    conn: Connection


JobHandler = Callable[[JobContext], None]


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


HANDLERS: dict[str, JobHandler] = {JobKind.MAIL: handle_mail, JobKind.IMPORT: handle_import}
