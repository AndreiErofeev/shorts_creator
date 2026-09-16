"""In-memory, deterministic stand-ins for the three ports this slice needs."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from vidrezo.ports.mailer import Mail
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
