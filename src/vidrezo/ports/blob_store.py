from __future__ import annotations

from dataclasses import dataclass
from typing import Any, BinaryIO, Protocol

from boto3.s3.transfer import TransferConfig
from botocore.exceptions import ClientError


class NoSuchUpload(Exception):
    """The multipart upload id no longer exists: it was already completed or aborted.

    Real S3 raises this (as a ClientError with code NoSuchUpload) from ListParts once a
    multipart upload is finalized — a resume issued after the fact must not surface that
    as a server error.
    """


class NonSeekableSource(Exception):
    """`put` was handed a source that cannot seek (repair cycle 1, blocker C).

    s3transfer's `upload_fileobj` only bounds memory to chunk size x concurrency for a
    SEEKABLE source (`UploadSeekableInputManager`). A non-seekable source falls back to
    `UploadNonSeekableInputManager`, whose `get_put_object_body` does
    `self._initial_data + fileobj.read()` for any body under the multipart threshold — an
    unbounded read that reinstates the exact full-materialization bug this ticket closes.
    Refusing loudly here beats buffering the whole file silently; no caller needs a
    non-seekable source to work.
    """


@dataclass(frozen=True)
class UploadPart:
    part_number: int
    url: str


class BlobStore(Protocol):
    def put(self, key: str, source: BinaryIO, *, content_type: str | None = None) -> None: ...

    def get(self, key: str) -> bytes: ...

    def create_multipart_upload(self, key: str) -> str: ...

    def presign_part(self, key: str, upload_id: str, part_number: int) -> str: ...

    def list_parts(self, key: str, upload_id: str) -> list[int]: ...

    def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list[dict[str, Any]]
    ) -> None: ...

    def abort_multipart_upload(self, key: str, upload_id: str) -> None: ...

    def signed_download_url(self, key: str, *, expires_in: int) -> str: ...

    def delete(self, key: str) -> None: ...


@dataclass(frozen=True)
class S3BlobStore:
    """S3 via the VPC gateway endpoint (ADR 0002): legal from `api` and from a worker alike.

    `create_multipart_upload`/`presign_part` are what the API calls, synchronously, from the
    create-Source-Video route. `complete_multipart_upload` and `probe` (FfmpegMedia) are real,
    potentially slow vendor calls that need ffmpeg, so KAN-89 runs them from the import Job's
    worker instead of blocking that request.
    """

    client: Any  # boto3 s3 client
    bucket: str
    presign_expires_in: int = 3600
    # KAN-116 repair cycle 1, blocker D: sourced from defaults.toml's server.blob_store
    # by main.py/workers/wiring.py, matching boto3's own TransferConfig.DEFAULTS so this
    # is a naming of the existing ceiling, not a retune of it — see put() below.
    multipart_threshold_bytes: int = 8 * 1024 * 1024
    multipart_chunksize_bytes: int = 8 * 1024 * 1024
    max_concurrency: int = 10

    def put(self, key: str, source: BinaryIO, *, content_type: str | None = None) -> None:
        # KAN-116: upload_fileobj (s3transfer's managed transfer), not put_object — a
        # single put_object PUT is capped at S3's 5 GiB per-request ceiling, exactly the
        # Source Video ceiling this stores, so a full-size import would sit right at that
        # boundary; upload_fileobj switches to multipart above its (default 8 MiB)
        # threshold and reads `source` a chunk at a time, so memory stays bounded by
        # chunk size x concurrency, not file size, up to S3's 5 TB multipart ceiling —
        # but only for a SEEKABLE source (s3transfer's UploadSeekableInputManager). A
        # non-seekable source falls back to UploadNonSeekableInputManager, which reads
        # the whole remaining body into memory unconditionally for anything under the
        # multipart threshold (repair cycle 1, blocker C) — reinstating exactly the bug
        # this ticket closes. The precondition below refuses that case loudly instead.
        if not getattr(source, "seekable", lambda: False)():
            raise NonSeekableSource(
                "S3BlobStore.put requires a seekable source — a non-seekable one would "
                "make s3transfer buffer the whole body in memory before uploading"
            )
        transfer_config = TransferConfig(
            multipart_threshold=self.multipart_threshold_bytes,
            multipart_chunksize=self.multipart_chunksize_bytes,
            max_concurrency=self.max_concurrency,
        )
        extra_args = {"ContentType": content_type} if content_type else None
        self.client.upload_fileobj(
            source, self.bucket, key, ExtraArgs=extra_args, Config=transfer_config
        )

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def create_multipart_upload(self, key: str) -> str:
        response = self.client.create_multipart_upload(Bucket=self.bucket, Key=key)
        return response["UploadId"]

    def presign_part(self, key: str, upload_id: str, part_number: int) -> str:
        return self.client.generate_presigned_url(
            "upload_part",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "UploadId": upload_id,
                "PartNumber": part_number,
            },
            ExpiresIn=self.presign_expires_in,
        )

    def _all_parts(self, key: str, upload_id: str) -> list[dict[str, Any]]:
        """Every part S3 has for this upload, paginated — real uploads can exceed one page."""
        parts: list[dict[str, Any]] = []
        marker: int | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Key": key, "UploadId": upload_id}
            if marker is not None:
                kwargs["PartNumberMarker"] = marker
            try:
                response = self.client.list_parts(**kwargs)
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") == "NoSuchUpload":
                    raise NoSuchUpload(str(error)) from error
                raise
            parts.extend(response.get("Parts", []))
            if not response.get("IsTruncated"):
                return parts
            marker = response.get("NextPartNumberMarker")

    def list_parts(self, key: str, upload_id: str) -> list[int]:
        return [part["PartNumber"] for part in self._all_parts(key, upload_id)]

    def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list[dict[str, Any]]
    ) -> None:
        # The port keeps list_parts to bare part numbers (see tests/fakes.py), so the ETag
        # each completed part needs is looked up here rather than threaded through the caller.
        etags = {part["PartNumber"]: part["ETag"] for part in self._all_parts(key, upload_id)}
        wanted = sorted({part["PartNumber"] for part in parts})
        self.client.complete_multipart_upload(
            Bucket=self.bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={
                "Parts": [{"PartNumber": number, "ETag": etags[number]} for number in wanted]
            },
        )

    def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        self.client.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=upload_id)

    def signed_download_url(self, key: str, *, expires_in: int) -> str:
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires_in
        )

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)
