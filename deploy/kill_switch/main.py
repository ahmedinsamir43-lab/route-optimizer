"""Notabschaltung: trennt das Projekt vom Rechnungskonto, sobald Kosten entstehen.

Ausgelöst durch Budget-Benachrichtigungen (Pub/Sub). Cloud Billing sendet mehrmals
täglich den aktuellen Monatsstand (costAmount). Übersteigt er MAX_COST, wird die
Abrechnung für das Projekt deaktiviert; damit stoppen alle kostenpflichtigen Dienste.

Wichtig: Budgetdaten treffen mit Verzögerung ein. Kosten, die zwischen Entstehung und
Meldung anfallen, kann diese Funktion nicht verhindern.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

import functions_framework
from googleapiclient import discovery

PROJECT_ID = os.environ.get("TARGET_PROJECT_ID", "")
MAX_COST = float(os.environ.get("MAX_COST", "0.01"))


def parse_notification(event_data: dict[str, Any]) -> dict[str, Any]:
    raw = base64.b64decode(event_data["message"]["data"]).decode("utf-8")
    return json.loads(raw)


def should_disable(notification: dict[str, Any], max_cost: float) -> bool:
    return float(notification.get("costAmount", 0.0)) >= max_cost


def disable_billing(project_id: str, billing: Any | None = None) -> str:
    billing = billing or discovery.build("cloudbilling", "v1", cache_discovery=False)
    name = f"projects/{project_id}"
    projects = billing.projects()
    info = projects.getBillingInfo(name=name).execute()
    if not info.get("billingEnabled"):
        return "bereits deaktiviert"
    projects.updateBillingInfo(name=name, body={"billingAccountName": ""}).execute()
    return "deaktiviert"


@functions_framework.cloud_event
def stop_billing(cloud_event: Any) -> None:
    notification = parse_notification(cloud_event.data)
    cost = notification.get("costAmount")
    currency = notification.get("currencyCode", "")
    if not should_disable(notification, MAX_COST):
        print(f"Keine Aktion: Kosten {cost} {currency} < Grenze {MAX_COST} {currency}")
        return
    if not PROJECT_ID:
        raise RuntimeError("TARGET_PROJECT_ID ist nicht gesetzt")
    result = disable_billing(PROJECT_ID)
    print(f"Kosten {cost} {currency} >= {MAX_COST}: Abrechnung für {PROJECT_ID} {result}")
