"""Builds the real adapters from the environment. The only place env vars are read."""

from __future__ import annotations

import os

from psycopg_pool import ConnectionPool

from vidrezo.config import Config
from vidrezo.db import build_pool as build_db_pool
from vidrezo.ports import (
    FfmpegMedia,
    Ports,
    S3BlobStore,
    SmtpMailer,
    SqsJobQueue,
    SystemClock,
    YtDlpSourceFetch,
)


def build_pool() -> ConnectionPool:
    return build_db_pool(os.environ["VIDREZO_DATABASE_URL"], min_size=1, max_size=2)


def build_ports(config: Config) -> Ports:
    import boto3

    blob_store = S3BlobStore(
        client=boto3.client("s3"),
        bucket=os.environ["VIDREZO_MEDIA_BUCKET"],
        multipart_threshold_bytes=config.setting("blob_store", "multipart_threshold_bytes"),
        multipart_chunksize_bytes=config.setting("blob_store", "multipart_chunksize_bytes"),
        max_concurrency=config.setting("blob_store", "max_concurrency"),
    )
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
        blob_store=blob_store,
        media=FfmpegMedia(blob_store=blob_store),
        source_fetch=YtDlpSourceFetch(blob_store=blob_store),
    )
