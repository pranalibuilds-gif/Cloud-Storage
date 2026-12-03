import asyncio
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol
from urllib.parse import quote

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings, get_settings

PREVIEWABLE_MIME_TYPES = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf"}
)
_MISSING_OBJECT_CODES = {"404", "NoSuchKey", "NotFound"}


class StorageError(RuntimeError):
    pass


@dataclass(frozen=True)
class ObjectMetadata:
    content_length: int
    etag: str | None


class StorageClient(Protocol):
    def generate_presigned_put(
        self,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        expires_in: int = 900,
    ) -> str: ...

    def generate_presigned_get(
        self,
        storage_key: str,
        filename: str,
        mime_type: str,
        inline: bool = False,
        expires_in: int = 300,
    ) -> str: ...

    async def head_object(self, storage_key: str) -> ObjectMetadata | None: ...

    async def delete_object(self, storage_key: str) -> bool: ...


class S3StorageClient:
    def __init__(
        self,
        settings: Settings | None = None,
        client: BaseClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.bucket = self.settings.s3_bucket
        self.client = client or boto3.client(
            "s3",
            endpoint_url=self.settings.s3_endpoint_url,
            region_name=self.settings.s3_region,
            aws_access_key_id=self.settings.s3_access_key_id,
            aws_secret_access_key=self.settings.s3_secret_access_key.get_secret_value(),
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": self.settings.s3_addressing_style},
            ),
        )

    def generate_presigned_put(
        self,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        expires_in: int = 900,
    ) -> str:
        try:
            return self.client.generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": storage_key,
                    "ContentType": content_type,
                    "ContentLength": size_bytes,
                },
                ExpiresIn=expires_in,
                HttpMethod="PUT",
            )
        except BotoCoreError as error:
            raise StorageError("Unable to create a presigned upload URL") from error

    def generate_presigned_get(
        self,
        storage_key: str,
        filename: str,
        mime_type: str,
        inline: bool = False,
        expires_in: int = 300,
    ) -> str:
        normalized_mime = mime_type.split(";", maxsplit=1)[0].strip().lower()
        can_preview_inline = inline and normalized_mime in PREVIEWABLE_MIME_TYPES
        disposition = "inline" if can_preview_inline else "attachment"
        safe_filename = filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
        fallback_name = re.sub(r"[^A-Za-z0-9._-]", "_", safe_filename) or "download"
        encoded_name = quote(safe_filename, safe="")
        content_disposition = (
            f"{disposition}; filename=\"{fallback_name}\"; filename*=UTF-8''{encoded_name}"
        )
        response_type = normalized_mime if can_preview_inline else "application/octet-stream"
        try:
            return self.client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": storage_key,
                    "ResponseContentDisposition": content_disposition,
                    "ResponseContentType": response_type,
                },
                ExpiresIn=expires_in,
                HttpMethod="GET",
            )
        except BotoCoreError as error:
            raise StorageError("Unable to create a presigned download URL") from error

    async def head_object(self, storage_key: str) -> ObjectMetadata | None:
        try:
            response = await asyncio.to_thread(
                self.client.head_object,
                Bucket=self.bucket,
                Key=storage_key,
            )
        except ClientError as error:
            error_response = error.response
            code = str(error_response.get("Error", {}).get("Code", ""))
            status_code = error_response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in _MISSING_OBJECT_CODES or status_code == 404:
                return None
            raise StorageError("Unable to inspect the uploaded object") from error
        except BotoCoreError as error:
            raise StorageError("Unable to inspect the uploaded object") from error

        return ObjectMetadata(
            content_length=int(response["ContentLength"]),
            etag=response.get("ETag"),
        )

    async def delete_object(self, storage_key: str) -> bool:
        try:
            await asyncio.to_thread(
                self.client.delete_object,
                Bucket=self.bucket,
                Key=storage_key,
            )
            return True
        except ClientError as error:
            error_response = error.response
            code = str(error_response.get("Error", {}).get("Code", ""))
            status_code = error_response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in _MISSING_OBJECT_CODES or status_code == 404:
                return True
            raise StorageError("Unable to delete the stored object") from error
        except BotoCoreError as error:
            raise StorageError("Unable to delete the stored object") from error


@lru_cache
def get_storage_client() -> StorageClient:
    return S3StorageClient()
