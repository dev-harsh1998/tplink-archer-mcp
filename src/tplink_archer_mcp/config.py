"""Config + secret resolution.

Password resolution order:
    1. TPLINK_ARCHER_PASSWORD env var (for CI / non-Mac use)
    2. macOS Keychain entry  (service=tplink-archer-mcp, account=<host>)

Web UI scheme (TPLINK_ARCHER_SCHEME): "http", "https" or "auto" (default).
Newer firmware (e.g. Archer BE550 1.4.x) serves the admin UI only over HTTPS
and answers plain HTTP with an "upgraded to HTTPS" onboarding page; "auto"
detects that.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass


KEYCHAIN_SERVICE = "tplink-archer-mcp"
DEFAULT_HOST = "192.168.0.1"
DEFAULT_USERNAME = "admin"
DEFAULT_SCHEME = "auto"


@dataclass(frozen=True)
class RouterConfig:
    host: str
    username: str
    password: str
    scheme: str = DEFAULT_SCHEME


def _keychain_get(account: str) -> str | None:
    """Read a password from macOS Keychain. Returns None if not found / not on Mac."""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            pw = result.stdout.rstrip("\n")
            return pw or None
    except FileNotFoundError:
        # `security` only exists on macOS
        return None
    return None


def keychain_set(account: str, password: str) -> None:
    """Store/update a password in macOS Keychain. Raises if not on macOS."""
    subprocess.run(
        [
            "security",
            "add-generic-password",
            "-s", KEYCHAIN_SERVICE,
            "-a", account,
            "-w", password,
            "-U",  # update if exists
        ],
        check=True,
    )


def load_config() -> RouterConfig:
    host = os.getenv("TPLINK_ARCHER_HOST", DEFAULT_HOST)
    username = os.getenv("TPLINK_ARCHER_USERNAME", DEFAULT_USERNAME)
    password = os.getenv("TPLINK_ARCHER_PASSWORD") or _keychain_get(host)
    if not password:
        raise RuntimeError(
            f"No password found. Either set TPLINK_ARCHER_PASSWORD or store one in Keychain:\n"
            f'  security add-generic-password -s "{KEYCHAIN_SERVICE}" -a "{host}" -w "<pw>" -U'
        )
    scheme = os.getenv("TPLINK_ARCHER_SCHEME", DEFAULT_SCHEME).strip().lower()
    if scheme not in {"auto", "http", "https"}:
        raise RuntimeError("TPLINK_ARCHER_SCHEME must be one of: auto, http, https")
    return RouterConfig(host=host, username=username, password=password, scheme=scheme)


def web_base_url(cfg: RouterConfig) -> str:
    """Base URL of the router web UI, resolving scheme="auto".

    auto: probe http://<host>/ without following redirects. If it redirects to
    https:// or to the HTTPS-upgrade onboarding page, and https://<host>/
    answers, use HTTPS; otherwise HTTP.
    """
    if cfg.scheme in {"http", "https"}:
        return f"{cfg.scheme}://{cfg.host}"
    import httpx

    try:
        r = httpx.get(f"http://{cfg.host}/", follow_redirects=False, timeout=5)
        loc = r.headers.get("location", "")
        if loc.startswith("https://") or "onboarding" in loc:
            httpx.get(f"https://{cfg.host}/", verify=False, follow_redirects=False, timeout=5)
            return f"https://{cfg.host}"
    except httpx.HTTPError:
        pass
    return f"http://{cfg.host}"
