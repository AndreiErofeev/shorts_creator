from __future__ import annotations

import socket
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, field_validator, model_validator

from vidrezo.api import store
from vidrezo.api.deps import get_config, get_current_account, get_pool, get_ports
from vidrezo.config import Config
from vidrezo.domain.import_url import (
    host_matches_platform,
    is_disallowed_address,
    url_host,
    url_scheme_is_allowed,
)
from vidrezo.domain.import_usage import exceeds_monthly_cap, month_bounds
from vidrezo.domain.jobs import JobKind
from vidrezo.domain.source_video import (
    LatestJob,
    exceeds_byte_limit,
    import_attempts_exhausted,
    part_count,
    stage_for,
)
from vidrezo.ports import NoSuchUpload, Ports

router = APIRouter(prefix="/source-videos")


class CreateSourceVideoRequest(BaseModel):
    kind: Literal["upload", "import"]
    rights_attested: bool
    filename: str | None = Field(default=None, min_length=1, max_length=255)
    declared_bytes: int | None = Field(default=None, gt=0)
    platform: str | None = None
    url: str | None = Field(default=None, min_length=1)

    @field_validator("rights_attested")
    @classmethod
    def must_be_attested(cls, value: bool) -> bool:
        if not value:
            raise ValueError("a rights attestation is required")
        return value

    @model_validator(mode="after")
    def kind_matches_its_own_fields(self) -> CreateSourceVideoRequest:
        """AC1: the same rights-attestation rule already covers both paths (the
        validator above runs regardless of kind) — this just keeps each kind's own
        fields from leaking into the other, the API-level mirror of D2's DB CHECK.
        """
        if self.kind == "upload":
            if self.filename is None or self.declared_bytes is None:
                raise ValueError("an upload requires filename and declared_bytes")
            if self.platform is not None or self.url is not None:
                raise ValueError("platform and url only apply to an import")
        else:
            if self.platform is None or self.url is None:
                raise ValueError("an import requires platform and url")
            if self.filename is not None or self.declared_bytes is not None:
                raise ValueError("filename and declared_bytes only apply to an upload")
        return self


def _presigned_parts(
    ports: Ports, *, key: str, upload_id: str, numbers: list[int]
) -> list[dict[str, Any]]:
    return [
        {"part_number": number, "url": ports.blob_store.presign_part(key, upload_id, number)}
        for number in numbers
    ]


def _get_owned_source_video(
    conn, *, source_video_id: UUID, account_id: UUID
) -> store.SourceVideoRow:
    row = store.get_source_video(conn, source_video_id=source_video_id)
    if row is None or row.account_id != account_id:
        raise HTTPException(status_code=404, detail="source_video_not_found")
    return row


