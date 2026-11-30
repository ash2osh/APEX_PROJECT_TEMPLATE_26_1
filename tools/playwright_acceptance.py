"""Optional helpers for synchronous Playwright acceptance scripts.

The caller supplies Playwright objects, so this module needs only the standard
library even when imported by an offline test runner.
"""

import os
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

_COLON = r"(?::|%3a)"
_SESSION = re.compile(
    rf"(?P<prefix>"
    rf"\bp_instance=|"
    rf"\bp=[^:\s&#\"'<>]+?{_COLON}[^:\s&#\"'<>]+?{_COLON}|"
    rf"{_COLON}session{_COLON}"
    rf")[0-9]+(?=$|{_COLON}|[\s&#?\"'<>,;/)\]}}])",
    re.IGNORECASE,
)
# `Cookie:`, `Set-Cookie:` and `cookie=` (a pasted cookie string) all count as a cookie header.
_COOKIE_HEADER = re.compile(r"""\b(?:set-cookie|cookie)["']?\s*[:=]""", re.IGNORECASE)
# Host labels that name a non-DEV system; refused even when the operator lists them.
_NON_DEV_LABEL = re.compile(r"(?:^|[.-])(?:prod|production|stage|staging|uat|qa)(?:[.-]|$)", re.IGNORECASE)
_DEFAULT_PORTS = {"http": 80, "https": 443}
DEV_ORIGINS_VARIABLE = "APEX_DEV_ORIGINS"


def origin_of(url: str) -> str:
    """scheme://host[:port] in lower case, with the default port left out. Path, query and credentials are dropped."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in _DEFAULT_PORTS or not host:
        raise ValueError("a DEV origin needs an http or https URL with a host")
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError("the port in the DEV origin is not valid") from error
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def allowed_dev_origins(environ=None) -> frozenset[str]:
    """The DEV origins this run may use, from APEX_DEV_ORIGINS (comma-separated URLs). Empty is an error."""
    value = (os.environ if environ is None else environ).get(DEV_ORIGINS_VARIABLE, "")
    origins = frozenset(origin_of(item.strip()) for item in value.split(",") if item.strip())
    if not origins:
        raise ValueError(f"set {DEV_ORIGINS_VARIABLE} to the DEV origin(s), for example https://dev.example.com")
    for origin in origins:
        if _NON_DEV_LABEL.search(urlsplit(origin).hostname or ""):
            raise ValueError("a host label names a non-DEV system (prod, stage, uat or qa); refused")
    return origins


def assert_dev_origin(url: str, origins) -> None:
    """Stop before credentials or a form when the page is not on an allowed DEV origin.

    Call it on the start URL and again after every redirect. The error names the origin only, never the path or query.
    """
    origin = origin_of(url)
    if origin not in origins:
        raise PermissionError(f"{origin} is not an allowed DEV origin; stop before signing in")
    if _NON_DEV_LABEL.search(urlsplit(origin).hostname or ""):
        raise PermissionError(f"{origin} names a non-DEV system; stop before signing in")


def find_system_chrome() -> str:
    """Return the path to an installed Chrome or Chromium executable."""
    override = os.environ.get("PLAYWRIGHT_CHROME_PATH")
    if override is not None:
        executable = Path(override).expanduser().absolute()
        if executable.is_file() and os.access(executable, os.X_OK):
            return str(executable)
        raise FileNotFoundError("PLAYWRIGHT_CHROME_PATH must name an executable file")

    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        executable = shutil.which(name)
        if executable:
            return executable

    if sys.platform == "darwin":
        candidates = [
            base / f"{app}.app" / "Contents" / "MacOS" / app
            for base in (Path("/Applications"), Path.home() / "Applications")
            for app in ("Google Chrome", "Chromium")
        ]
    elif sys.platform == "win32":
        candidates = [
            Path(base) / vendor / "Application" / "chrome.exe"
            for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
            if (base := os.environ.get(key))
            for vendor in ("Google/Chrome", "Chromium")
        ]
    else:
        candidates = [
            Path("/usr/bin/google-chrome"),
            Path("/opt/google/chrome/google-chrome"),
            Path("/usr/bin/chromium"),
            Path("/usr/bin/chromium-browser"),
            Path("/snap/bin/chromium"),
        ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise FileNotFoundError("Install Chrome or Chromium or set PLAYWRIGHT_CHROME_PATH")


def launch_headless_chrome(playwright_ctx, executable_path=None, **kwargs):
    """Launch the installed browser using an active sync_playwright object."""
    return playwright_ctx.chromium.launch(
        executable_path=os.fspath(executable_path) if executable_path is not None else find_system_chrome(),
        headless=True,
        **kwargs,
    )


def new_isolated_context(browser, **kwargs):
    """Create a fresh role context with no imported login state."""
    if kwargs.get("storage_state") is not None:
        raise ValueError("Role contexts must start without storage_state")
    return browser.new_context(**kwargs)


def sanitize_apex_url(url: str) -> str:
    """Replace numeric APEX session values while preserving URL spelling."""
    return _SESSION.sub(r"\g<prefix><SESSION>", url)


def find_secret_leaks(text: str, secrets=()) -> list[str]:
    """Return categories only, so findings can be reported without raw data."""
    findings = []
    if any(secret and secret in text for secret in secrets):
        findings.append("literal secret")
    if _COOKIE_HEADER.search(text):
        findings.append("cookie header")
    if _SESSION.search(text):
        findings.append("APEX session token")
    return findings


def assert_sanitized(text: str, secrets=()) -> None:
    """Reject text containing a known secret, cookie header, or session token."""
    findings = find_secret_leaks(text, secrets)
    if findings:
        raise AssertionError("Unsafe output: " + ", ".join(findings))
