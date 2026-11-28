"""Tests der Abschaltlogik ohne Google-Zugriff."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import main


def _event(cost: float) -> SimpleNamespace:
    payload = {"costAmount": cost, "budgetAmount": 1.0, "currencyCode": "EUR"}
    data = base64.b64encode(json.dumps(payload).encode()).decode()
    return SimpleNamespace(data={"message": {"data": data}})


class _Call:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class FakeBilling:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self.updates: list[dict] = []

    def projects(self):
        return self

    def getBillingInfo(self, name: str):  # noqa: N802 (Google-API-Name)
        return _Call({"name": name, "billingEnabled": self.enabled})

    def updateBillingInfo(self, name: str, body: dict):  # noqa: N802
        self.updates.append({"name": name, "body": body})
        self.enabled = False
        return _Call({})


def test_parse_and_threshold() -> None:
    notification = main.parse_notification(_event(0.004).data)
    assert notification["costAmount"] == 0.004
    assert not main.should_disable(notification, 0.01)
    assert main.should_disable({"costAmount": 0.01}, 0.01)
    assert main.should_disable({"costAmount": 3.5}, 0.01)
    assert not main.should_disable({}, 0.01)


def test_disable_billing_detaches_account_once() -> None:
    billing = FakeBilling(enabled=True)
    assert main.disable_billing("p1", billing) == "deaktiviert"
    assert billing.updates == [{"name": "projects/p1", "body": {"billingAccountName": ""}}]
    assert main.disable_billing("p1", billing) == "bereits deaktiviert"
    assert len(billing.updates) == 1


def test_handler_only_acts_above_threshold(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(main, "PROJECT_ID", "p1")
    monkeypatch.setattr(main, "disable_billing", lambda pid: calls.append(pid) or "deaktiviert")
    main.stop_billing(_event(0.0))
    assert calls == []
    main.stop_billing(_event(0.02))
    assert calls == ["p1"]
