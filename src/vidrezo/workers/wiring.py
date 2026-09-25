"""Builds the real adapters from the environment. The only place env vars are read."""

from __future__ import annotations

import os

from psycopg_pool import ConnectionPool

from vidrezo.config import Config
from vidrezo.db import build_pool as build_db_pool
from vidrezo.ports import (
    FfmpegMedia,
    HttpTranscription,
    OpenRouterSegmentation,
    Ports,
    S3BlobStore,
    SmtpMailer,
    SqsJobQueue,
    SystemClock,
    YtDlpSourceFetch,
    reasoning_tokens_for,
    vendor_profile_from_config,
)


def build_pool() -> ConnectionPool:
    return build_db_pool(os.environ["VIDREZO_DATABASE_URL"], min_size=1, max_size=2)


def build_transcription(config: Config) -> HttpTranscription:
    import httpx

    profile = vendor_profile_from_config(config, config.setting("transcription", "active_vendor"))
    return HttpTranscription(
        profile=profile,
        # .get: every worker builds every port; only the Analysis worker needs this key.
        api_key=os.environ.get(profile.api_key_env, ""),
        client=httpx.Client(
            base_url=profile.base_url,
            timeout=config.setting("transcription", "request_timeout_seconds"),
        ),
    )


def build_segmentation(config: Config) -> OpenRouterSegmentation:
    import httpx

    model = config.setting("segmentation", "active_model")
    generator_tokens, critic_tokens, generator_max_tokens, critic_max_tokens = reasoning_tokens_for(
        table=config.setting("segmentation", "reasoning_tokens"), model=model
    )
    api_key_env = config.setting("segmentation", "api_key_env")
    return OpenRouterSegmentation(
        model=model,
        generator_reasoning_tokens=generator_tokens,
        critic_reasoning_tokens=critic_tokens,
        generator_max_tokens=generator_max_tokens,
        critic_max_tokens=critic_max_tokens,
        temperature=config.setting("segmentation", "temperature"),
        title_max_len=config.setting("segmentation", "title_max_len"),
        reason_max_len=config.setting("segmentation", "reason_max_len"),
        api_key_env=api_key_env,
        # .get: every worker builds every port; only the Analysis worker needs this key.
        api_key=os.environ.get(api_key_env, ""),
        client=httpx.Client(
            base_url=config.setting("segmentation", "base_url"),
            timeout=config.setting("segmentation", "request_timeout_seconds"),
        ),
    )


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
        media=FfmpegMedia(
            blob_store=blob_store,
            scene_adaptive_threshold=config.setting(
                "segmentation", "scene_snap_adaptive_threshold"
            ),
            scene_min_scene_len=config.setting("segmentation", "scene_snap_min_scene_len"),
            preview_poll_seconds=config.setting("preview", "heartbeat_poll_seconds"),
        ),
        source_fetch=YtDlpSourceFetch(blob_store=blob_store),
        transcription=build_transcription(config),
        segmentation=build_segmentation(config),
    )
