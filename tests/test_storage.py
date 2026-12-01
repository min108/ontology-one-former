"""Filesystem boundaries are enforced independently of request path validation."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import ClientDisconnect
from backend import storage
from backend.security.context import Principal, use_context


def identity(tenant):
    return Principal(
        user_id="tester",
        username="tester",
        home_tenant_id=tenant,
        tenant_id=tenant,
        role="modeler",
        is_superadmin=False,
        session_id="session",
        auth_version=1,
        database_name="test_" + tenant,
    )


class StorageTests(unittest.TestCase):
    def test_same_name_isolation_and_rejected_paths(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"ONTOLOGY_STORAGE_ROOT": directory}),
            patch.object(storage, "assert_storage_write"),
        ):
            paths = {}
            active = storage.ScopedActivitySet()
            for tenant in ("tenant-a", "tenant-b"):
                with use_context(identity(tenant)):
                    paths[tenant] = storage.upload_path("same.txt", create_parent=True)
                    storage.write_bytes(paths[tenant], tenant.encode())
                    with self.assertRaises(FileExistsError):
                        storage.write_bytes(paths[tenant], b"conflicting retry", overwrite=False)
                    self.assertNotIn("same-id", active)
                    active.add("same-id")
            for tenant in ("tenant-a", "tenant-b"):
                with use_context(identity(tenant)):
                    self.assertEqual(storage.read_bytes(paths[tenant]), tenant.encode())
                    self.assertIn("same-id", active)
                    for path in (
                        "../tenant-b/data/uploads/same.txt",
                        "/etc/passwd",
                        "C:/Windows/win.ini",
                        "data/uploads/../runtime/ai.json",
                        "data\\uploads\\same.txt",
                        "data/source/manual.txt",
                    ):
                        with self.subTest(path=path), self.assertRaises(HTTPException):
                            storage.scoped_path(path)
            with use_context(identity("tenant-a")):
                with self.assertRaises(HTTPException):
                    storage.read_bytes(paths["tenant-b"])
                link = paths["tenant-a"].parent / "foreign.txt"
                link.symlink_to(paths["tenant-b"])
                with self.assertRaises(HTTPException):
                    storage.scoped_path("data/uploads/foreign.txt", must_exist=True)
                directory_link = paths["tenant-a"].parent / "foreign-directory"
                directory_link.symlink_to(paths["tenant-b"].parent, target_is_directory=True)
                with self.assertRaises(HTTPException):
                    storage.scoped_path("data/uploads/foreign-directory/same.txt")

    def test_downloads_keep_the_opened_original_and_close_on_disconnect(self):
        for payload in (b"", b"s" * 65536, b"l" * 65537, bytes(range(256)) * 2100):
            for disconnect in (False, True):
                with self.subTest(length=len(payload), disconnect=disconnect):
                    self._check_download(payload, disconnect)

    def _check_download(self, payload: bytes, disconnect: bool) -> None:
        stream = io.BytesIO(payload)
        reads = []

        @contextmanager
        def original(path: str, mode: str) -> Iterator[io.BytesIO]:
            reads.append((path, mode))
            with stream:
                yield stream

        with patch.object(storage, "open_file", original):
            response = storage.download_response("original", "签收记录.txt")
        self.assertEqual(reads, [("original", "rb")])
        self.assertEqual(stream.closed, len(payload) <= 65536)
        messages = []

        async def send(message: dict) -> None:
            if message["type"] == "http.response.body":
                messages.append(message.get("body", b""))
                if disconnect:
                    raise OSError("disconnected")

        async def receive() -> dict:
            return {"type": "http.disconnect"}

        scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
        if disconnect:
            with self.assertRaises((ClientDisconnect, OSError)):
                asyncio.run(response(scope, receive, send))
        else:
            asyncio.run(response(scope, receive, send))
            self.assertEqual(b"".join(messages), payload)
        self.assertTrue(stream.closed)
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertIn("filename*=UTF-8''", response.headers["content-disposition"])


if __name__ == "__main__":
    unittest.main()
