"""ASGI entrypoint: `uvicorn vidrezo.api.main:app`."""

from __future__ import annotations

import os

import boto3
from psycopg_pool import ConnectionPool

from vidrezo.api.app import create_app
from vidrezo.config import load_config
from vidrezo.ports import Ports, SqsJobQueue, SystemClock
from vidrezo.ports.mailer import Mail, Mailer


class ApiHasNoMailer(Mailer):
    """ADR 0002: the API never sends mail — a Mail Job does."""

    def send(self, mail: Mail) -> None:
        raise RuntimeError("the API must not send mail; enqueue a Mail Job")


def build_app():
    return create_app(
        pool=ConnectionPool(os.environ["VIDREZO_DATABASE_URL"], open=True),
        ports=Ports(
            clock=SystemClock(),
            mailer=ApiHasNoMailer(),
            queue=SqsJobQueue(
                client=boto3.client("sqs"),
                queue_url=os.environ["VIDREZO_QUEUE_URL"],
                dead_letter_queue_url=os.environ["VIDREZO_DEAD_LETTER_QUEUE_URL"],
            ),
        ),
        config=load_config(),
    )


app = build_app()
