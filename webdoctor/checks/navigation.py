"""Read-only assertion on the final location of an ordinary browser visit."""
from __future__ import annotations

from urllib.parse import urlsplit

from webdoctor.models import CheckResult, CheckStatus, Issue, Severity


def validate_expected_path(path, browser=True, login=False, session=None):
    if path is None or path == "":
        return None
    if not browser or login or session:
        raise ValueError("Expected final path requires a browser check without login or a saved session.")
    if (len(path) > 256 or not path.startswith("/") or path.startswith("//")
            or any(c in path for c in "?#\\\\") or any(c.isspace() or ord(c) < 32 for c in path)):
        raise ValueError("Enter a path like /dashboard without a domain, query, fragment, or spaces.")
    return path


def validate_expected_text(text, browser=True, login=False, session=None):
    if not text or not text.strip():
        return None
    if not browser or login or session:
        raise ValueError("Expected visible text requires a browser check without login or a saved session.")
    if len(text) > 160 or any(ord(c) < 32 for c in text):
        raise ValueError("Enter a single line of at most 160 characters.")
    return text.strip()


def evaluate_visible_text(visible=None):
    status = CheckStatus.SKIPPED if visible is None else (
        CheckStatus.PASSED if visible else CheckStatus.FAILED
    )
    issues = []
    if visible is False:
        issues.append(Issue(
            id="NAV_EXPECTED_TEXT", category="navigation", severity=Severity.ERROR,
            title="Expected text was not visible",
            summary="The browser did not find a visible element with the requested text.",
            detail="Expected: visible text.\nObserved: no visible match.",
            reproduction="In WebDoctor, repeat the same check and enter the text to look for.",
            fix="Check the visible copy and whether the page rendered the expected state.",
        ))
    return CheckResult(
        name="Expected visible text", category="navigation", status=status, issues=issues,
        metrics={"status": status.value},
        notes="No reliable browser observation was available." if visible is None else "",
    )


def _origin(parsed):
    return (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))


def _show_path(parsed, path):
    # Deliberately omit query, fragment and credentials.
    return f"{parsed.scheme}://{parsed.netloc.rsplit('@', 1)[-1]}{path}"


def evaluate_navigation(target, expected_path, final_url=None):
    target_parts = urlsplit(target)
    expected = _show_path(target_parts, expected_path)
    observed = None
    issues = []
    status = CheckStatus.SKIPPED
    if final_url:
        final = urlsplit(final_url)
        actual_path = final.path or "/"
        observed = _show_path(final, actual_path)
        matched = _origin(target_parts) == _origin(final) and expected_path == actual_path
        status = CheckStatus.PASSED if matched else CheckStatus.FAILED
        if not matched:
            issues.append(Issue(
                id="NAV_EXPECTED_PATH", category="navigation", severity=Severity.ERROR,
                title="Browser opened an unexpected page",
                summary="The final browser location did not match the expected origin and path.",
                detail=f"Expected: {expected}\nObserved: {observed}",
                reproduction=f"In WebDoctor, run the same website check with expected path {expected_path}.",
                fix="If the destination is unintended, review the page redirect or link configuration.",
            ))
    info = {"status": status.value, "expected": expected, "observed": observed}
    return CheckResult(
        name="Expected browser location", category="navigation", status=status,
        issues=issues, metrics=info,
        notes="Browser did not report a final location." if observed is None else "",
    )
