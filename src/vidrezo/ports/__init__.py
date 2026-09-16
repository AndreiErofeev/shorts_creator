"""The only places the system touches the outside world.

Three of the eight ports the spec names are defined here — the three the
magic-link path needs. The rest arrive with the slice that first needs them.
"""

from __future__ import annotations

from dataclasses import dataclass

from vidrezo.ports.clock import Clock, SystemClock
from vidrezo.ports.mailer import Mail, Mailer, SmtpMailer
from vidrezo.ports.queue import JobQueue, QueueMessage, SqsJobQueue

__all__ = [
    "Clock",
    "JobQueue",
    "Mail",
    "Mailer",
    "Ports",
    "QueueMessage",
    "SmtpMailer",
    "SqsJobQueue",
    "SystemClock",
]


@dataclass(frozen=True)
class Ports:
    clock: Clock
    mailer: Mailer
    queue: JobQueue
