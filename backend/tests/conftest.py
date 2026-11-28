from __future__ import annotations

from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

import main
from app.google_routes import RoutesClient
from app.security import auth_limiter, limiter
from tests.test_api import make_handler


@pytest.fixture(autouse=True)
def _reset_security(monkeypatch: pytest.MonkeyPatch) -> None:
    """Jeder Test startet ohne Passwort und mit leeren Ratenzählern."""
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.delenv("RATE_LIMIT_PER_MINUTE", raising=False)
    monkeypatch.delenv("DAILY_REQUEST_LIMIT", raising=False)
    limiter.reset()
    auth_limiter.reset()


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
