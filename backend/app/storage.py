from __future__ import annotations

import hashlib
import mimetypes
import os
import shutil
from pathlib import Path
from uuid import uuid4

from flask import current_app

from .errors import ProcessingUnavailableError, ValidationError


class StorageError(Exception):
    pass


class StorageBackend:
    name = "base"

    def __init__(self, config):
        self.config = config
        self.bucket = config.get("STORAGE_BUCKET", "tuniradio-audio")

    def create_key(self, audio_id: str, filename: str) -> str:
        suffix = Path(filename).suffix.lower()
        if len(suffix) > 10 or not suffix.replace(".", "").isalnum():
            suffix = ""
        return f"audio/{audio_id}/{uuid4().hex}{suffix}"

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        raise NotImplementedError

    def head(self, key: str) -> dict:
        raise NotImplementedError

    def download_to(self, key: str, destination: Path) -> None:
        raise NotImplementedError

    def delete(self, key: str) -> None:
        raise NotImplementedError

    def presigned_put(self, key: str, content_type: str, expires: int) -> str | None:
        return None

    def presigned_get(self, key: str, expires: int) -> str | None:
        return None


class LocalStorage(StorageBackend):
    name = "local"

    def __init__(self, config):
        super().__init__(config)
        self.root = Path(config["LOCAL_STORAGE_DIR"]).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        candidate = (self.root / key).resolve()
        if self.root not in candidate.parents and candidate != self.root:
            raise ValidationError("Invalid storage key.")
        return candidate

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)

    def head(self, key: str) -> dict:
        path = self._path(key)
        if not path.is_file():
            raise StorageError("Object not found.")
        return {
            "size": path.stat().st_size,
            "content_type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        }

    def download_to(self, key: str, destination: Path) -> None:
        path = self._path(key)
        if not path.is_file():
            raise StorageError("Object not found.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.is_file():
            path.unlink()


class S3Storage(StorageBackend):
    name = "s3"

    def __init__(self, config):
        super().__init__(config)
        import boto3
        from botocore.config import Config as BotoConfig

        self.bucket = config["STORAGE_BUCKET"]
        self.client = boto3.client(
            "s3",
            endpoint_url=config.get("S3_ENDPOINT_URL") or None,
            region_name=config.get("S3_REGION") or "us-east-1",
            aws_access_key_id=config.get("S3_ACCESS_KEY_ID"),
            aws_secret_access_key=config.get("S3_SECRET_ACCESS_KEY"),
            config=BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path" if config.get("S3_FORCE_PATH_STYLE", True) else "virtual"},
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        extra = {"ContentType": content_type} if content_type else {}
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, **extra)

    def head(self, key: str) -> dict:
        try:
            obj = self.client.head_object(Bucket=self.bucket, Key=key)
        except Exception as exc:  # botocore ClientError
            raise StorageError("Object not found or inaccessible.") from exc
        return {
            "size": int(obj.get("ContentLength", 0)),
            "content_type": obj.get("ContentType") or "application/octet-stream",
        }

    def download_to(self, key: str, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(self.bucket, key, str(destination))

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def presigned_put(self, key: str, content_type: str, expires: int) -> str:
        return self.client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires,
        )

    def presigned_get(self, key: str, expires: int) -> str:
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires,
        )


def get_storage() -> StorageBackend:
    backend = (current_app.config.get("STORAGE_BACKEND") or "local").lower()
    if backend == "local":
        return current_app.extensions.get("tuniradio_storage") or LocalStorage(current_app.config)
    if backend == "s3":
        if not current_app.config.get("S3_ACCESS_KEY_ID") or not current_app.config.get("S3_SECRET_ACCESS_KEY"):
            raise ProcessingUnavailableError("S3-compatible storage is not configured.")
        return current_app.extensions.get("tuniradio_storage") or S3Storage(current_app.config)
    raise ProcessingUnavailableError(f"Unsupported storage backend: {backend}")


def init_storage(app) -> None:
    backend = (app.config.get("STORAGE_BACKEND") or "local").lower()
    if backend == "local":
        app.extensions["tuniradio_storage"] = LocalStorage(app.config)
    elif backend == "s3":
        # Lazy construction: S3 credentials may be absent in local/test environments.
        if app.config.get("S3_ACCESS_KEY_ID") and app.config.get("S3_SECRET_ACCESS_KEY"):
            app.extensions["tuniradio_storage"] = S3Storage(app.config)
    else:
        app.logger.warning("Unknown STORAGE_BACKEND=%s", backend)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
