"""Tests für Zugangspasswort und Ratenbegrenzung."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from app.security import RateLimiter
from tests.test_api import _payload


def test_password_required_for_optimize(client_factory, monkeypatch) -> None:
    monkeypatch.setenv("APP_PASSWORD", "geheim")
    client, calls = client_factory()
    assert client.get("/api/health").json()["password_required"] is True

    response = client.post("/api/optimize", json=_payload())
    assert response.status_code == 401
    wrong = client.post("/api/optimize", json=_payload(), headers={"X-App-Password": "falsch"})
    assert wrong.status_code == 401
    assert calls == []  # keine kostenpflichtige Google-Anfrage ohne Passwort

    ok = client.post("/api/optimize", json=_payload(), headers={"X-App-Password": "geheim"})
    assert ok.status_code == 200


def test_auth_check_endpoint(client_factory, monkeypatch) -> None:
    monkeypatch.setenv("APP_PASSWORD", "geheim")
    client, _ = client_factory()
    assert client.post("/api/auth/check", headers={"X-App-Password": "geheim"}).status_code == 200
    assert client.post("/api/auth/check", headers={"X-App-Password": "x"}).status_code == 401


def test_auth_check_is_rate_limited(client_factory, monkeypatch) -> None:
    monkeypatch.setenv("APP_PASSWORD", "geheim")
    client, _ = client_factory()
    codes = [
        client.post("/api/auth/check", headers={"X-App-Password": "x"}).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_no_password_configured_means_open_access(client_factory) -> None:
    client, _ = client_factory()
    assert client.get("/api/health").json()["password_required"] is False
    assert client.post("/api/optimize", json=_payload()).status_code == 200


def test_rate_limit_per_client_ip(client_factory, monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    client, _ = client_factory()
    a = {"X-Forwarded-For": "203.0.113.1"}
    b = {"X-Forwarded-For": "203.0.113.2, 10.0.0.1"}
    assert client.post("/api/optimize", json=_payload(), headers=a).status_code == 200
    assert client.post("/api/optimize", json=_payload(), headers=a).status_code == 200
    blocked = client.post("/api/optimize", json=_payload(), headers=a)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert client.post("/api/optimize", json=_payload(), headers=b).status_code == 200


def test_sliding_window_and_daily_cap() -> None:
    now = [0.0]
    day = [date(2026, 1, 1)]
    rl = RateLimiter(clock=lambda: now[0], today=lambda: day[0])
    rl.check("ip", per_minute=1, per_day=3)
    with pytest.raises(HTTPException) as exc:
        rl.check("ip", per_minute=1, per_day=3)
    assert exc.value.status_code == 429
    now[0] = 60.0  # Fenster abgelaufen
    rl.check("ip", per_minute=1, per_day=3)
    rl.check("other", per_minute=1, per_day=3)
    with pytest.raises(HTTPException) as exc:
        rl.check("third", per_minute=1, per_day=3)
    assert "Tageskontingent" in exc.value.detail
    day[0] = date(2026, 1, 2)  # neuer Tag
    rl.check("third", per_minute=1, per_day=3)
