"""Group proven HTTP resource observations without concealing separate errors."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from webdoctor.checks.browser import _corroborated_console_status
from webdoctor.reporters.html_report import generate_html
from webdoctor.reporters.markdown_report import generate_markdown
from webdoctor.runner import run_diagnostics


NATIVE_404 = "Failed to load resource: the server responded with a status of 404 (Not Found)"


def test_console_grouping_requires_native_same_url_and_status():
    url = "http://127.0.0.1/missing.png?v=1"
    native = {"text": NATIVE_404, "url": url, "native_resource_message": True}
    assert _corroborated_console_status(native, {(url, 404)}) == 404
    assert _corroborated_console_status(native, {(url, 503)}) is None
    assert _corroborated_console_status(native, {(url[:-1] + "2", 404)}) is None
    assert _corroborated_console_status({**native, "native_resource_message": False}, {(url, 404)}) is None
    assert _corroborated_console_status({**native, "url": ""}, {(url, 404)}) is None


def test_loopback_diagnosis_preserves_evidence_and_unrelated_failures(tmp_path):
    good = b"<!doctype html><html lang='en'><title>Fixture</title><h1>Fixture</h1>"
    faults = good + b"""
        <a href='/missing-link'>Missing link</a>
        <img src='/missing-image.png' alt='Fixture'>
        <script>
          console.error('unrelated console message A');
          console.error('unrelated console message B');
        </script>
        <script>throw new Error('unrelated exception A');</script>
        <script>throw new Error('unrelated exception B');</script>
    """

    class Fixture(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self._send(False)

        def do_GET(self):
            self._send(True)

        def _send(self, write_body):
            pages = {"/": faults, "/healthy": good}
            content = pages.get(self.path, b"Not Found")
            if self.path == "/favicon.ico":
                content = b""
            self.send_response(204 if self.path == "/favicon.ico" else (200 if self.path in pages else 404))
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            if write_body:
                self.wfile.write(content)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            report = run_diagnostics(base + "/", ai=False, screenshot_dir=str(tmp_path))
            if any("Executable doesn't exist" in i.detail for i in report.environment_issues):
                pytest.skip("Install Playwright Chromium to exercise local browser correlation.")
            observed = [i for check in report.check_results for i in check.issues]
            url = base + "/missing-image.png"
            image = [i for i in report.issues if i.extra.get("url") == url]
            assert len(image) == 1
            assert image[0].extra["occurrences"] == 3
            related = [i for i in observed if i.extra.get("url") == url]
            assert {i.id.rsplit("_", 1)[0] for i in related} == {"LINK_BROKEN", "NET_FAIL", "JS_CONSOLE"}
            assert any(i.extra.get("url") == base + "/missing-link" for i in report.issues)
            assert sum("unrelated console message" in i.detail for i in report.issues) == 2
            assert sum("unrelated exception" in i.title for i in report.issues) == 2
            assert "Grouped from 3 observations." in generate_html(report)
            assert "Grouped from 3 observations." in generate_markdown(report)
            healthy = run_diagnostics(base + "/healthy", ai=False, screenshot_dir=str(tmp_path))
            assert not [i for i in healthy.issues if i.category in ("links", "browser")]
            assert not healthy.environment_issues
        finally:
            server.shutdown()
            thread.join(timeout=5)
