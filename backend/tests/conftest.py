"""Shared fixtures for backend API tests (/app/backend/tests). Do NOT re-create this file; add
app-specific fixtures below the marker at the bottom.

Tests hit the live uvicorn backend, the same process the app and the preview use, not an in-process
ASGI app. BASE_URL is resolved from, in order: the EXPO_PUBLIC_BACKEND_URL env var, EXPO_BACKEND_URL,
the EXPO_PUBLIC_BACKEND_URL line in /app/frontend/.env. There is no localhost default on purpose:
tests must exercise the public URL the user sees. If none is set, `base_url` fails with a clear message.
"""

import os
from pathlib import Path

import pytest
import requests

_FRONTEND_ENV = Path(__file__).resolve().parents[2] / "frontend" / ".env"


def _from_frontend_env() -> str:
    try:
        for line in _FRONTEND_ENV.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "EXPO_PUBLIC_BACKEND_URL":
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def resolve_base_url() -> str:
    """Public backend URL without a trailing slash, or "" when nothing is configured."""
    url = (
        os.environ.get("EXPO_PUBLIC_BACKEND_URL")
        or os.environ.get("EXPO_BACKEND_URL")
        or _from_frontend_env()
    )
    return url.strip().rstrip("/")


BASE_URL = resolve_base_url()
API_URL = f"{BASE_URL}/api"

_MISSING = (
    "Backend URL is not configured: set EXPO_PUBLIC_BACKEND_URL, or make sure "
    f"{_FRONTEND_ENV} has an EXPO_PUBLIC_BACKEND_URL line."
)


def api_url(path: str = "") -> str:
    """Absolute URL for an /api route: api_url("/status") -> <BASE_URL>/api/status."""
    if not BASE_URL:
        raise RuntimeError(_MISSING)
    return f"{API_URL}{path}"


@pytest.fixture(scope="session")
def base_url() -> str:
    if not BASE_URL:
        pytest.fail(_MISSING, pytrace=False)
    return BASE_URL


@pytest.fixture(scope="session")
def api_base(base_url: str) -> str:
    return f"{base_url}/api"


@pytest.fixture
def client(base_url: str):
    """requests.Session for endpoint tests. Build URLs with api_url("/things").

    Example:
        def test_status(client):
            assert client.get(api_url("/status")).status_code == 200
    """
    with requests.Session() as session:
        yield session


# --- app-specific fixtures below this line ---
