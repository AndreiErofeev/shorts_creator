"""In-memory, deterministic stand-ins for the ports the test suite needs."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from vidrezo.ports.blob_store import NoSuchUpload
from vidrezo.ports.mailer import Mail
from vidrezo.ports.media import ProbeResult
from vidrezo.ports.queue import QueueMessage


@dataclass
class FakeClock:
    moment: datetime = datetime(2026, 9, 16, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += timedelta(seconds=seconds)


@dataclass
class FakeMailer:
    sent: list[Mail] = field(default_factory=list)
    fail_with: Exception | None = None

    def send(self, mail: Mail) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(mail)

    def only(self) -> Mail:
        assert len(self.sent) == 1, f"expected exactly one mail, got {len(self.sent)}"
        return self.sent[0]


@dataclass
class _Enqueued:
    receipt: str
    body: dict[str, Any]
    in_flight: bool = False


@dataclass
class FakeJobQueue:
    messages: list[_Enqueued] = field(default_factory=list)
    dead_lettered: list[tuple[dict[str, Any], str]] = field(default_factory=list)
    visibility_extensions: list[tuple[str, int]] = field(default_factory=list)
    _receipts: itertools.count = field(default_factory=lambda: itertools.count(1))

    def enqueue(self, body: dict[str, Any]) -> None:
        self.messages.append(_Enqueued(receipt=f"receipt-{next(self._receipts)}", body=dict(body)))

    def receive(self, max_messages: int) -> list[QueueMessage]:
        available = [m for m in self.messages if not m.in_flight][:max_messages]
        for message in available:
            message.in_flight = True
        return [QueueMessage(receipt=m.receipt, body=dict(m.body)) for m in available]

    def extend_visibility(self, receipt: str, seconds: int) -> None:
        self.visibility_extensions.append((receipt, seconds))

    def ack(self, receipt: str) -> None:
        self.messages = [m for m in self.messages if m.receipt != receipt]

    def dead_letter(self, message: QueueMessage, reason: str) -> None:
        self.dead_lettered.append((dict(message.body), reason))
        self.ack(message.receipt)

    def redeliver_all(self) -> None:
        """SQS is at-least-once: hand every delivered message back a second time."""
        for message in self.messages:
            message.in_flight = False

    def bodies(self, kind: str | None = None) -> list[dict[str, Any]]:
        return [m.body for m in self.messages if kind is None or m.body.get("kind") == kind]


# --- Source Video (KAN-89) -----------------------------------------------------------


@dataclass
class FakeBlobStore:
    objects: dict[str, bytes] = field(default_factory=dict)
    multipart_uploads: dict[str, list[int]] = field(default_factory=dict)
    aborted: list[str] = field(default_factory=list)
    _upload_ids: itertools.count = field(default_factory=lambda: itertools.count(1))

    def put(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def create_multipart_upload(self, key: str) -> str:
        upload_id = f"upload-{next(self._upload_ids)}"
        self.multipart_uploads[upload_id] = []
        return upload_id

    def presign_part(self, key: str, upload_id: str, part_number: int) -> str:
        return f"https://fake-s3/{key}?uploadId={upload_id}&partNumber={part_number}"

    def list_parts(self, key: str, upload_id: str) -> list[int]:
        # Real S3 raises NoSuchUpload from ListParts once an upload is finalized or
        # aborted; complete_multipart_upload/abort_multipart_upload below both drop the
        # upload_id for exactly that reason, so this models the same failure.
        if upload_id not in self.multipart_uploads:
            raise NoSuchUpload(f"no such upload: {upload_id}")
        return sorted(self.multipart_uploads[upload_id])

    def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list[dict[str, Any]]
    ) -> None:
        del self.multipart_uploads[upload_id]
        self.objects[key] = b""

    def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        self.aborted.append(upload_id)
        del self.multipart_uploads[upload_id]

    def signed_download_url(self, key: str, *, expires_in: int) -> str:
        return f"https://fake-s3/{key}?expiresIn={expires_in}"

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def mark_parts_uploaded(self, upload_id: str, part_numbers: list[int]) -> None:
        """Test-only: simulate the browser having landed these parts with S3 directly."""
        self.multipart_uploads[upload_id] = sorted(
            set(self.multipart_uploads[upload_id]) | set(part_numbers)
        )


@dataclass
class FakeMedia:
    probed_duration_seconds: float = 60.0

    def probe(self, key: str) -> ProbeResult:
        return ProbeResult(duration_seconds=self.probed_duration_seconds)
