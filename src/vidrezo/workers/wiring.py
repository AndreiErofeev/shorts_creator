"""Builds the real adapters from the environment. The only place env vars are read."""

from __future__ import annotations

import os

from psycopg_pool import ConnectionPool

from vidrezo.ports import Ports, SmtpMailer, SqsJobQueue, SystemClock


def build_pool() -> ConnectionPool:
    return ConnectionPool(os.environ["VIDREZO_DATABASE_URL"], min_size=1, max_size=2, open=True)


def build_ports() -> Ports:
    import boto3

    return Ports(
        clock=SystemClock(),
        mailer=SmtpMailer(
            host=os.environ["VIDREZO_SMTP_HOST"],
            port=int(os.environ.get("VIDREZO_SMTP_PORT", "587")),
            sender=os.environ["VIDREZO_MAIL_SENDER"],
            username=os.environ.get("VIDREZO_SMTP_USERNAME"),
            password=os.environ.get("VIDREZO_SMTP_PASSWORD"),
            starttls=os.environ.get("VIDREZO_SMTP_STARTTLS", "1") == "1",
        ),
        queue=SqsJobQueue(
            client=boto3.client("sqs"),
            queue_url=os.environ["VIDREZO_QUEUE_URL"],
            dead_letter_queue_url=os.environ["VIDREZO_DEAD_LETTER_QUEUE_URL"],
        ),
    )
