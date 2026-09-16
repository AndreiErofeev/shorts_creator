"""ASGI entrypoint: `uvicorn vidrezo.api.main:app`."""

from __future__ import annotations

import os

import boto3
from psycopg_pool import ConnectionPool

from vidrezo.api.app import create_app
from vidrezo.config import load_config
from vidrezo.ports import Ports, S3BlobStore, SqsJobQueue, SystemClock
from vidrezo.ports.mailer import Mail, Mailer
from vidrezo.ports.media import Media, ProbeResult


class ApiHasNoMailer(Mailer):
    """ADR 0002: the API never sends mail — a Mail Job does."""

    def send(self, mail: Mail) -> None:
        raise RuntimeError("the API must not send mail; enqueue a Mail Job")


class ApiHasNoMedia(Media):
    """ffmpeg lives only on the worker image; the import Job's handler probes, not the API."""

    def probe(self, key: str) -> ProbeResult:
        raise RuntimeError("the API must not probe media; an import Job does")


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
            # Presigning (create_multipart_upload, presign_part) is local SigV4 math and S3
            # is one of the two endpoints ADR 0002 leaves the API — legal here, unlike Mailer.
            blob_store=S3BlobStore(
                client=boto3.client("s3"), bucket=os.environ["VIDREZO_MEDIA_BUCKET"]
            ),
            media=ApiHasNoMedia(),
        ),
        config=load_config(),
    )


app = build_app()
