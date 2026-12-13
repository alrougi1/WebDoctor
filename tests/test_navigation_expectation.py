"""Read-only final-location checks on a synthetic loopback page."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from webdoctor.checks.navigation import evaluate_navigation, validate_expected_path
from webdoctor.models import CheckStatus
from webdoctor.reporters.html_report import generate_html
from webdoctor.reporters.markdown_report import generate_markdown
from webdoctor.runner import run_diagnostics


@pytest.mark.parametrize("path", ["https://site.example/", "//somewhere", "/one?two", "/one#two", "/apple pear"])
def test_expected_path_rejects_more_than_a_path(path):
    with pytest.raises(ValueError):
        validate_expected_path(path)


def test_expected_path_requires_browser_and_no_auth():
    for kwargs in ({"browser": False}, {"login": True}, {"session": "local-file"}):
        with pytest.raises(ValueError):
            validate_expected_path("/ready", **kwargs)


def test_same_path_on_different_origin_fails_and_missing_observation_skips():
    target = "http://127.0.0.1:8080/"
    other = evaluate_navigation(target, "/ready", "http://127.0.0.1:8081/ready?do-not-store=yes#fragment")
    assert other.status == CheckStatus.FAILED
    assert other.metrics["observed"] == "http://127.0.0.1:8081/ready"
    status = evaluate_navigation(target, "/ready")
    assert status.status == CheckStatus.SKIPPED
    assert not status.issues and status.metrics["observed"] is None


def test_real_browser_redirect_on_loopback_passes_and_reports_wrong_path(tmp_path):
    seen = []
    visible, hidden = "منتجاتنا", "نص اختبار مخفي"

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            if self.path == "/":
                self.send_response(302)
                self.send_header("Location", "/ready?from=home")
                self.end_headers()
                return
            body = (
                '<!doctype html><html lang="ar"><meta charset="utf-8"><title>Ready</title>'
                f'<h1>{visible}</h1><p hidden>{hidden}</p></html>'
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/"
        try:
            args = {"ai": False, "check_links": False, "screenshot_dir": str(tmp_path)}
            passed = run_diagnostics(url, expected_path="/ready", expected_text=visible, **args)
            if any("Executable doesn't exist" in i.detail for i in passed.environment_issues):
                pytest.skip("Install Playwright Chromium to test browser redirects.")
            assert passed.metrics["navigation_expectation"]["status"] == "passed"
            assert passed.metrics["navigation_expectation"]["observed"] == url + "ready"
            assert "Expected browser location" in generate_html(passed)
            assert "**Result:** Passed" in generate_markdown(passed)
            assert passed.metrics["visible_text_expectation"] == {"status": "passed"}
            assert "Visible match found." in generate_html(passed)
            assert "Visible match found." in generate_markdown(passed)
            assert visible not in generate_html(passed) and visible not in generate_markdown(passed)
            assert visible not in str(passed.to_dict())

            failed = run_diagnostics(url, expected_path="/other", expected_text=hidden, **args)
            assert failed.metrics["navigation_expectation"]["status"] == "failed"
            assert any(i.id == "NAV_EXPECTED_PATH" for i in failed.issues)
            assert failed.metrics["navigation_expectation"]["expected"] == url + "other"
            assert failed.metrics["navigation_expectation"]["observed"] == url + "ready"
            assert failed.metrics["visible_text_expectation"] == {"status": "failed"}
            assert any(i.id == "NAV_EXPECTED_TEXT" for i in failed.issues)
            assert hidden not in str(failed.to_dict())
            assert "/other" not in seen
        finally:
            server.shutdown()
            thread.join(timeout=5)
