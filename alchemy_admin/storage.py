"""File uploads: local directory or S3. The column keeps the generated file name."""

import mimetypes
import shutil
import uuid
from pathlib import Path
from typing import Any

IMAGES = (".png", ".jpg", ".jpeg", ".gif", ".webp")


class Storage:
    """Base class. Implement ``write``, ``delete`` and either ``path`` or ``url``."""

    def __init__(
        self,
        *,
        extensions: tuple[str, ...] = (*IMAGES, ".pdf"),
        max_size: int = 10 * 1024 * 1024,
        delete_orphaned: bool = False,
    ):
        self.extensions = tuple(e.lower() for e in extensions)
        self.max_size = max_size
        self.delete_orphaned = delete_orphaned  # remove files that were replaced or whose record is deleted

    def save(self, upload: Any) -> str:
        """Store a Starlette UploadFile under a random name. Raises ValueError."""
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in self.extensions:
            raise ValueError(", ".join(self.extensions))
        if upload.size is None or upload.size > self.max_size:
            raise ValueError(f"max {self.max_size // 1024} KB")
        name = uuid.uuid4().hex + suffix
        upload.file.seek(0)
        self.write(name, upload.file)
        return name

    def write(self, name: str, file: Any) -> None:
        raise NotImplementedError

    def path(self, name: str) -> Path | None:
        return None

    def url(self, name: str) -> str | None:
        return None

    def delete(self, name: str) -> None:
        raise NotImplementedError


class FileStorage(Storage):
    def __init__(self, directory: str | Path, **options: Any):
        super().__init__(**options)
        self.directory = Path(directory)

    def write(self, name: str, file: Any) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        with open(self.directory / name, "wb") as out:
            shutil.copyfileobj(file, out)

    def path(self, name: str) -> Path | None:
        """Path of a stored file; None for anything outside the directory."""
        path = (self.directory / name).resolve()
        inside = path.parent == self.directory.resolve()
        return path if inside and path.is_file() else None

    def delete(self, name: str) -> None:
        if path := self.path(name):
            path.unlink()


class S3Storage(Storage):
    """S3-compatible storage. Needs ``boto3`` unless a client is passed."""

    def __init__(self, bucket: str, *, prefix: str = "", client: Any = None, expires: int = 300, **options: Any):
        super().__init__(**options)
        if client is None:
            import boto3  # type: ignore[import-not-found]

            client = boto3.client("s3")
        self.bucket, self.prefix, self.client, self.expires = bucket, prefix, client, expires

    def write(self, name: str, file: Any) -> None:
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self.client.upload_fileobj(file, self.bucket, self.prefix + name, ExtraArgs={"ContentType": content_type})

    def url(self, name: str) -> str | None:
        params = {"Bucket": self.bucket, "Key": self.prefix + name}
        if not name.endswith(IMAGES):
            params["ResponseContentDisposition"] = "attachment"
        return self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=self.expires)

    def delete(self, name: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self.prefix + name)