@router.post("", status_code=201)
def create_source_video(
    request: CreateSourceVideoRequest,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    account_id, _email = account
    if request.kind == "upload":
        return _create_upload(request, pool=pool, ports=ports, config=config, account_id=account_id)
    return _create_import(request, pool=pool, ports=ports, config=config, account_id=account_id)


def _create_upload(
    request: CreateSourceVideoRequest,
    *,
    pool: ConnectionPool,
    ports: Ports,
    config: Config,
    account_id: UUID,
) -> dict[str, Any]:
    max_bytes = config.setting("source_video", "max_bytes")
    if exceeds_byte_limit(declared_bytes=request.declared_bytes, max_bytes=max_bytes):
        max_gb = max_bytes / (1024**3)
        message = config.public["copy"]["source_video"]["too_large"].format(max_gb=f"{max_gb:g}")
        raise HTTPException(status_code=422, detail=message)

    now = ports.clock.now()
    source_video_id = uuid4()
    key = f"source-videos/{source_video_id}/{request.filename}"
    upload_id = ports.blob_store.create_multipart_upload(key)
    part_size_bytes = config.public["source_video"]["part_size_bytes"]
    numbers = list(range(1, part_count(request.declared_bytes, part_size_bytes) + 1))

    try:
        with pool.connection() as conn:
            store.insert_source_video(
                conn,
                source_video_id=source_video_id,
                account_id=account_id,
                kind=request.kind,
                filename=request.filename,
                declared_bytes=request.declared_bytes,
                blob_key=key,
                upload_id=upload_id,
                now=now,
            )
    except Exception:
        # The multipart upload above is a real, billable S3 object with no row to make it
        # resumable, abortable or sweepable (AC7) if this row never lands — clean it up now
        # rather than leaving an orphan only a bucket lifecycle rule would eventually catch.
        # Best-effort: if the abort itself fails (real S3 NoSuchUpload/ClientError/network),
        # the original exception below must still be the one that propagates.
        try:
            ports.blob_store.abort_multipart_upload(key, upload_id)
        except Exception:
            pass
        raise

    return {
        "id": str(source_video_id),
        "stage": "receiving",
        "upload": {
            "key": key,
            "upload_id": upload_id,
            "parts": _presigned_parts(ports, key=key, upload_id=upload_id, numbers=numbers),
        },
    }


def _resolve_addresses(host: str) -> list[str]:
    """The one real DNS lookup this module makes — SSRF defence only (repair cycle 1,
    blocker 1 / R3): confirms a hostname that already passed the platform-host allowlist
    does not itself resolve into loopback/link-local/private/reserved space. Kept as a
    separate, monkeypatchable function (tests fake it — see test_source_video.py) rather
    than a full port: this is synchronous input validation on api's own request path, a
    narrow, deliberate exception to ADR 0002's "no outbound calls from api" rule, not the
    vendor egress SourceFetch exists to isolate.
    """
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def _reject_unsafe_import_url(request: CreateSourceVideoRequest, *, config: Config) -> None:
    """SSRF defence (repair cycle 1, blocker 1): R3 proved `platform="youtube"` with
    `url="http://169.254.169.254/latest/meta-data/iam/security-credentials/"` was
    accepted and stored verbatim — the importer's direct, unproxied egress (ADR
    0002/KAN-37) would then shell straight out to it. Four checks, cheapest first:
    scheme, a literal disallowed IP used as the host, the host's binding to the
    declared platform, and (needing a real lookup) the host not resolving inward.

    Known residual (repair cycle 2, filed as KAN-91 follow-up, not built here): yt-dlp
    following a redirect from an allowlisted platform host to a disallowed address
    would bypass this check entirely, since only the request's own URL is validated.
    Unproven — it depends on an open-redirect existing on an allowlisted platform — and
    deliberately not defended against by this slice.
    """
    message = config.public["copy"]["import"]["invalid_url"]
    if not url_scheme_is_allowed(request.url):
        raise HTTPException(status_code=422, detail=message)

    host = url_host(request.url)
    if is_disallowed_address(host or ""):
        raise HTTPException(status_code=422, detail=message)

    allowed_hosts = config.setting("import", "platform_hosts")[request.platform]
    if not host_matches_platform(host, allowed_hosts):
        raise HTTPException(status_code=422, detail=message)

    try:
        addresses = _resolve_addresses(host)
    except OSError as error:
        raise HTTPException(status_code=422, detail=message) from error
    if any(is_disallowed_address(address) for address in addresses):
        raise HTTPException(status_code=422, detail=message)


def _create_import(
    request: CreateSourceVideoRequest,
    *,
    pool: ConnectionPool,
    ports: Ports,
    config: Config,
    account_id: UUID,
) -> dict[str, Any]:
    supported = config.setting("import", "supported_platforms")
    if request.platform not in supported:
        message = config.public["copy"]["import"]["unsupported_platform"]
        raise HTTPException(status_code=422, detail=message)
    _reject_unsafe_import_url(request, config=config)

    now = ports.clock.now()
    source_video_id = uuid4()
    key = f"source-videos/{source_video_id}/import"

    with pool.connection() as conn:
        # KAN-115 made the real pool (vidrezo.db.build_pool) reset autocommit to False
        # on every checkout, so this is now a backstop rather than the primary defense
        # — kept because this function always owns the connection it just checked out
        # (no external caller to blame for handing in a bad one, unlike
        # insert_credit_entry), so making it a real transaction unconditionally costs
        # nothing, and because test_source_video.py's _ShortLockTimeoutPool test proxy
        # still deliberately hands this function a connection in autocommit=True (to run
        # its own SET lock_timeout first) and relies on this exact line to flip it back.
        conn.autocommit = False

        # Advisory lock (repair cycle 1, blocker 2 / R3): acquired BEFORE the capacity
        # read, held through the Job insert that becomes the *next* check's reservation,
        # released at commit — mirrors insert_credit_entry's lock-then-SUM pattern
        # (api/store.py) exactly, because under READ COMMITTED a check's own SUM sees
        # only committed rows, so two concurrent creates racing the same stale read would
        # otherwise both pass. Seed 1, not the ledger's seed 0, so imports and Credit
        # Ledger writes for the same account don't serialise against each other.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 1))", (str(account_id),))

        since, until = month_bounds(now)
        max_item_bytes = config.setting("source_video", "max_bytes")
        used_bytes = store.import_capacity_used_bytes(
            conn,
            account_id=account_id,
            since=since,
            until=until,
            max_item_bytes=max_item_bytes,
        )
        cap_bytes = config.setting("import", "monthly_cap_bytes")
        if exceeds_monthly_cap(used_bytes=used_bytes, cap_bytes=cap_bytes):
            message = config.public["copy"]["import"]["monthly_cap_exceeded"]
            raise HTTPException(status_code=422, detail=message)

        store.insert_source_video(
            conn,
            source_video_id=source_video_id,
            account_id=account_id,
            kind=request.kind,
            blob_key=key,
            platform=request.platform,
            source_url=request.url,
            now=now,
        )
        # No separate /complete step (AC1-8's flow is upload-only): the fetch itself is
        # the only work an import needs, so the Import Job is enqueued right here — never
        # charged (AC3), same `import` Job kind as the upload-finalize path (D1). This
        # insert is also what the *next* call's capacity read above will see as pending.
        job_id = store.insert_job(
            conn,
            kind=JobKind.IMPORT,
            payload={"source_video_id": str(source_video_id), "blob_key": key},
            reference_type="source_video",
            reference_id=source_video_id,
            idempotency_key=str(source_video_id),
            now=now,
        )

    ports.queue.enqueue({"job_id": str(job_id), "kind": str(JobKind.IMPORT)})
    return {"id": str(source_video_id), "stage": "received"}


@router.get("/{source_video_id}/upload")
def resume_upload(
    source_video_id: UUID,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    account_id, _email = account
    with pool.connection() as conn:
        row = _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
    if row.kind != "upload":
        raise HTTPException(status_code=404, detail="not_an_upload")

    try:
        completed = sorted(ports.blob_store.list_parts(row.blob_key, row.upload_id))
    except NoSuchUpload:
        # The upload was already finalized (or aborted) — real S3 raises NoSuchUpload from
        # ListParts once that happens. Nothing is left to resume.
        return {
            "completed_parts": [],
            "upload": {"key": row.blob_key, "upload_id": row.upload_id, "parts": []},
        }
    part_size_bytes = config.public["source_video"]["part_size_bytes"]
    total = part_count(row.declared_bytes, part_size_bytes)
    missing = [number for number in range(1, total + 1) if number not in completed]

    return {
        "completed_parts": completed,
        "upload": {
            "key": row.blob_key,
            "upload_id": row.upload_id,
            "parts": _presigned_parts(
                ports, key=row.blob_key, upload_id=row.upload_id, numbers=missing
            ),
        },
    }


@router.post("/{source_video_id}/complete", status_code=202)
def complete_source_video_upload(
    source_video_id: UUID,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, str]:
    account_id, _email = account
    now = ports.clock.now()
    with pool.connection() as conn:
        row = _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
        if row.kind != "upload":
            raise HTTPException(status_code=404, detail="not_an_upload")
        payload = {
            "source_video_id": str(row.id),
            "blob_key": row.blob_key,
            "upload_id": row.upload_id,
        }
        try:
            job_id = store.insert_job(
                conn,
                kind=JobKind.IMPORT,
                payload=payload,
                reference_type="source_video",
                reference_id=row.id,
                # One import per Source Video: a duplicate complete (browser retry, or the
                # eventual SQS-driven caller) collides on this key instead of minting a
                # second Job that would race the first one against real S3 (D1 / KAN-89).
                idempotency_key=str(row.id),
                # KAN-112: enforced where the attempt number is computed, so no race
                # between a check here and the insert can mint one past the cap.
                max_attempt=config.setting("source_video", "max_import_attempts"),
                now=now,
            )
        except store.AttemptCapReached:
            raise HTTPException(
                status_code=409,
                detail=config.public["copy"]["source_video"]["import_attempts_exhausted"],
            ) from None

    ports.queue.enqueue({"job_id": str(job_id), "kind": str(JobKind.IMPORT), **payload})
    return {"status": "accepted"}


@router.get("/{source_video_id}")
def read_source_video(
    source_video_id: UUID,
    pool: ConnectionPool = Depends(get_pool),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    account_id, _email = account
    with pool.connection() as conn:
        row = _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
        latest_job = store.latest_job_for(conn, reference_type="source_video", reference_id=row.id)
        latest_analysis_job = store.latest_analysis_job_for_source_video(
            conn, source_video_id=row.id
        )
        latest_import = store.latest_import_for(conn, source_video_id=row.id)

    message = row.receive_failed_reason
    if message is None and import_attempts_exhausted(
        latest_import=latest_import,
        max_attempts=config.setting("source_video", "max_import_attempts"),
    ):
        message = config.public["copy"]["source_video"]["import_attempts_exhausted"]

    stage = stage_for(
        latest_job=LatestJob(status=latest_job.status) if latest_job else None,
        duration_seconds=row.duration_seconds,
        receive_failed_reason=row.receive_failed_reason,
        latest_analysis_job=(
            LatestJob(status=latest_analysis_job.status) if latest_analysis_job else None
        ),
    )
    return {
        "id": str(row.id),
        "stage": stage,
        "stage_label": config.public["stages"][stage],
        "duration_seconds": row.duration_seconds,
        "message": message,
        "language": row.language,
    }


class UpdateSourceVideoRequest(BaseModel):
    language: str


@router.patch("/{source_video_id}")
def update_source_video(
    source_video_id: UUID,
    request: UpdateSourceVideoRequest,
    pool: ConnectionPool = Depends(get_pool),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    """The creator's language correction (D2). Only codes the UI offers are accepted."""
    if request.language not in config.public["source_video_language"]["options"]:
        raise HTTPException(
            status_code=422, detail=config.public["copy"]["source_video_language"]["unsupported"]
        )
    account_id, _email = account
    with pool.connection() as conn:
        row = _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
        store.update_source_video_language(
            conn, source_video_id=row.id, language=request.language
        )
    return {"id": str(row.id), "language": request.language}
