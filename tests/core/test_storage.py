from __future__ import annotations

from pathlib import Path

import pytest

from core.storage import (
    LocalStorage,
    S3Storage,
    StorageConfigError,
    StorageError,
    build_storage_from_env,
    load_s3_config,
)


class FakeS3Client:
    def __init__(self) -> None:
        self.puts: list[dict] = []
        self.deletes: list[dict] = []
        self.presigned: list[dict] = []

    def put_object(self, **kwargs):
        body = kwargs.get("Body")
        data = body.read() if hasattr(body, "read") else body
        self.puts.append({**kwargs, "Body": data})
        return {}

    def delete_object(self, **kwargs):
        self.deletes.append(kwargs)
        return {}

    def generate_presigned_url(
        self, client_method, *, Params=None, ExpiresIn=None, **kwargs
    ):
        self.presigned.append(
            {
                "method": client_method,
                "Params": Params,
                "ExpiresIn": ExpiresIn,
            }
        )
        params = Params or {}
        return (
            f"https://cdn.example.com/{params.get('Key')}"
            f"?X-Amz-Expires={ExpiresIn}&X-Amz-Signature=fake"
        )


def test_local_storage_saves_atomically_and_deletes(tmp_path):
    storage = LocalStorage(tmp_path / "img")
    src = tmp_path / "processed.tmp"
    src.write_bytes(b"processed-bytes")
    stored = storage.save(src, "abc.jpg", content_type="image/jpeg")
    assert stored.name == "abc.jpg"
    assert stored.url == "/media/abc.jpg"
    assert storage.url_for("abc.jpg") == "/media/abc.jpg"
    dst = tmp_path / "img" / "abc.jpg"
    assert dst.read_bytes() == b"processed-bytes"
    assert not list((tmp_path / "img").glob("*.tmp"))
    storage.delete("abc.jpg")
    assert not dst.exists()
    storage.delete("abc.jpg")

    absolute = LocalStorage(
        tmp_path / "img2", public_base_url="https://party.example/"
    )
    src2 = tmp_path / "processed2.tmp"
    src2.write_bytes(b"x")
    stored2 = absolute.save(src2, "abc.jpg", content_type="image/jpeg")
    assert stored2.url == "https://party.example/media/abc.jpg"
    assert absolute.url_for("abc.jpg") == "https://party.example/media/abc.jpg"


def test_local_storage_rejects_traversal(tmp_path):
    storage = LocalStorage(tmp_path / "img")
    src = tmp_path / "processed.tmp"
    src.write_bytes(b"x")
    with pytest.raises(StorageError):
        storage.save(src, "../evil.jpg", content_type="image/jpeg")


def test_s3_storage_key_content_type_and_url(tmp_path):
    client = FakeS3Client()
    storage = S3Storage(
        client=client,
        bucket="party",
        prefix="media/nested",
        public_base_url="https://cdn.example.com/",
    )
    src = tmp_path / "out.mp4"
    src.write_bytes(b"video-bytes")
    stored = storage.save(src, "vid.mp4", content_type="video/mp4")
    assert stored.key == "media/nested/vid.mp4"
    assert stored.url == (
        "https://cdn.example.com/media/nested/vid.mp4"
        "?X-Amz-Expires=86400&X-Amz-Signature=fake"
    )
    assert storage.url_for("vid.mp4") == stored.url
    assert stored.name == "vid.mp4"
    assert client.presigned[-1] == {
        "method": "get_object",
        "Params": {"Bucket": "party", "Key": "media/nested/vid.mp4"},
        "ExpiresIn": 86400,
    }
    assert len(client.puts) == 1
    put = client.puts[0]
    assert put["Bucket"] == "party"
    assert put["Key"] == "media/nested/vid.mp4"
    assert put["ContentType"] == "video/mp4"
    assert put["Body"] == b"video-bytes"
    storage.delete("vid.mp4")
    assert client.deletes == [
        {"Bucket": "party", "Key": "media/nested/vid.mp4"}
    ]


def test_s3_storage_without_prefix(tmp_path):
    client = FakeS3Client()
    storage = S3Storage(
        client=client,
        bucket="party",
        public_base_url="https://cdn.example.com",
    )
    src = tmp_path / "out.jpg"
    src.write_bytes(b"img")
    stored = storage.save(src, "pic.jpg", content_type="image/jpeg")
    assert stored.key == "pic.jpg"
    assert stored.url == (
        "https://cdn.example.com/pic.jpg"
        "?X-Amz-Expires=86400&X-Amz-Signature=fake"
    )


def test_build_storage_from_env_local_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("STORAGE_BACKEND", raising=False)
    monkeypatch.setenv("PHOTOS_DIR", str(tmp_path / "img"))
    storage = build_storage_from_env()
    assert isinstance(storage, LocalStorage)
    assert storage.photos_dir == tmp_path / "img"

    override = build_storage_from_env(tmp_path / "override")
    assert isinstance(override, LocalStorage)
    assert override.photos_dir == tmp_path / "override"


def test_build_storage_from_env_s3_requires_all_settings(tmp_path):
    env = {
        "STORAGE_BACKEND": "s3",
        "S3_ENDPOINT_URL": "http://garage:3900",
        "S3_BUCKET": "party",
    }
    with pytest.raises(StorageConfigError) as exc_info:
        build_storage_from_env(environ=env)
    message = str(exc_info.value)
    for name in (
        "S3_ACCESS_KEY_ID",
        "S3_SECRET_ACCESS_KEY",
        "S3_REGION",
        "S3_PUBLIC_BASE_URL",
    ):
        assert name in message


def test_build_storage_from_env_s3_uses_client_factory():
    env = {
        "STORAGE_BACKEND": "s3",
        "S3_ENDPOINT_URL": "http://garage:3900",
        "S3_BUCKET": "party",
        "S3_ACCESS_KEY_ID": "key",
        "S3_SECRET_ACCESS_KEY": "secret",
        "S3_REGION": "us-east-1",
        "S3_PUBLIC_BASE_URL": "https://cdn.example.com",
        "S3_PREFIX": "/media/",
    }
    captured = {}

    def _factory(cfg):
        captured["cfg"] = cfg
        return FakeS3Client()

    storage = build_storage_from_env(
        environ=env, client_factory=_factory
    )
    assert isinstance(storage, S3Storage)
    assert storage.bucket == "party"
    assert storage.prefix == "media"
    assert captured["cfg"].endpoint_url == "http://garage:3900"
    assert load_s3_config(env).prefix == "media"
    assert storage.presign_ttl_seconds == 86400


def test_s3_presign_ttl_can_be_configured_from_env():
    env = {
        "STORAGE_BACKEND": "s3",
        "S3_ENDPOINT_URL": "http://garage:3900",
        "S3_BUCKET": "party",
        "S3_ACCESS_KEY_ID": "key",
        "S3_SECRET_ACCESS_KEY": "secret",
        "S3_REGION": "us-east-1",
        "S3_PUBLIC_BASE_URL": "https://cdn.example.com",
        "S3_PRESIGN_TTL_SECONDS": "3600",
    }
    captured = {}

    def _factory(cfg):
        captured["cfg"] = cfg
        return FakeS3Client()

    storage = build_storage_from_env(environ=env, client_factory=_factory)
    assert captured["cfg"].presign_ttl_seconds == 3600
    assert storage.presign_ttl_seconds == 3600


def test_build_storage_from_env_rejects_unknown_backend():
    with pytest.raises(StorageConfigError):
        build_storage_from_env(
            environ={"STORAGE_BACKEND": "ftp"}
        )
