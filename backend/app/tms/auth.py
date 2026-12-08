"""Anmeldung, Sitzungen und Rollen.

- **Demo:** Sitzung ohne Passwort; Rolle frei wählbar (zur Vorführung). Jede Sitzung
  arbeitet in einer eigenen Sandbox (``sid``). Über den Sitzungscode kann z. B. die
  Fahrer-App auf dem Smartphone derselben Sandbox beitreten.
- **Betrieb:** Anmeldung mit E-Mail und Passwort (scrypt-Hash, RFC 7914). Das erste
  Administratorkonto wird aus ``TMS_ADMIN_PASSWORD`` (Secret) angelegt, solange noch kein
  Benutzer existiert.

Sitzungstoken: Base64url(JSON) + HMAC-SHA256 mit ``TMS_SESSION_SECRET``, Laufzeit 12 h.
Fehlt das Secret, wird beim Start ein zufälliges erzeugt (Sitzungen enden mit dem Prozess).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from ..timeplan import LOCAL_TZ
from .domain import Role, User

if TYPE_CHECKING:
    from .runtime import Workspace

TOKEN_TTL_S = 12 * 3600
_SECRET = (os.getenv("TMS_SESSION_SECRET") or secrets.token_urlsafe(32)).encode()

PERMISSIONS: dict[str, frozenset[Role]] = {
    "read": frozenset({Role.ADMIN, Role.DISPATCHER, Role.CONTROLLING, Role.VIEWER}),
    "finance": frozenset({Role.ADMIN, Role.DISPATCHER, Role.CONTROLLING}),
    "orders": frozenset({Role.ADMIN, Role.DISPATCHER}),
    "dispatch": frozenset({Role.ADMIN, Role.DISPATCHER}),
    "masterdata": frozenset({Role.ADMIN, Role.DISPATCHER}),
    "customers": frozenset({Role.ADMIN, Role.DISPATCHER, Role.CONTROLLING}),
    "incidents": frozenset({Role.ADMIN, Role.DISPATCHER}),
    "simulation": frozenset({Role.ADMIN, Role.DISPATCHER}),
    "settings": frozenset({Role.ADMIN}),
    "users": frozenset({Role.ADMIN}),
    "audit": frozenset({Role.ADMIN, Role.CONTROLLING}),
    "driver_app": frozenset({Role.DRIVER, Role.ADMIN, Role.DISPATCHER}),
}

ROLE_LABELS = {
    Role.ADMIN: "Administrator",
    Role.DISPATCHER: "Disponent",
    Role.CONTROLLING: "Controlling",
    Role.DRIVER: "Fahrer",
    Role.VIEWER: "Lesezugriff",
}


@dataclass(frozen=True)
class Principal:
    workspace: str  # "demo" | "live"
    role: Role
    name: str
    user_id: str | None = None
    driver_id: str | None = None
    sid: str | None = None  # Demo-Sandbox
    device: str | None = None  # Kopplung des Fahrergeräts (nur über Kopplungscode)

    def can(self, permission: str) -> bool:
        return self.role in PERMISSIONS[permission]

    @property
    def label(self) -> str:
        return self.name


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(p: Principal, ttl_s: int = TOKEN_TTL_S) -> str:
    payload = {
        "ws": p.workspace,
        "role": p.role.value,
        "name": p.name,
        "uid": p.user_id,
        "drv": p.driver_id,
        "sid": p.sid,
        "dev": p.device,
        "exp": int(time.time()) + ttl_s,
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_SECRET, body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_token(token: str) -> Principal | None:
    try:
        body, sig = token.split(".", 1)
        expected = _b64(hmac.new(_SECRET, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_unb64(body))
        if int(payload["exp"]) < time.time():
            return None
        return Principal(
            workspace=payload["ws"],
            role=Role(payload["role"]),
            name=payload["name"],
            user_id=payload.get("uid"),
            driver_id=payload.get("drv"),
            sid=payload.get("sid"),
            device=payload.get("dev"),
        )
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


# --------------------------------------------------------------------------- Passwörter

_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        actual = hashlib.scrypt(
            password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=32
        )
        return hmac.compare_digest(actual, _unb64(digest))
    except (ValueError, TypeError):
        return False


def validate_password(password: str) -> None:
    if len(password) < 10:
        raise ValueError("Das Passwort muss mindestens 10 Zeichen lang sein")


def bootstrap_admin(ws: Workspace) -> None:
    """Erstes Administratorkonto aus dem Secret anlegen, wenn noch kein Benutzer existiert."""
    if ws.dataset.users:
        return
    password = os.getenv("TMS_ADMIN_PASSWORD", "")
    if not password:
        return
    email = os.getenv("TMS_ADMIN_EMAIL", "admin@tms.local").strip().lower()
    user = User(
        id="U-001",
        email=email,
        name="Administrator",
        role=Role.ADMIN,
        password_hash=hash_password(password),
        created_at=datetime.now(LOCAL_TZ),
    )
    ws.dataset.users[user.id] = user
    ws.dataset.counters["user"] = 1
    ws.mark("users", user)
    ws.save_meta()
    ws.flush()


def setup_state(ws: Workspace) -> str:
    """ready | needs_admin (kein Benutzer und kein Secret gesetzt)."""
    return "ready" if ws.dataset.users else "needs_admin"
