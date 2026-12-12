"""Unit tests for filename sanitization and download directory containment."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import threading
from urllib.parse import quote

import pytest

from src import downloader, utils


class _FakeResponse:
    def __init__(
        self,
        url: str = "https://example.com/files/app.apk",
        headers: dict[str, str] | None = None,
        body: bytes = b"payload",
    ) -> None:
        self.url = url
        self.headers = headers or {}
        self._body = body
        self.closed = False

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 8192):
        yield self._body

    def close(self) -> None:
        self.closed = True


def _start_test_server(
    *,
    content_disposition: str | None = None,
    body: bytes = b"CANARY_BOUNDARY_TEST",
) -> tuple[HTTPServer, threading.Thread, int]:
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            if content_disposition is not None:
                self.send_header("Content-Disposition", content_disposition)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args) -> None:
            return None

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, port


class TestExtractFilename:
    @pytest.mark.parametrize(
        ("header", "expected"),
        [
            ('attachment; filename="../canary-marker.txt"', "canary-marker.txt"),
            ('attachment; filename="../../etc/passwd"', "passwd"),
            ('attachment; filename="..\\..\\evil.apk"', "evil.apk"),
            ('attachment; filename="C:\\\\Windows\\\\System32\\\\evil.apk"', "evil.apk"),
            ('attachment; filename="C:evil.apk"', "evil.apk"),
            ('attachment; filename="/tmp/evil"', "evil"),
            ('attachment; filename="%2e%2e%2fevil.apk"', "evil.apk"),
            ('attachment; filename="%2e%2e%5cevil.apk"', "evil.apk"),
            ("attachment; filename*=UTF-8''%2e%2e%2fcanary%20(1).apk", "canary (1).apk"),
            ('attachment; filename="  My App (Beta) - v1.2.apk  "', "My App (Beta) - v1.2.apk"),
        ],
    )
    def test_content_disposition_sanitizes_to_safe_basename(
        self, header: str, expected: str
    ) -> None:
        resp = _FakeResponse(
            url="https://mirror.example/download/artifact",
            headers={"content-disposition": header},
        )
        result = utils.extract_filename(resp)
        assert result == expected
        assert "/" not in result
        assert "\\" not in result
        assert result not in {".", ".."}

    @pytest.mark.parametrize(
        "bad_cd",
        [
            'attachment; filename=".."',
            'attachment; filename="."',
            'attachment; filename=""',
            'attachment; filename="   "',
            'attachment; filename="/"',
            'attachment; filename="a/.."',
            'attachment; filename="evil%00.apk"',
            'attachment; filename="C:\\\\"',
        ],
    )
    def test_unsafe_content_disposition_falls_back_to_safe_url_basename(
        self, bad_cd: str
    ) -> None:
        resp = _FakeResponse(
            url="https://mirror.example/releases/safe-app.apk",
            headers={"content-disposition": bad_cd},
        )
        assert utils.extract_filename(resp) == "safe-app.apk"

    @pytest.mark.parametrize(
        "bad_cd",
        [
            'attachment; filename=".."',
            'attachment; filename="."',
            'attachment; filename="evil%00.apk"',
            'attachment; filename="/"',
        ],
    )
    def test_unsafe_content_disposition_without_safe_fallback_raises(
        self, bad_cd: str
    ) -> None:
        resp = _FakeResponse(
            url="https://mirror.example/",
            headers={"content-disposition": bad_cd},
        )
        with pytest.raises(ValueError):
            utils.extract_filename(resp)

    @pytest.mark.parametrize(
        ("rcd_value", "expected"),
        [
            ('attachment; filename="../escape.apk"', "escape.apk"),
            ('attachment; filename="%2e%2e%2fescape.apk"', "escape.apk"),
            ('attachment; filename="..\\..\\win.apk"', "win.apk"),
            ('attachment; filename="/tmp/evil"', "evil"),
        ],
    )
    def test_response_content_disposition_query_param_sanitized(
        self, rcd_value: str, expected: str
    ) -> None:
        url = (
            "https://cdn.example/object"
            f"?response-content-disposition={quote(rcd_value)}"
        )
        resp = _FakeResponse(url=url)
        assert utils.extract_filename(resp) == expected

    def test_response_content_disposition_dotdot_raises_without_fallback(self) -> None:
        rcd = quote('attachment; filename=".."')
        resp = _FakeResponse(url=f"https://cdn.example/?response-content-disposition={rcd}")
        with pytest.raises(ValueError):
            utils.extract_filename(resp)

    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            ("https://cdn.example/files/%2e%2e%2fevil.apk", "evil.apk"),
            ("https://cdn.example/files/%2e%2e%5cevil.apk", "evil.apk"),
            ("https://cdn.example/files/Discord_v357.17%20-%20Stable%20(1).xapk", "Discord_v357.17 - Stable (1).xapk"),
        ],
    )
    def test_url_path_decodes_before_basename_extraction(
        self, url: str, expected: str
    ) -> None:
        resp = _FakeResponse(url=url)
        assert utils.extract_filename(resp) == expected

    @pytest.mark.parametrize(
        "url",
        [
            "https://cdn.example/",
            "https://cdn.example/..",
            "https://cdn.example/.",
            "https://cdn.example/files/%2e%2e",
            "https://cdn.example/files/evil%00.apk",
        ],
    )
    def test_url_path_rejects_unsafe_names(self, url: str) -> None:
        resp = _FakeResponse(url=url)
        with pytest.raises(ValueError):
            utils.extract_filename(resp)

    @pytest.mark.parametrize(
        ("raw_fn", "expected"),
        [
            ("../evil.apk", "evil.apk"),
            ("..\\..\\evil.apk", "evil.apk"),
            ("/tmp/evil", "evil"),
            ("%2e%2e%2fevil.apk", "evil.apk"),
            ("Discord_v357.17 - Stable (Beta)_apkpure.com.xapk", "Discord_v357.17 - Stable (Beta)_apkpure.com.xapk"),
        ],
    )
    def test_fn_query_param_sanitized(self, raw_fn: str, expected: str) -> None:
        encoded = base64.b64encode(raw_fn.encode("utf-8")).decode("ascii")
        resp = _FakeResponse(url=f"https://download.pureapk.com/b/APK/tok?_fn={encoded}")
        assert utils.extract_filename(resp) == expected

    @pytest.mark.parametrize("raw_fn", ["..", ".", "evil\x00.apk", "   "])
    def test_fn_query_param_unsafe_values_rejected(self, raw_fn: str) -> None:
        encoded = base64.b64encode(raw_fn.encode("utf-8")).decode("ascii")
        resp = _FakeResponse(url=f"https://download.pureapk.com/?_fn={encoded}")
        with pytest.raises(ValueError):
            utils.extract_filename(resp)


class TestDownloadResourceContainment:
    def test_http_traversal_content_disposition_stays_inside_work_dir(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        monkeypatch.chdir(work_dir)

        server, thread, port = _start_test_server(
            content_disposition='attachment; filename="../canary-marker.txt"',
            body=b"CANARY_BOUNDARY_TEST",
        )
        try:
            saved_path = downloader.download_resource(f"http://127.0.0.1:{port}/artifact")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        assert not (work_dir.parent / "canary-marker.txt").exists()
        resolved = Path(saved_path).resolve()
        resolved.relative_to(work_dir.resolve())
        assert resolved == (work_dir / "canary-marker.txt").resolve()
        assert resolved.read_bytes() == b"CANARY_BOUNDARY_TEST"

    def test_http_dotdot_content_disposition_without_fallback_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        monkeypatch.chdir(work_dir)

        server, thread, port = _start_test_server(
            content_disposition='attachment; filename=".."',
            body=b"SHOULD_NOT_WRITE",
        )
        try:
            with pytest.raises(ValueError):
                downloader.download_resource(f"http://127.0.0.1:{port}/")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        assert list(work_dir.iterdir()) == []

    @pytest.mark.parametrize(
        "unsafe_name",
        [
            "../canary-marker.txt",
            "/tmp/evil",
            "..",
            ".",
            "sub/evil.apk",
            "sub\\evil.apk",
            "evil\x00.apk",
            "",
        ],
    )
    def test_defense_in_depth_rejects_unsafe_extracted_name(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unsafe_name: str
    ) -> None:
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        monkeypatch.chdir(work_dir)

        fake_resp = _FakeResponse(url="https://mirror.example/artifact", body=b"NOPE")
        monkeypatch.setattr(downloader.session, "get", lambda *a, **kw: fake_resp)
        monkeypatch.setattr(utils, "extract_filename", lambda *a, **kw: unsafe_name)

        with pytest.raises(ValueError):
            downloader.download_resource("https://mirror.example/artifact")

        assert fake_resp.closed
        assert not (work_dir.parent / "canary-marker.txt").exists()
        assert list(work_dir.iterdir()) == []

    def test_explicit_legitimate_relative_subpath_is_preserved(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        work_dir = tmp_path / "work"
        (work_dir / "bin").mkdir(parents=True)
        monkeypatch.chdir(work_dir)

        fake_resp = _FakeResponse(
            url="https://github.com/MorpheApp/morphe-patches/releases/download/v1/patches.mpp",
            body=b"MPP_BYTES",
        )
        monkeypatch.setattr(downloader.session, "get", lambda *a, **kw: fake_resp)

        saved = downloader.download_resource(
            fake_resp.url, name="bin/morphe-patches.mpp"
        )
        assert saved == Path("bin/morphe-patches.mpp")
        assert (work_dir / "bin" / "morphe-patches.mpp").read_bytes() == b"MPP_BYTES"

    @pytest.mark.parametrize("bad_explicit", ["../escape.txt", "bin/../../escape.txt"])
    def test_explicit_relative_traversal_is_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_explicit: str
    ) -> None:
        work_dir = tmp_path / "work"
        (work_dir / "bin").mkdir(parents=True)
        monkeypatch.chdir(work_dir)

        fake_resp = _FakeResponse(body=b"NOPE")
        monkeypatch.setattr(downloader.session, "get", lambda *a, **kw: fake_resp)

        with pytest.raises(ValueError):
            downloader.download_resource("https://example.com/a.apk", name=bad_explicit)

        assert not (work_dir.parent / "escape.txt").exists()

    def test_explicit_absolute_path_without_traversal_allowed_and_with_traversal_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "out"
        work_dir.mkdir()
        out_dir.mkdir()
        monkeypatch.chdir(work_dir)

        fake_resp = _FakeResponse(body=b"ABS_OK")
        monkeypatch.setattr(downloader.session, "get", lambda *a, **kw: fake_resp)

        target = out_dir / "bundle.mpp"
        saved = downloader.download_resource("https://example.com/bundle.mpp", name=str(target))
        assert saved == target
        assert target.read_bytes() == b"ABS_OK"

        traversal_abs = f"{out_dir}/../escaped.mpp"
        with pytest.raises(ValueError):
            downloader.download_resource("https://example.com/bundle.mpp", name=traversal_abs)
        assert not (tmp_path / "escaped.mpp").exists()

    def test_symlink_escape_inside_work_dir_is_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        outside = tmp_path / "outside.txt"
        outside.write_bytes(b"ORIGINAL")
        (work_dir / "link.txt").symlink_to(outside)
        monkeypatch.chdir(work_dir)

        fake_resp = _FakeResponse(
            url="https://example.com/link.txt",
            headers={"content-disposition": 'attachment; filename="link.txt"'},
            body=b"OVERWRITTEN",
        )
        monkeypatch.setattr(downloader.session, "get", lambda *a, **kw: fake_resp)

        with pytest.raises(ValueError):
            downloader.download_resource("https://example.com/link.txt")

        assert outside.read_bytes() == b"ORIGINAL"
