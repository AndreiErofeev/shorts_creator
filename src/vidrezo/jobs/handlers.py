from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from psycopg import Connection

from vidrezo.config import Config
from vidrezo.domain.jobs import JobKind
from vidrezo.engine import mail
from vidrezo.ports import Ports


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


HANDLERS: dict[str, JobHandler] = {JobKind.MAIL: handle_mail}
