from __future__ import annotations

import os

os.environ.setdefault("TMS_PREWARM", "0")  # kein Demodatensatz im Hintergrund
os.environ.setdefault("TMS_LIVE_STORE", "memory")  # Betriebsdaten nur im Speicher
os.environ.setdefault("TMS_GEOCODER", "off")  # keine Netzabfragen in Tests

from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

import main
from app.google_routes import RoutesClient
from app.security import auth_limiter, autocomplete_limiter, limiter
from app.tms import api as tms_api
from app.usage import reset_memory_store
from tests.test_api import make_handler


@pytest.fixture(autouse=True)
def _reset_security(monkeypatch: pytest.MonkeyPatch) -> None:
    """Jeder Test startet ohne Passwort, mit leeren Zählern und im Modus full.

    Tests des Kostenlos-Modus setzen COST_MODE=free ausdrücklich.
    """
    monkeypatch.setenv("COST_MODE", "full")
    monkeypatch.setenv("USAGE_STORE", "memory")
    monkeypatch.setenv("DAILY_FRACTION", "0")  # Tagesgrenze nur in eigenen Tests
    for name in (
        "MAX_STOPS",
        "FREE_MATRIX_ELEMENTS_PER_MONTH",
        "FREE_ROUTES_PER_MONTH",
        "FREE_AUTOCOMPLETE_PER_MONTH",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.delenv("RATE_LIMIT_PER_MINUTE", raising=False)
    monkeypatch.delenv("DAILY_REQUEST_LIMIT", raising=False)
    limiter.reset()
    auth_limiter.reset()
    autocomplete_limiter.reset()
    tms_api.login_limiter.reset()
    tms_api.geocode_limiter.reset()
    reset_memory_store()


@pytest.fixture
def client_factory() -> Iterator[Callable[..., tuple[TestClient, list[dict]]]]:
    def factory(**kwargs: object) -> tuple[TestClient, list[dict]]:
        handler, calls = make_handler(**kwargs)  # type: ignore[arg-type]
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        main.app.dependency_overrides[main.get_routes_client] = lambda: RoutesClient(
            "test-key", http=http
        )
        return TestClient(main.app), calls

    yield factory
    main.app.dependency_overrides.clear()
