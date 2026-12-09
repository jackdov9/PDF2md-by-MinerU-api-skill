import io
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import convert_pdf  # noqa: E402


def build_zip_bytes(entries):
    """Build an in-memory ZIP archive from a list of (filename, bytes_or_None) tuples.

    Pass None as content to create an explicit directory entry.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            if data is None:
                zf.writestr(zipfile.ZipInfo(name), b"")
            else:
                zf.writestr(name, data)
    return buf.getvalue()


class FakeHTTPResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._stream = io.BytesIO(body)
        self._status = status

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def getcode(self) -> int:
        return self._status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class ConvertPdfTests(unittest.TestCase):
    def test_extract_filters_non_images_and_renames_in_appearance_order(self):
        md_text = (
            "# Title\n\n"
            'First figure: ![fig1](auto/images/z_second.PNG "Caption 1")\n'
            'Table icon: <img src="images/a_first.jpg" width="200" />\n'
            "Repeated first figure: ![](auto/images/z_second.PNG)\n"
            "External link stays: ![ext](https://example.com/logo.png)\n"
        )
        zip_bytes = build_zip_bytes(
            [
                ("auto/", None),
                ("auto/images/", None),
                ("auto/full.md", md_text.encode("utf-8")),
                ("auto/layout.json", b'{"pages": 1}'),
                ("auto/origin.pdf", b"%PDF-1.4"),
                ("auto/images/a_first.jpg", b"JPG-A"),
                ("auto/images/z_second.PNG", b"PNG-Z"),
                ("auto/images/unreferenced.webp", b"WEBP-U"),
                ("__MACOSX/auto/images/._a_first.jpg", b"MACOS"),
            ]
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "archive.zip"
            zip_path.write_bytes(zip_bytes)
            out_dir = tmp_path / "paperA_md"

            md_path, saved_images = convert_pdf.extract_and_rewrite_archive(
                zip_path, out_dir, "paperA"
            )

            self.assertEqual(md_path, (out_dir / "paperA.md").resolve())
            self.assertEqual(
                [p.name for p in saved_images],
                ["img_001.png", "img_002.jpg", "img_003.webp"],
            )
            self.assertEqual((out_dir / "images" / "img_001.png").read_bytes(), b"PNG-Z")
            self.assertEqual((out_dir / "images" / "img_002.jpg").read_bytes(), b"JPG-A")
            self.assertEqual((out_dir / "images" / "img_003.webp").read_bytes(), b"WEBP-U")
            # Non-image and directory files must not be present
            self.assertEqual(
                sorted(p.name for p in (out_dir / "images").iterdir()),
                ["img_001.png", "img_002.jpg", "img_003.webp"],
            )
            self.assertFalse((out_dir / "layout.json").exists())
            self.assertFalse((out_dir / "origin.pdf").exists())

            rewritten = md_path.read_text(encoding="utf-8")
            self.assertIn('![fig1](images/img_001.png "Caption 1")', rewritten)
            self.assertIn('<img src="images/img_002.jpg" width="200" />', rewritten)
            self.assertIn("![](images/img_001.png)", rewritten)
            self.assertIn("![ext](https://example.com/logo.png)", rewritten)

    def test_extract_pdf_with_no_images(self):
        zip_bytes = build_zip_bytes([("full.md", b"# Text Only\n\nNo figures here.\n")])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "archive.zip"
            zip_path.write_bytes(zip_bytes)
            out_dir = tmp_path / "notes_md"

            md_path, saved_images = convert_pdf.extract_and_rewrite_archive(
                zip_path, out_dir, "notes"
            )

            self.assertTrue(md_path.is_file())
            self.assertEqual(saved_images, [])
            self.assertFalse((out_dir / "images").exists())

    def test_default_output_dir_and_cache_hit_without_token_or_api_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf_file = tmp_path / "attention.pdf"
            pdf_file.write_bytes(b"%PDF-1.4 mock")

            out_dir = tmp_path / "attention_md"
            images_dir = out_dir / "images"
            images_dir.mkdir(parents=True)
            md_file = out_dir / "attention.md"
            md_file.write_text("# Cached\n![](images/img_001.png)\n", encoding="utf-8")
            img_file = images_dir / "img_001.png"
            img_file.write_bytes(b"PNG")

            stdout_buf = io.StringIO()
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch("urllib.request.urlopen") as mock_urlopen:
                    with redirect_stdout(stdout_buf):
                        exit_code = convert_pdf.main([str(pdf_file)])

            self.assertEqual(exit_code, 0)
            mock_urlopen.assert_not_called()
            output = stdout_buf.getvalue()
            self.assertIn("STATUS: cached", output)
            self.assertIn(f"OUTPUT_DIR: {out_dir.resolve()}", output)
            self.assertIn(f"MARKDOWN: {md_file.resolve()}", output)
            self.assertIn("IMAGES (1):", output)
            self.assertIn(f"- {img_file.resolve()}", output)

    def test_fresh_conversion_and_force_cleans_stale_images(self):
        zip_bytes = build_zip_bytes(
            [
                ("full.md", b"# Fresh\n\n![](images/new_fig.jpg)\n"),
                ("images/new_fig.jpg", b"NEW-JPG"),
            ]
        )
        cdn_url = "https://cdn-mineru.openxlab.org.cn/results/job123.zip"
        seen_urls = []

        def fake_urlopen(req, context=None, timeout=None):
            url = req.full_url
            seen_urls.append(url)
            if url.endswith("/file-urls/batch"):
                return FakeHTTPResponse(
                    b'{"data": {"batch_id": "b1", "file_urls": ["https://upload.example/put"]}}'
                )
            if url == "https://upload.example/put":
                self.assertEqual(req.get_method(), "PUT")
                self.assertEqual(req.get_header("Content-type"), "")
                return FakeHTTPResponse(b"", status=200)
            if url.endswith("/extract-results/batch/b1"):
                return FakeHTTPResponse(
                    (
                        '{"data": {"extract_result": ['
                        '{"state": "done", "full_zip_url": "' + cdn_url + '"}'
                        "]}}"
                    ).encode("utf-8")
                )
            if "mineru.oss-cn-shanghai.aliyuncs.com" in url:
                return FakeHTTPResponse(zip_bytes, status=200)
            raise AssertionError(f"Unexpected URL: {url}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf_file = tmp_path / "report.pdf"
            pdf_file.write_bytes(b"%PDF-1.4 mock")
            custom_out = tmp_path / "custom_out"
            stale_images_dir = custom_out / "images"
            stale_images_dir.mkdir(parents=True)
            (custom_out / "report.md").write_text("# Old", encoding="utf-8")
            (stale_images_dir / "img_001.png").write_bytes(b"OLD1")
            (stale_images_dir / "img_002.png").write_bytes(b"OLD2")

            stdout_buf = io.StringIO()
            with mock.patch.dict(os.environ, {"MINERU_API_TOKEN": "tok_test"}):
                with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                    with redirect_stdout(stdout_buf):
                        exit_code = convert_pdf.main(
                            [str(pdf_file), "-o", str(custom_out), "--force"]
                        )

            self.assertEqual(exit_code, 0)
            # OSS mirror should be tried first for CDN URLs
            self.assertTrue(any("mineru.oss-cn-shanghai.aliyuncs.com" in u for u in seen_urls))
            # Stale images must be gone
            self.assertEqual(
                sorted(p.name for p in (custom_out / "images").iterdir()),
                ["img_001.jpg"],
            )
            # No temp zip left in output directory
            self.assertEqual(list(custom_out.glob("*.zip")), [])
            output = stdout_buf.getvalue()
            self.assertIn("STATUS: converted", output)
            self.assertIn("IMAGES (1):", output)
            self.assertIn(str((custom_out / "images" / "img_001.jpg").resolve()), output)

    def test_download_falls_back_to_original_cdn_url_when_oss_fails(self):
        cdn_url = "https://cdn-mineru.openxlab.org.cn/results/job.zip"
        calls = []

        def fake_urlopen(req, context=None, timeout=None):
            calls.append(req.full_url)
            if "aliyuncs.com" in req.full_url:
                raise OSError("mirror down")
            return FakeHTTPResponse(b"ZIPDATA", status=200)

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out.zip"
            ctx = convert_pdf.build_ssl_context(insecure=False)
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                with mock.patch("time.sleep"):
                    with redirect_stderr(io.StringIO()):
                        ok = convert_pdf.download_file_with_retry(
                            cdn_url, dest, ctx, retries=2
                        )

            self.assertTrue(ok)
            self.assertEqual(dest.read_bytes(), b"ZIPDATA")
            self.assertEqual(len(calls), 3)
            self.assertIn("aliyuncs.com", calls[0])
            self.assertEqual(calls[2], cdn_url)

    def test_failure_exit_codes_and_no_temp_zip_on_remote_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 1. Missing PDF
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                code = convert_pdf.main([str(tmp_path / "missing.pdf")])
            self.assertNotEqual(code, 0)

            # 2. Missing token
            pdf_file = tmp_path / "doc.pdf"
            pdf_file.write_bytes(b"%PDF-1.4")
            with mock.patch.dict(os.environ, {}, clear=True):
                with redirect_stderr(io.StringIO()):
                    code = convert_pdf.main([str(pdf_file)])
            self.assertNotEqual(code, 0)

            # 3. Remote task returns failed
            def fake_failed_urlopen(req, context=None, timeout=None):
                url = req.full_url
                if url.endswith("/file-urls/batch"):
                    return FakeHTTPResponse(
                        b'{"data": {"batch_id": "b2", "file_urls": ["https://upload.example/put"]}}'
                    )
                if url == "https://upload.example/put":
                    return FakeHTTPResponse(b"", status=200)
                if url.endswith("/extract-results/batch/b2"):
                    return FakeHTTPResponse(
                        b'{"data": {"extract_result": [{"state": "failed", "err_msg": "bad pdf"}]}}'
                    )
                raise AssertionError(f"Unexpected URL: {url}")

            out_dir = tmp_path / "doc_md"
            with mock.patch.dict(os.environ, {"MINERU_API_TOKEN": "tok_test"}):
                with mock.patch("urllib.request.urlopen", side_effect=fake_failed_urlopen):
                    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                        code = convert_pdf.main([str(pdf_file)])
            self.assertNotEqual(code, 0)
            self.assertFalse(out_dir.exists())

            # 4. Polling timeout
            def fake_pending_urlopen(req, context=None, timeout=None):
                url = req.full_url
                if url.endswith("/file-urls/batch"):
                    return FakeHTTPResponse(
                        b'{"data": {"batch_id": "b3", "file_urls": ["https://upload.example/put"]}}'
                    )
                if url == "https://upload.example/put":
                    return FakeHTTPResponse(b"", status=200)
                if url.endswith("/extract-results/batch/b3"):
                    return FakeHTTPResponse(
                        b'{"data": {"extract_result": [{"state": "running"}]}}'
                    )
                raise AssertionError(f"Unexpected URL: {url}")

            with mock.patch.dict(os.environ, {"MINERU_API_TOKEN": "tok_test"}):
                with mock.patch("urllib.request.urlopen", side_effect=fake_pending_urlopen):
                    with mock.patch.object(convert_pdf, "POLL_TIMEOUT", 0):
                        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                            code = convert_pdf.main([str(pdf_file)])
            self.assertNotEqual(code, 0)
            self.assertFalse(out_dir.exists())


if __name__ == "__main__":
    unittest.main()
