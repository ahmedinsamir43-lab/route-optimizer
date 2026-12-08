"""REST-Schnittstellen des TMS unter /api/tms.

- Anmeldung: ``Authorization: Bearer <Token>`` (siehe ``auth``). Demo-Sitzungen arbeiten
  in einer eigenen Sandbox, Betriebssitzungen im gemeinsamen, persistenten Bereich.
- Rollen und Rechte: ``auth.PERMISSIONS``; jede schreibende Aktion wird protokolliert.
- Alle Antworten tragen ``meta.source``/``meta.simulated`` (Kennzeichnung simulierter Daten).
- Keine Abfragen bei kostenpflichtigen Karten- oder Routinganbietern; die Adresssuche
  nutzt das Ortsverzeichnis bzw. optional OpenStreetMap Nominatim (kostenfrei).
"""

from __future__ import annotations

import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..security import RateLimiter, client_ip
from ..timeplan import LOCAL_TZ
from . import commands as cmd
from . import operations as ops
from . import proposals as prop
from .alerts import detect
from .analytics import (
    active_lives,
    compute_kpis,
    daily_stats,
    effective_order_statuses,
    finance,
    period_analytics,
    period_range,
)
from .auth import (
    PERMISSIONS,
    ROLE_LABELS,
    TOKEN_TTL_S,
    Principal,
    check_password,
    hash_password,
    issue_token,
    setup_state,
    validate_password,
    verify_token,
)
from .commands import TmsError
from .config import EDITABLE_SETTINGS, config_to_dict
from .devices import client_kind
from .domain import Role, TourStatus
from .execution import evaluate_tour
from .geocode import nominatim_enabled, search
from .runtime import Actor, Runtime, SimClock, Snapshot, Workspace, get_runtime
from .schemas import (
    AbsenceIn,
    ActivityIn,
    AutoPlanIn,
    CustomerIn,
    DemoLoginIn,
    DepotIn,
    DriverEventIn,
    DriverIn,
    DriverIncidentIn,
    DutyIn,
    IncidentActionIn,
    LoginIn,
    MaintenanceIn,
    MessageIn,
    MessageReadIn,
    OrderIn,
    OrderStatusIn,
    PairIn,
    PairRedeemIn,
    PasswordChangeIn,
    PositionBatchIn,
    PositionIn,
    ReasonIn,
    ReplacementIn,
    ScenarioIn,
    SettingsIn,
    SimControlIn,
    StopCompleteIn,
    StopFailIn,
    TourIn,
    TourOrdersIn,
    TourPatch,
    UserIn,
    UserPatch,
    VehicleIn,
)
from .views import customer_rows, driver_rows, order_rows, tour_detail, tour_row, vehicle_rows

router = APIRouter(prefix="/api/tms", tags=["tms"])
login_limiter = RateLimiter()
geocode_limiter = RateLimiter()


# =========================================================================== Kontext


@dataclass
class Ctx:
    principal: Principal
    ws: Workspace
    runtime: Runtime

    @property
    def actor(self) -> Actor:
        return Actor(user=self.principal.name, role=self.principal.role.value)

    def read(self) -> Snapshot:
        return self.ws.snapshot()


def _principal(authorization: Annotated[str | None, Header()] = None) -> Principal:
    token = (authorization or "").removeprefix("Bearer ").strip()
    principal = verify_token(token) if token else None
    if principal is None:
        raise HTTPException(status_code=401, detail="Anmeldung erforderlich oder abgelaufen")
    return principal


_DEVICE_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _device_id(header: str | None) -> str | None:
    """Gerätekennung der Fahrer-App (zufällig, lokal gespeichert); ungültige Werte verwerfen."""
    value = (header or "").strip()
    return value if _DEVICE_ID.match(value) else None


def _check_device(p: Principal, ws: Workspace, device_header: str | None) -> None:
    """Gekoppeltes Fahrergerät: gilt die Kopplung aus dem Token noch?"""
    if p.role != Role.DRIVER or not p.device or not p.driver_id:
        return
    driver = ws.dataset.drivers.get(p.driver_id)
    problem = ops.device_problem(driver, p.device)
    if problem is not None:
        raise HTTPException(
            status_code=401,
            detail=f"{problem} Bitte das Gerät neu koppeln.",
            headers={"X-TMS-Reason": "device-unpaired"},
        )
    if driver is not None and driver.device is None:
        actor = Actor(user=p.name, role=p.role.value)
        with ws.change(actor, "device_adopt", "driver", driver.id, audit=False) as s:
            ops.adopt_device(s, driver.id, p.device, _device_id(device_header))


def _ctx(
    principal: Annotated[Principal, Depends(_principal)],
    runtime: Annotated[Runtime, Depends(get_runtime)],
    x_tms_device: Annotated[str | None, Header()] = None,
) -> Ctx:
    if principal.workspace == "demo":
        _, ws, _ = runtime.demo.sandbox(principal.sid)
        _check_device(principal, ws, x_tms_device)
        return Ctx(principal, ws, runtime)
    ws = runtime.live.workspace()
    user = ws.dataset.users.get(principal.user_id or "")
    if user is None or not user.active:
        raise HTTPException(status_code=401, detail="Benutzerkonto ist nicht (mehr) aktiv")
    if user.role != principal.role:
        raise HTTPException(status_code=401, detail="Rolle wurde geändert – bitte neu anmelden")
    _check_device(principal, ws, x_tms_device)
    return Ctx(principal, ws, runtime)


def need(permission: str) -> Callable[..., Ctx]:
    def dep(ctx: Annotated[Ctx, Depends(_ctx)]) -> Ctx:
        if not ctx.principal.can(permission):
            raise HTTPException(status_code=403, detail="Keine Berechtigung für diese Aktion")
        return ctx

    return dep


Read = Annotated[Ctx, Depends(need("read"))]
Finance = Annotated[Ctx, Depends(need("finance"))]
Orders = Annotated[Ctx, Depends(need("orders"))]
Dispatch = Annotated[Ctx, Depends(need("dispatch"))]
MasterData = Annotated[Ctx, Depends(need("masterdata"))]
Customers = Annotated[Ctx, Depends(need("customers"))]
Incidents = Annotated[Ctx, Depends(need("incidents"))]
Simulation = Annotated[Ctx, Depends(need("simulation"))]
Settings = Annotated[Ctx, Depends(need("settings"))]
Users = Annotated[Ctx, Depends(need("users"))]
Audit = Annotated[Ctx, Depends(need("audit"))]


def _driver_app(
    ctx: Annotated[Ctx, Depends(need("driver_app"))],
    x_tms_client: Annotated[str | None, Header()] = None,
) -> Ctx:
    # Jede Anfrage eines Fahrergeräts zählt als Lebenszeichen (Gerätestatus in der Disposition)
    if ctx.principal.role == Role.DRIVER and ctx.principal.driver_id:
        ctx.ws.devices.seen(ctx.principal.driver_id, client_kind(x_tms_client))
    return ctx


DriverApp = Annotated[Ctx, Depends(_driver_app)]
AnyUser = Annotated[Ctx, Depends(_ctx)]


def _meta(s: Snapshot) -> dict[str, object]:
    clock = s.clock
    return {
        "source": s.dataset.source,
        "simulated": s.dataset.simulated,
        "day": s.dataset.day.isoformat(),
        "now": s.now.isoformat(),
        "clock": {
            "running": clock.running,
            "speed": clock.speed,
            "controllable": clock.controllable,
        },
        "generated_at": s.dataset.generated_at.isoformat(),
        "routing": "geschätzt (Luftlinie × Umwegfaktor), keine Anbieterabfragen",
    }


def _lock(ctx: Ctx):  # noqa: ANN202
    return ctx.ws.lock


def install(app: FastAPI) -> None:
    @app.exception_handler(TmsError)
    async def _tms_error(_: Request, exc: TmsError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"detail": exc.message})

    app.include_router(router)


# =========================================================================== Anmeldung


DEVICE_TOKEN_TTL_S = 7 * 24 * 3600  # gekoppelte Geräte: widerrufbar über die Kopplung


def _session(p: Principal) -> dict[str, object]:
    return {
        "token": issue_token(p, DEVICE_TOKEN_TTL_S if p.device else TOKEN_TTL_S),
        "principal": _principal_view(p),
    }


def _principal_view(p: Principal) -> dict[str, object]:
    return {
        "workspace": p.workspace,
        "role": p.role.value,
        "role_label": ROLE_LABELS[p.role],
        "name": p.name,
        "user_id": p.user_id,
        "driver_id": p.driver_id,
        "sid": p.sid,
        "permissions": sorted(k for k, roles in PERMISSIONS.items() if p.role in roles),
    }


@router.get("/auth/config")
def auth_config(runtime: Annotated[Runtime, Depends(get_runtime)]) -> dict[str, object]:
    try:
        live = setup_state(runtime.live.workspace())
    except Exception:  # Speicher nicht erreichbar: Demo bleibt nutzbar
        live = "unavailable"
    return {
        "demo": True,
        "live": live,
        "roles": [{"role": r.value, "label": ROLE_LABELS[r]} for r in Role],
        "geocoder": "nominatim" if nominatim_enabled() else "gazetteer",
    }


@router.post("/auth/demo")
def demo_login(
    body: DemoLoginIn, runtime: Annotated[Runtime, Depends(get_runtime)]
) -> dict[str, object]:
    sid, ws, created = runtime.demo.sandbox(body.sid)
    role = Role(body.role)
    driver_id = None
    name = f"Demo – {ROLE_LABELS[role]}"
    if role == Role.DRIVER:
        ds = ws.dataset
        driver_id = body.driver_id
        if driver_id is None:
            today = [t for t in ds.tours_on(ds.day) if t.status != TourStatus.CANCELLED]
            today.sort(key=lambda t: t.planned_start, reverse=True)
            driver_id = today[0].driver_id if today else next(iter(ds.drivers), None)
        if driver_id not in ds.drivers:
            raise HTTPException(status_code=422, detail="Fahrer nicht gefunden")
        name = f"{ds.drivers[driver_id].name} (Demo)"
    p = Principal(workspace="demo", role=role, name=name, driver_id=driver_id, sid=sid)
    return {**_session(p), "sandbox_created": created}


@router.post("/auth/login")
def login(
    body: LoginIn, request: Request, runtime: Annotated[Runtime, Depends(get_runtime)]
) -> dict[str, object]:
    login_limiter.check(client_ip(request), per_minute=8, per_day=0)
    ws = runtime.live.workspace()
    email = body.email.strip().lower()
    with ws.lock:
        user = next((u for u in ws.dataset.users.values() if u.email == email), None)
        # Prüfung auch ohne Treffer (gleiche Laufzeit, keine Benutzeraufzählung)
        ok = check_password(body.password, user.password_hash if user else hash_dummy())
        if user is None or not ok or not user.active:
            raise HTTPException(status_code=401, detail="E-Mail oder Passwort ist falsch")
        user.last_login = datetime.now(LOCAL_TZ)
        ws.mark("users", user)
        ws.flush()
    p = Principal(
        workspace="live", role=user.role, name=user.name, user_id=user.id, driver_id=user.driver_id
    )
    return _session(p)


_DUMMY: list[str] = []


def hash_dummy() -> str:
    if not _DUMMY:
        _DUMMY.append(hash_password("dummy-password-0000"))
    return _DUMMY[0]


@router.get("/auth/me")
def me(ctx: AnyUser) -> dict[str, object]:
    return {"principal": _principal_view(ctx.principal), "meta": _meta(ctx.read())}


@router.post("/auth/password")
def change_password(body: PasswordChangeIn, ctx: AnyUser) -> dict[str, bool]:
    if ctx.principal.workspace != "live":
        raise HTTPException(status_code=409, detail="In der Demo gibt es keine Passwörter")
    try:
        validate_password(body.new)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with ctx.ws.change(ctx.actor, "password_change", "user", ctx.principal.user_id) as s:
        user = s.dataset.users[ctx.principal.user_id or ""]
        if not check_password(body.current, user.password_hash):
            raise TmsError("Aktuelles Passwort ist falsch", 403)
        user.password_hash = hash_password(body.new)
        s.mark("users", user)
    return {"ok": True}


# =========================================================================== Gerätekopplung
#
# Die Disposition erzeugt für einen Fahrer einen sechsstelligen Kopplungscode (auch als
# QR-Code). Das Fahrergerät löst ihn einmalig ein und erhält eine Fahrersitzung im selben
# Arbeitsbereich – in der Demo dieselbe Sandbox wie die Disposition. Codes liegen nur im
# Arbeitsspeicher (eine Backend-Instanz), gelten 10 Minuten und nur einmal.

PAIR_TTL_S = 600


@dataclass
class _Pairing:
    workspace: str
    sid: str | None
    driver_id: str
    user_id: str | None
    expires: float


@dataclass
class _Redeemed:
    pairing: _Pairing
    at: datetime
    client: str


_pairings: dict[str, _Pairing] = {}
# eingelöste Codes: für die Bestätigung im Kopplungsdialog noch eine Weile abrufbar
_redeemed: dict[str, _Redeemed] = {}
_pair_lock = threading.Lock()


def _purge_pairings(now: float) -> None:
    for code in [c for c, p in _pairings.items() if p.expires <= now]:
        del _pairings[code]
    for code in [c for c, r in _redeemed.items() if r.pairing.expires + PAIR_TTL_S <= now]:
        del _redeemed[code]


@router.post("/auth/pair", status_code=201)
def pair_create(body: PairIn, ctx: Dispatch) -> dict[str, object]:
    p = ctx.principal
    with ctx.ws.change(ctx.actor, "pair_device", "driver", body.driver_id) as s:
        driver = s.dataset.drivers.get(body.driver_id)
        if driver is None:
            raise TmsError("Fahrer nicht gefunden", 404)
        if not driver.active:
            raise TmsError("Fahrer ist deaktiviert", 409)
        user_id = None
        if p.workspace == "live":
            user_id = ops.device_user_for_driver(s, body.driver_id).id
        name = driver.name
    now = time.time()
    with _pair_lock:
        _purge_pairings(now)
        if len(_pairings) > 500:
            raise HTTPException(status_code=429, detail="Zu viele offene Kopplungscodes")
        code = f"{secrets.randbelow(1_000_000):06d}"
        while code in _pairings:
            code = f"{secrets.randbelow(1_000_000):06d}"
        _pairings[code] = _Pairing(p.workspace, p.sid, body.driver_id, user_id, now + PAIR_TTL_S)
    return {
        "code": code,
        "expires_at": (datetime.now(LOCAL_TZ) + timedelta(seconds=PAIR_TTL_S)).isoformat(),
        "ttl_seconds": PAIR_TTL_S,
        "driver": {"id": body.driver_id, "name": name},
        "path": f"/fahrer-app?code={code}",
    }


DEFAULT_APK_URL = (
    "https://github.com/ahmedinsamir43-lab/route-optimizer/releases/download/"
    "fahrer-app/tms-fahrer.apk"
)


@router.get("/app/info")
def app_info() -> dict[str, object]:
    """Öffentlich: Bezugsquelle der Android-Fahrer-App (Download-Link für den QR-Code)."""
    url = os.getenv("TMS_ANDROID_APK_URL", DEFAULT_APK_URL).strip()
    return {
        "android": {
            "url": url or None,
            "package": "de.tmsdemo.fahrer",
            "min_android": "7.0",
            "signed_for_store": False,
        }
    }


@router.get("/auth/pair/{code}")
def pair_status(code: str, ctx: Dispatch) -> dict[str, object]:
    """Stand eines Kopplungscodes für die Disposition: offen, eingelöst oder abgelaufen."""
    p = ctx.principal
    with _pair_lock:
        _purge_pairings(time.time())
        pending = _pairings.get(code)
        redeemed = _redeemed.get(code)
    pairing = pending or (redeemed.pairing if redeemed else None)
    if pairing is None or pairing.workspace != p.workspace or pairing.sid != p.sid:
        return {"code": code, "status": "expired"}
    if redeemed is not None:
        return {
            "code": code,
            "status": "redeemed",
            "redeemed_at": redeemed.at.isoformat(),
            "client": redeemed.client,
            "driver_id": pairing.driver_id,
        }
    return {"code": code, "status": "pending", "driver_id": pairing.driver_id}


def _restore_pairing(code: str, pairing: _Pairing) -> None:
    """Code bei abgewiesener Kopplung wieder gültig machen (bis zum ursprünglichen Ablauf)."""
    with _pair_lock:
        if pairing.expires > time.time():
            _pairings.setdefault(code, pairing)


def _mark_redeemed(code: str, pairing: _Pairing, client: str) -> None:
    with _pair_lock:
        _redeemed[code] = _Redeemed(pairing, datetime.now(LOCAL_TZ), client)


@router.post("/auth/pair/redeem")
def pair_redeem(
    body: PairRedeemIn,
    request: Request,
    runtime: Annotated[Runtime, Depends(get_runtime)],
    x_tms_client: Annotated[str | None, Header()] = None,
    x_tms_device: Annotated[str | None, Header()] = None,
) -> dict[str, object]:
    login_limiter.check(client_ip(request), per_minute=8, per_day=0)
    client = client_kind(x_tms_client)
    device_id = _device_id(x_tms_device)
    actor = Actor(user="Gerätekopplung", role="driver")
    now = time.time()
    with _pair_lock:
        _purge_pairings(now)
        pairing = _pairings.pop(body.code, None)
    if pairing is None:
        raise HTTPException(status_code=401, detail="Kopplungscode ist ungültig oder abgelaufen")
    if pairing.workspace == "demo":
        sid, ws, _ = runtime.demo.sandbox(pairing.sid)
        driver = ws.dataset.drivers.get(pairing.driver_id)
        if driver is None:
            raise HTTPException(status_code=409, detail="Fahrer nicht mehr vorhanden")
        try:
            with ws.change(actor, "device_pair", "driver", driver.id) as s:
                binding, moved = ops.bind_device(s, driver.id, device_id, client)
        except TmsError:
            _restore_pairing(body.code, pairing)
            raise
        _devices_paired(ws, driver.id, client, moved)
        _mark_redeemed(body.code, pairing, client)
        p = Principal(
            workspace="demo",
            role=Role.DRIVER,
            name=f"{driver.name} (Demo)",
            driver_id=driver.id,
            sid=sid,
            device=binding.id,
        )
        return _session(p)
    ws = runtime.live.workspace()
    binding_id: str | None = None
    moved: list[str] = []
    with ws.change(actor, "device_login", "user", pairing.user_id) as s:
        user = s.dataset.users.get(pairing.user_id or "")
        if user is None or not user.active or user.role != Role.DRIVER:
            raise TmsError("Fahrerkonto ist nicht (mehr) aktiv", 409)
        if user.driver_id and user.driver_id in s.dataset.drivers:
            try:
                binding, moved = ops.bind_device(s, user.driver_id, device_id, client)
            except TmsError:
                _restore_pairing(body.code, pairing)
                raise
            binding_id = binding.id
        user.last_login = datetime.now(LOCAL_TZ)
        s.mark("users", user)
    if user.driver_id:
        _devices_paired(ws, user.driver_id, client, moved)
    _mark_redeemed(body.code, pairing, client)
    p = Principal(
        workspace="live",
        role=Role.DRIVER,
        name=user.name,
        user_id=user.id,
        driver_id=user.driver_id,
        device=binding_id,
    )
    return _session(p)


def _devices_paired(ws: Workspace, driver_id: str, client: str, moved: list[str]) -> None:
    """Gerätestatus nach der Kopplung; Fahrer, von denen das Gerät abgezogen wurde, leeren."""
    for other in moved:
        ws.devices.forget(other)
    ws.devices.seen(driver_id, client, paired=True)


# =========================================================================== Nachrichten
#
# Kurznachrichten zwischen Disposition und Fahrer-App. Die App fragt den Verlauf regelmäßig
# ab (kein Push-Dienst); ungelesene Nachrichten zeigt die Disposition je Fahrer an.


@router.get("/messages")
def messages_summary(ctx: Dispatch) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        return {"meta": _meta(s), "threads": ops.message_summary(s)}


@router.get("/messages/{driver_id}")
def messages_thread(driver_id: str, ctx: Dispatch) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        driver = s.dataset.drivers.get(driver_id)
        if driver is None:
            raise HTTPException(status_code=404, detail="Fahrer nicht gefunden")
        return {
            "meta": _meta(s),
            "driver": {"id": driver.id, "name": driver.name},
            "messages": [ops.message_view(m) for m in ops.thread(s, driver_id)],
        }


@router.post("/messages", status_code=201)
def messages_send(body: MessageIn, ctx: Dispatch) -> dict[str, object]:
    if not body.driver_id:
        raise HTTPException(status_code=422, detail="Empfänger (Fahrer) fehlt")
    with ctx.ws.change(ctx.actor, "message", "driver", body.driver_id) as s:
        msg = ops.send_message(
            s, body.driver_id, "dispatch", ctx.principal.name, body.text, body.tour_id
        )
    return {"message": ops.message_view(msg)}


@router.post("/messages/read")
def messages_read(body: MessageReadIn, ctx: Dispatch) -> dict[str, object]:
    if not body.driver_id:
        raise HTTPException(status_code=422, detail="Fahrer fehlt")
    with ctx.ws.change(ctx.actor, "message_read", "driver", body.driver_id, audit=False) as s:
        count = ops.mark_read(s, body.driver_id, "dispatch")
    return {"read": count}


@router.get("/driver/messages")
def driver_messages(ctx: DriverApp, driver_id: str | None = None) -> dict[str, object]:
    did = _duty_driver(ctx, driver_id)
    with _lock(ctx):
        s = ctx.read()
        msgs = ops.thread(s, did)
        return {
            "meta": _meta(s),
            "messages": [ops.message_view(m) for m in msgs],
            "unread": sum(1 for m in msgs if m.sender == "dispatch" and m.read_at is None),
        }


@router.post("/driver/messages", status_code=201)
def driver_message_send(
    body: MessageIn, ctx: DriverApp, driver_id: str | None = None
) -> dict[str, object]:
    did = _duty_driver(ctx, driver_id)
    with ctx.ws.change(ctx.actor, "message", "driver", did) as s:
        driver = s.dataset.drivers.get(did)
        author = driver.name if driver else ctx.principal.name
        msg = ops.send_message(s, did, "driver", author, body.text, body.tour_id)
    return {"message": ops.message_view(msg)}


@router.post("/driver/messages/read")
def driver_messages_read(ctx: DriverApp, driver_id: str | None = None) -> dict[str, object]:
    did = _duty_driver(ctx, driver_id)
    if ctx.principal.role != Role.DRIVER:
        return {"read": 0}  # Vorschau der Disposition markiert nichts als gelesen
    with ctx.ws.change(ctx.actor, "message_read", "driver", did, audit=False) as s:
        count = ops.mark_read(s, did, "driver")
    return {"read": count}


@router.get("/driver/status")
def driver_status(ctx: DriverApp, driver_id: str | None = None) -> dict[str, object]:
    """Kurzabfrage der Fahrer-App: ungelesene Nachrichten und offene Standortanfrage."""
    did = _duty_driver(ctx, driver_id)
    with _lock(ctx):
        s = ctx.read()
        unread = sum(
            1
            for m in s.dataset.messages.values()
            if m.driver_id == did and m.sender == "dispatch" and m.read_at is None
        )
    request = ctx.ws.devices.location_request(did)
    return {
        "unread": unread,
        "location_request": request.isoformat() if request else None,
    }


@router.post("/driver/location")
def driver_location(body: PositionIn, ctx: DriverApp) -> dict[str, object]:
    """Gerätestandort aus der Standortfreigabe der Fahrer-App – auch ohne laufende Tour.

    Läuft eine Tour des Fahrers, wird die Position zusätzlich als Positionsmeldung der Tour
    gespeichert (Live-Karte, Routenabweichung). Sonst bleibt sie nur im Arbeitsspeicher
    (Gerätestatus) und wird nicht dauerhaft gespeichert.
    """
    p = ctx.principal
    if p.role != Role.DRIVER or not p.driver_id:
        raise HTTPException(status_code=403, detail="Nur in einer Fahrersitzung")
    did = p.driver_id
    with _lock(ctx):
        tour_id = ops.running_tour_id(ctx.read(), did)
    stored = False
    if tour_id is not None:
        try:
            with ctx.ws.change(ctx.actor, "position", "tour", tour_id, audit=False) as s:
                stored = ops.driver_position(
                    s, tour_id, did, body.lat, body.lng, "driver_app", body.at
                )
        except TmsError:
            tour_id = None
    ctx.ws.devices.seen(
        did, "unknown", position_source="driver_app", position=(body.lat, body.lng, body.accuracy_m)
    )
    return {"ok": True, "tour_id": tour_id, "stored": stored}


@router.post("/driver/device/release")
def driver_device_release(ctx: DriverApp) -> dict[str, object]:
    """Abmeldung in der Fahrer-App: Kopplung dieses Geräts freigeben."""
    p = ctx.principal
    if p.role != Role.DRIVER or not p.device or not p.driver_id:
        return {"released": False}
    with ctx.ws.change(ctx.actor, "device_release", "driver", p.driver_id) as s:
        ops.release_device(s, p.driver_id, p.device)
    ctx.ws.devices.forget(p.driver_id)
    return {"released": True}


@router.post("/drivers/{driver_id}/device/unpair")
def driver_device_unpair(driver_id: str, ctx: Dispatch) -> dict[str, object]:
    """Fahrergerät entkoppeln: die Sitzung des Geräts endet bei seiner nächsten Anfrage."""
    with ctx.ws.change(ctx.actor, "device_unpair", "driver", driver_id) as s:
        ops.unpair_device(s, driver_id)
    ctx.ws.devices.forget(driver_id)
    return {"driver_id": driver_id, "unpaired": True}


@router.post("/drivers/{driver_id}/location/request")
def driver_location_request(driver_id: str, ctx: Dispatch) -> dict[str, object]:
    """Aktuellen Standort beim gekoppelten Gerät anfragen (Antwort innerhalb von etwa 10 s,
    sofern die Fahrer-App geöffnet ist und der Fahrer den Standort freigibt)."""
    with ctx.ws.change(ctx.actor, "location_request", "driver", driver_id) as s:
        driver = s.dataset.drivers.get(driver_id)
        if driver is None:
            raise TmsError("Fahrer nicht gefunden", 404)
        if driver.device is None:
            raise TmsError("Kein Gerät gekoppelt – Standort kann nicht angefragt werden", 409)
    at = ctx.ws.devices.request_location(driver_id)
    return {
        "driver_id": driver_id,
        "requested_at": at.isoformat(),
        "device": ctx.ws.devices.view(driver_id),
    }


# =========================================================================== Lesen


@router.get("/overview")
def overview(ctx: Read) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        ds = s.dataset
        lives = active_lives(s)
        stats = daily_stats(s)
        statuses = effective_order_statuses(ds, lives)
        visible = [
            lv
            for lv in lives.values()
            if lv.tour.status not in (TourStatus.DRAFT, TourStatus.CANCELLED)
        ]
        # Tageskennzahlen nach Einsatzdatum, Lagebild einschließlich Übernacht-Touren
        of_day = {lv.tour.id: lv for lv in visible if lv.tour.service_date == ds.day}
        tours = sorted(visible, key=lambda lv: (lv.tour.planned_start, lv.tour.id))
        alerts = detect(ds, {lv.tour.id: lv for lv in visible}, statuses, s.now, s.config)
        incidents = ops.merge_incidents(ds, alerts)
        prop.expire(s)
        return {
            "meta": _meta(s),
            "kpis": compute_kpis(s, of_day, stats),
            "tours": [tour_row(lv, ds) for lv in tours],
            "vehicles": vehicle_rows(ds, lives, s.now),
            "drivers": driver_rows(ds, lives, s.now, ctx.ws.devices),
            "notifications": [i for i in incidents if i["status"] != "resolved"],
            "depots": [
                {"id": d.id, "name": d.name, "lat": d.location.lat, "lng": d.location.lng}
                for d in ds.depots.values()
            ],
            "orders_summary": {
                status.value: sum(1 for v in statuses.values() if v == status)
                for status in set(statuses.values())
            },
            "pending_proposals": sum(1 for p in ds.proposals.values() if p.status == "pending"),
        }


PeriodParam = Literal["today", "yesterday", "week", "month", "custom"]


def _period(s: Snapshot, period: str, start: date | None, end: date | None) -> tuple[date, date]:
    try:
        return period_range(period, s.dataset.day, start, end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/finance")
def finance_view(
    ctx: Finance,
    period: PeriodParam = "today",
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        first, last = _period(s, period, start, end)
        return {"meta": _meta(s), "period": period, **finance(s, daily_stats(s), first, last)}


@router.get("/analytics")
def analytics_view(
    ctx: Finance,
    period: PeriodParam = "month",
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        first, last = _period(s, period, start, end)
        if (last - first).days > 120:
            raise HTTPException(status_code=422, detail="Zeitraum höchstens 120 Tage")
        return {"meta": _meta(s), "period": period, **period_analytics(s, first, last)}


def _tour_view(s: Snapshot, tour_id: str) -> dict[str, object]:
    tour = s.dataset.tours.get(tour_id)
    if tour is None:
        hist = next((t for t in s.dataset.history_tours if t.id == tour_id), None)
        if hist is None:
            raise HTTPException(status_code=404, detail="Tour nicht gefunden")
        tour = hist
    live = evaluate_tour(tour, s.now, s.config)
    return tour_detail(live, s.dataset)


@router.get("/tours")
def tours(ctx: Read, day: Annotated[date | None, Query(alias="date")] = None) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        target = day or s.dataset.day
        rows = [
            tour_row(evaluate_tour(t, s.now, s.config), s.dataset)
            for t in sorted(s.dataset.tours_on(target), key=lambda t: (t.planned_start, t.id))
        ]
        return {"meta": _meta(s), "date": target.isoformat(), "tours": rows}


@router.get("/tours/{tour_id}")
def tour(tour_id: str, ctx: Read) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        return {"meta": _meta(s), "tour": _tour_view(s, tour_id)}


@router.get("/dispatch")
def dispatch(
    ctx: Read, day: Annotated[date | None, Query(alias="date")] = None
) -> dict[str, object]:
    """Disposition eines Tages: Touren (Gantt), Ressourcen und offene Aufträge."""
    with _lock(ctx):
        s = ctx.read()
        ds = s.dataset
        target = day or ds.day
        lives = {t.id: evaluate_tour(t, s.now, s.config) for t in ds.tours_active_on(target)}
        statuses = effective_order_statuses(ds, lives)
        orders = [
            r
            for r in order_rows(ds, statuses)
            if str(r["delivery_window_start"])[:10] == target.isoformat()
            or (
                r["planning_status"] in ("new", "open")
                and str(r["delivery_window_start"])[:10] > target.isoformat()
            )
        ]
        return {
            "meta": _meta(s),
            "date": target.isoformat(),
            "tours": [
                tour_row(lv, ds)
                for lv in sorted(lives.values(), key=lambda lv: (lv.tour.planned_start, lv.tour.id))
            ],
            "vehicles": [
                {
                    "id": v.id,
                    "plate": v.plate,
                    "type": v.type.label,
                    "type_code": v.type.code,
                    "depot_id": v.depot_id,
                    "availability": v.availability.value,
                    "pallets": v.type.pallets,
                    "payload_kg": v.type.payload_kg,
                    "license_class": v.type.license_class,
                    "driver_id": v.driver_id,
                    "active": v.active,
                }
                for v in sorted(ds.vehicles.values(), key=lambda v: (v.depot_id, v.id))
            ],
            "drivers": [
                {
                    "id": d.id,
                    "name": d.name,
                    "depot_id": d.depot_id,
                    "license_classes": d.license_classes,
                    "shift_start": d.shift_start,
                    "shift_end": d.shift_end,
                    "vehicle_id": d.vehicle_id,
                    "absence": (a.reason if (a := d.absence_on(target)) else None),
                    "status": d.status.value,
                    "active": d.active,
                }
                for d in sorted(ds.drivers.values(), key=lambda d: (d.depot_id, d.id))
            ],
            "depots": [
                {
                    "id": d.id,
                    "name": d.name,
                    "opening_from": d.opening_from,
                    "opening_to": d.opening_to,
                    "active": d.active,
                }
                for d in ds.depots.values()
            ],
            "orders": orders,
        }


@router.get("/orders")
def orders(ctx: Read) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        lives = {
            t.id: evaluate_tour(t, s.now, s.config)
            for t in s.dataset.tours.values()
            if t.service_date >= s.dataset.day
        }
        statuses = effective_order_statuses(s.dataset, lives)
        return {"meta": _meta(s), "orders": order_rows(s.dataset, statuses)}


@router.get("/drivers")
def drivers(ctx: Read) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        return {
            "meta": _meta(s),
            "drivers": driver_rows(s.dataset, active_lives(s), s.now, ctx.ws.devices),
        }


@router.get("/vehicles")
def vehicles(ctx: Read) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        return {
            "meta": _meta(s),
            "vehicles": vehicle_rows(s.dataset, active_lives(s), s.now),
            "vehicle_types": [vt.model_dump() for vt in s.config.vehicle_types],
        }


@router.get("/customers")
def customers(ctx: Read) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        return {"meta": _meta(s), "customers": customer_rows(s.dataset)}


@router.get("/depots")
def depots(ctx: Read) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        return {
            "meta": _meta(s),
            "depots": [d.model_dump(mode="json") for d in s.dataset.depots.values()],
        }


@router.get("/incidents")
def incidents(ctx: Read) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        ds = s.dataset
        lives = active_lives(s)
        statuses = effective_order_statuses(ds, lives)
        visible = {
            k: v
            for k, v in lives.items()
            if v.tour.status not in (TourStatus.DRAFT, TourStatus.CANCELLED)
        }
        alerts = detect(ds, visible, statuses, s.now, s.config)
        return {"meta": _meta(s), "incidents": ops.merge_incidents(ds, alerts)}


def _proposal_view(p) -> dict[str, object]:  # noqa: ANN001
    return {
        "id": p.id,
        "kind": p.kind,
        "title": p.title,
        "status": p.status,
        "created_at": p.created_at.isoformat(),
        "created_by": p.created_by,
        "tour_id": p.tour_id,
        "summary": p.summary,
        "unassigned": p.unassigned,
        "decided_at": p.decided_at.isoformat() if p.decided_at else None,
        "decided_by": p.decided_by,
        "tours": [
            {
                "id": t.id,
                "number": t.number,
                "driver_id": t.driver_id,
                "vehicle_id": t.vehicle_id,
                "planned_start": t.planned_start.isoformat(),
                "planned_end": t.planned_end.isoformat(),
                "distance_km": t.distance_km,
                "cost": t.planned_cost.total_eur,
                "revenue": t.revenue_eur,
                "pallets": t.load_pallets,
                "window_violations": t.window_violations_planned,
                "stops": [
                    {
                        "kind": x.kind,
                        "order_id": x.order_id,
                        "name": x.location.name,
                        "city": x.location.city,
                        "arrival": x.planned_arrival.isoformat(),
                        "exec_status": x.exec_status,
                        "window_end": x.window.end.isoformat() if x.window else None,
                        "lat": x.location.lat,
                        "lng": x.location.lng,
                    }
                    for x in t.stops
                ],
            }
            for t in p.tours
        ],
    }


@router.get("/proposals")
def proposals(ctx: Read, status: str | None = None) -> dict[str, object]:
    with ctx.ws.lock:
        s = ctx.read()
        prop.expire(s)
        ctx.ws.flush()
        items = sorted(s.dataset.proposals.values(), key=lambda p: p.created_at, reverse=True)
        if status:
            items = [p for p in items if p.status == status]
        return {"meta": _meta(s), "proposals": [_proposal_view(p) for p in items[:100]]}


@router.get("/audit")
def audit(ctx: Audit, limit: Annotated[int, Query(ge=1, le=2000)] = 300) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        entries = list(reversed(s.dataset.audit[-limit:]))
        return {"meta": _meta(s), "entries": [e.model_dump(mode="json") for e in entries]}


@router.get("/settings")
def settings(ctx: Read) -> dict[str, object]:
    s = ctx.read()
    return {
        "meta": _meta(s),
        "settings": config_to_dict(s.config),
        "limits": {k: {"min": lo, "max": hi} for k, (lo, hi) in EDITABLE_SETTINGS.items()},
        "storage": ctx.ws.persistence.name if ctx.ws.persistence else "sandbox (flüchtig)",
        "geocoder": "nominatim" if nominatim_enabled() else "gazetteer",
    }


@router.get("/users")
def users(ctx: Users) -> dict[str, object]:
    s = ctx.read()
    return {"meta": _meta(s), "users": [ops.user_view(u) for u in s.dataset.users.values()]}


@router.get("/geocode")
def geocode(
    request: Request,
    ctx: Read,
    q: Annotated[str, Query(min_length=2, max_length=160)],
) -> dict[str, object]:
    geocode_limiter.check(client_ip(request), per_minute=30, per_day=0)
    return search(q)


@router.get("/orders/{order_id}/notification")
def notification(order_id: str, ctx: Orders) -> dict[str, object]:
    with _lock(ctx):
        return ops.notification_draft(ctx.read(), order_id)


class NotifiedIn(BaseModel):
    subject: str | None = Field(None, max_length=200)


@router.post("/orders/{order_id}/notification")
def notification_sent(order_id: str, body: NotifiedIn, ctx: Orders) -> dict[str, bool]:
    with ctx.ws.change(ctx.actor, "notify_customer", "order", order_id) as s:
        ops.mark_notified(s, order_id, body.subject)
    return {"ok": True}


# =========================================================================== Stammdaten


def _ok(s: Snapshot, **payload: object) -> dict[str, object]:
    return {"meta": _meta(s), **payload}


@router.post("/customers", status_code=201)
def customer_create(body: CustomerIn, ctx: Customers) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "create", "customer") as s:
        c = cmd.save_customer(s, body)
    return _ok(s, customer=c.model_dump(mode="json"))


@router.put("/customers/{customer_id}")
def customer_update(customer_id: str, body: CustomerIn, ctx: Customers) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "update", "customer", customer_id) as s:
        c = cmd.save_customer(s, body, customer_id)
    return _ok(s, customer=c.model_dump(mode="json"))


@router.delete("/customers/{customer_id}")
def customer_delete(customer_id: str, ctx: Customers) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "delete", "customer", customer_id) as s:
        cmd.delete_customer(s, customer_id)
    return _ok(s, deleted=customer_id)


@router.post("/depots", status_code=201)
def depot_create(body: DepotIn, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "create", "depot") as s:
        d = cmd.save_depot(s, body)
    return _ok(s, depot=d.model_dump(mode="json"))


@router.put("/depots/{depot_id}")
def depot_update(depot_id: str, body: DepotIn, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "update", "depot", depot_id) as s:
        d = cmd.save_depot(s, body, depot_id)
    return _ok(s, depot=d.model_dump(mode="json"))


@router.delete("/depots/{depot_id}")
def depot_delete(depot_id: str, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "delete", "depot", depot_id) as s:
        cmd.delete_depot(s, depot_id)
    return _ok(s, deleted=depot_id)


@router.post("/vehicles", status_code=201)
def vehicle_create(body: VehicleIn, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "create", "vehicle") as s:
        v = cmd.save_vehicle(s, body)
    return _ok(s, vehicle=v.model_dump(mode="json"))


@router.put("/vehicles/{vehicle_id}")
def vehicle_update(vehicle_id: str, body: VehicleIn, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "update", "vehicle", vehicle_id) as s:
        v = cmd.save_vehicle(s, body, vehicle_id)
    return _ok(s, vehicle=v.model_dump(mode="json"))


@router.delete("/vehicles/{vehicle_id}")
def vehicle_delete(vehicle_id: str, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "delete", "vehicle", vehicle_id) as s:
        cmd.delete_vehicle(s, vehicle_id)
    return _ok(s, deleted=vehicle_id)


@router.post("/vehicles/{vehicle_id}/maintenance")
def vehicle_maintenance(vehicle_id: str, body: MaintenanceIn, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "maintenance", "vehicle", vehicle_id, body.kind) as s:
        v = cmd.add_maintenance(s, vehicle_id, body)
    return _ok(s, vehicle=v.model_dump(mode="json"))


@router.post("/drivers", status_code=201)
def driver_create(body: DriverIn, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "create", "driver") as s:
        d = cmd.save_driver(s, body)
    return _ok(s, driver=d.model_dump(mode="json", exclude={"duty_log"}))


@router.put("/drivers/{driver_id}")
def driver_update(driver_id: str, body: DriverIn, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "update", "driver", driver_id) as s:
        d = cmd.save_driver(s, body, driver_id)
    return _ok(s, driver=d.model_dump(mode="json", exclude={"duty_log"}))


@router.delete("/drivers/{driver_id}")
def driver_delete(driver_id: str, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "delete", "driver", driver_id) as s:
        cmd.delete_driver(s, driver_id)
    return _ok(s, deleted=driver_id)


@router.post("/drivers/{driver_id}/absences")
def absence_add(driver_id: str, body: AbsenceIn, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "absence_add", "driver", driver_id, body.reason) as s:
        d = cmd.add_absence(s, driver_id, body)
    return _ok(s, driver=d.model_dump(mode="json", exclude={"duty_log"}))


@router.delete("/drivers/{driver_id}/absences/{index}")
def absence_remove(driver_id: str, index: int, ctx: MasterData) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "absence_remove", "driver", driver_id) as s:
        d = cmd.remove_absence(s, driver_id, index)
    return _ok(s, driver=d.model_dump(mode="json", exclude={"duty_log"}))


# =========================================================================== Aufträge


@router.post("/orders", status_code=201)
def order_create(body: OrderIn, ctx: Orders) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "create", "order") as s:
        o = cmd.create_order(s, body)
    return _ok(s, order=o.model_dump(mode="json"))


@router.put("/orders/{order_id}")
def order_update(order_id: str, body: OrderIn, ctx: Orders) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "update", "order", order_id) as s:
        o = cmd.update_order(s, order_id, body)
    return _ok(s, order=o.model_dump(mode="json"))


@router.post("/orders/{order_id}/status")
def order_status(order_id: str, body: OrderStatusIn, ctx: Orders) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, f"status_{body.status}", "order", order_id, body.note) as s:
        o = cmd.set_order_status(s, order_id, body.status, body.note)
    return _ok(s, order=o.model_dump(mode="json"))


class ImportIn(BaseModel):
    content: str = Field(min_length=1, max_length=500_000)
    dry_run: bool = True


@router.post("/orders/import")
def order_import(body: ImportIn, ctx: Orders) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "import", "order", audit=not body.dry_run) as s:
        result = cmd.import_orders_csv(s, body.content, body.dry_run)
    return _ok(s, **result)


# =========================================================================== Touren


def _tour_response(
    s: Snapshot, tour_id: str, warnings: list[str] | None = None
) -> dict[str, object]:
    return _ok(s, tour=_tour_view(s, tour_id), warnings=warnings or [])


@router.post("/tours/preview")
def tour_preview(body: TourIn, ctx: Dispatch, tour_id: str | None = None) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        return _ok(s, **cmd.preview_tour(s, body, tour_id))


@router.post("/tours", status_code=201)
def tour_create(body: TourIn, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "create", "tour") as s:
        t, warnings = cmd.create_tour(s, body)
    return _tour_response(s, t.id, warnings)


@router.patch("/tours/{tour_id}")
def tour_update(tour_id: str, body: TourPatch, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "update", "tour", tour_id) as s:
        t, warnings = cmd.update_tour(s, tour_id, body)
    return _tour_response(s, t.id, warnings)


@router.post("/tours/{tour_id}/orders")
def tour_orders(tour_id: str, body: TourOrdersIn, ctx: Dispatch) -> dict[str, object]:
    detail = f"+{len(body.add)} / -{len(body.remove)} Aufträge"
    with ctx.ws.change(ctx.actor, "change_orders", "tour", tour_id, detail) as s:
        t, warnings = cmd.change_tour_orders(s, tour_id, body.add, body.remove, body.optimize)
    return _tour_response(s, t.id, warnings)


@router.post("/tours/{tour_id}/release")
def tour_release(tour_id: str, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "release", "tour", tour_id) as s:
        cmd.release_tour(s, tour_id)
    return _tour_response(s, tour_id)


@router.post("/tours/{tour_id}/unrelease")
def tour_unrelease(tour_id: str, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "unrelease", "tour", tour_id) as s:
        cmd.unrelease_tour(s, tour_id)
    return _tour_response(s, tour_id)


@router.post("/tours/{tour_id}/cancel")
def tour_cancel(tour_id: str, body: ReasonIn, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "cancel", "tour", tour_id, body.reason) as s:
        cmd.cancel_tour(s, tour_id, body.reason)
    return _tour_response(s, tour_id)


@router.post("/tours/{tour_id}/resume")
def tour_resume(tour_id: str, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "resume", "tour", tour_id) as s:
        cmd.resume_aborted(s, tour_id)
    return _tour_response(s, tour_id)


@router.post("/tours/{tour_id}/reoptimize")
def tour_reoptimize(tour_id: str, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "propose_reoptimize", "tour", tour_id) as s:
        p = prop.propose_reoptimize(s, tour_id, ctx.actor)
    return _ok(s, proposal=_proposal_view(p))


@router.post("/tours/{tour_id}/replacement")
def tour_replacement(tour_id: str, body: ReplacementIn, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "propose_replacement", "tour", tour_id) as s:
        p = prop.propose_replacement(s, tour_id, ctx.actor, body.vehicle_id, body.driver_id)
    return _ok(s, proposal=_proposal_view(p))


@router.post("/dispatch/auto-plan")
def auto_plan(body: AutoPlanIn, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "propose_auto_plan", "dispatch", body.depot_id) as s:
        p = prop.propose_auto_plan(s, body.day, body.depot_id, body.order_ids, ctx.actor)
    return _ok(s, proposal=_proposal_view(p))


@router.post("/proposals/{proposal_id}/accept")
def proposal_accept(proposal_id: str, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "accept", "proposal", proposal_id) as s:
        p = prop.accept(s, proposal_id, ctx.actor)
    return _ok(s, proposal=_proposal_view(p))


@router.post("/proposals/{proposal_id}/reject")
def proposal_reject(proposal_id: str, ctx: Dispatch) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "reject", "proposal", proposal_id) as s:
        p = prop.reject(s, proposal_id, ctx.actor)
    return _ok(s, proposal=_proposal_view(p))


# =========================================================================== Ereignisse


@router.post("/incidents/{incident_id}")
def incident_update(incident_id: str, body: IncidentActionIn, ctx: Incidents) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, f"incident_{body.action}", "incident", incident_id) as s:
        ds = s.dataset
        lives = active_lives(s)
        statuses = effective_order_statuses(ds, lives)
        alerts = detect(ds, lives, statuses, s.now, s.config)
        inc = ops.incident_action(s, incident_id, body, alerts, ctx.actor)
    return _ok(s, incident=inc.model_dump(mode="json"))


# =========================================================================== Simulation


def _sim_clock(ctx: Ctx) -> SimClock:
    if not isinstance(ctx.ws.clock, SimClock):
        raise HTTPException(
            status_code=409, detail="Die Simulationssteuerung gibt es nur in der Demo"
        )
    return ctx.ws.clock


@router.post("/sim")
def sim(body: SimControlIn, ctx: Simulation) -> dict[str, object]:
    clock = _sim_clock(ctx)
    if body.action == "reset":
        sid = ctx.principal.sid or ""
        ws = ctx.runtime.demo.reset(sid)
        return {"meta": _meta(ws.snapshot()), "reset": True}
    with ctx.ws.lock:
        ops.sim_control(clock, body.action, body.speed, body.time)
    return {"meta": _meta(ctx.read())}


@router.post("/demo/reset")
def demo_reset(ctx: AnyUser) -> dict[str, object]:
    if ctx.principal.workspace != "demo":
        raise HTTPException(status_code=409, detail="Nur in der Demo verfügbar")
    ws = ctx.runtime.demo.reset(ctx.principal.sid or "")
    return {"meta": _meta(ws.snapshot()), "reset": True}


@router.post("/sim/tours/{tour_id}/scenario")
def sim_scenario(tour_id: str, body: ScenarioIn, ctx: Simulation) -> dict[str, object]:
    _sim_clock(ctx)
    with ctx.ws.change(ctx.actor, "scenario", "tour", tour_id) as s:
        ops.inject_scenario(s, tour_id, body)
    return _tour_response(s, tour_id)


# =========================================================================== Fahrer-App


def _driver_id(ctx: Ctx, requested: str | None) -> str | None:
    if ctx.principal.role == Role.DRIVER:
        if not ctx.principal.driver_id:
            raise HTTPException(status_code=403, detail="Kein Fahrer zugeordnet")
        return ctx.principal.driver_id
    return requested


@router.get("/driver/tours")
def driver_tours(ctx: DriverApp, driver_id: str | None = None) -> dict[str, object]:
    with _lock(ctx):
        s = ctx.read()
        did = _driver_id(ctx, driver_id)
        if did is None:
            raise HTTPException(status_code=422, detail="Fahrer auswählen")
        driver = s.dataset.drivers.get(did)
        if driver is None:
            raise HTTPException(status_code=404, detail="Fahrer nicht gefunden")
        items = [
            ops.driver_view(s, t, evaluate_tour(t, s.now, s.config))
            for t in ops.driver_tours(s, did)
        ]
        return {
            "meta": _meta(s),
            "driver": {"id": driver.id, "name": driver.name, "depot_id": driver.depot_id},
            "tours": items,
        }


def _driver_response(s: Snapshot, tour_id: str) -> dict[str, object]:
    tour = s.dataset.tours[tour_id]
    return _ok(s, tour=ops.driver_view(s, tour, evaluate_tour(tour, s.now, s.config)))


@router.post("/driver/tours/{tour_id}/start")
def driver_start(
    tour_id: str, ctx: DriverApp, body: DriverEventIn | None = None, driver_id: str | None = None
) -> dict[str, object]:
    did = _driver_id(ctx, driver_id)
    at = body.at if body else None
    with ctx.ws.change(ctx.actor, "driver_start", "tour", tour_id) as s:
        ops.driver_start(s, tour_id, did, at)
    return _driver_response(s, tour_id)


@router.post("/driver/tours/{tour_id}/stops/{stop_id}/arrive")
def driver_arrive(
    tour_id: str,
    stop_id: str,
    ctx: DriverApp,
    body: DriverEventIn | None = None,
    driver_id: str | None = None,
) -> dict[str, object]:
    did = _driver_id(ctx, driver_id)
    at = body.at if body else None
    with ctx.ws.change(ctx.actor, "driver_arrive", "tour", tour_id, stop_id) as s:
        ops.driver_arrive(s, tour_id, stop_id, did, at)
    return _driver_response(s, tour_id)


@router.post("/driver/tours/{tour_id}/stops/{stop_id}/complete")
def driver_complete(
    tour_id: str, stop_id: str, body: StopCompleteIn, ctx: DriverApp, driver_id: str | None = None
) -> dict[str, object]:
    did = _driver_id(ctx, driver_id)
    with ctx.ws.change(ctx.actor, "driver_complete", "tour", tour_id, stop_id) as s:
        ops.driver_complete(s, tour_id, stop_id, did, body.pod_name, body.note, body.at)
    return _driver_response(s, tour_id)


@router.post("/driver/tours/{tour_id}/stops/{stop_id}/fail")
def driver_fail(
    tour_id: str, stop_id: str, body: StopFailIn, ctx: DriverApp, driver_id: str | None = None
) -> dict[str, object]:
    did = _driver_id(ctx, driver_id)
    with ctx.ws.change(ctx.actor, "driver_fail", "tour", tour_id, f"{stop_id}: {body.reason}") as s:
        ops.driver_fail(s, tour_id, stop_id, did, body.reason, body.at)
    return _driver_response(s, tour_id)


def _position_seen(
    ctx: Ctx, source: str, point: tuple[float, float, float | None] | None = None
) -> None:
    if ctx.principal.role == Role.DRIVER and ctx.principal.driver_id:
        ctx.ws.devices.seen(
            ctx.principal.driver_id,
            "unknown",
            position_source=source,
            position=point if source == "driver_app" else None,
        )


@router.post("/driver/tours/{tour_id}/position")
def driver_position(
    tour_id: str, body: PositionIn, ctx: DriverApp, driver_id: str | None = None
) -> dict[str, object]:
    did = _driver_id(ctx, driver_id)
    with ctx.ws.change(ctx.actor, "position", "tour", tour_id, audit=False) as s:
        stored = ops.driver_position(s, tour_id, did, body.lat, body.lng, body.source, body.at)
    _position_seen(ctx, body.source, (body.lat, body.lng, body.accuracy_m))
    return {"ok": True, "stored": stored, "at": s.now.isoformat()}


@router.post("/driver/tours/{tour_id}/positions")
def driver_positions(
    tour_id: str, body: PositionBatchIn, ctx: DriverApp, driver_id: str | None = None
) -> dict[str, object]:
    """Mehrere Positionen auf einmal (Nachsenden aus dem Offline-Puffer)."""
    did = _driver_id(ctx, driver_id)
    points = [(p.lat, p.lng, p.at) for p in body.points]
    with ctx.ws.change(ctx.actor, "position", "tour", tour_id, audit=False) as s:
        stored = ops.driver_positions(s, tour_id, did, points, body.source)
    last = body.points[-1] if body.points else None
    _position_seen(ctx, body.source, (last.lat, last.lng, last.accuracy_m) if last else None)
    return {"ok": True, "stored": stored, "count": len(points), "at": s.now.isoformat()}


@router.post("/driver/tours/{tour_id}/activity")
def driver_activity(
    tour_id: str, body: ActivityIn, ctx: DriverApp, driver_id: str | None = None
) -> dict[str, object]:
    did = _driver_id(ctx, driver_id)
    with ctx.ws.change(ctx.actor, "driver_activity", "tour", tour_id, body.activity) as s:
        ops.driver_activity(s, tour_id, did, body.activity, body.at)
    return _driver_response(s, tour_id)


def _duty_driver(ctx: Ctx, driver_id: str | None) -> str:
    did = _driver_id(ctx, driver_id)
    if did is None:
        raise HTTPException(status_code=422, detail="Fahrer auswählen")
    return did


@router.get("/driver/duty")
def driver_duty(ctx: DriverApp, driver_id: str | None = None) -> dict[str, object]:
    """Lenk-, Ruhe- und Arbeitszeiten aus dem Tätigkeitsprotokoll (keine Tachographendaten)."""
    did = _duty_driver(ctx, driver_id)
    with _lock(ctx):
        s = ctx.read()
        return {"meta": _meta(s), "duty": ops.duty_view(s, did)}


@router.post("/driver/duty")
def driver_duty_set(
    body: DutyIn, ctx: DriverApp, driver_id: str | None = None
) -> dict[str, object]:
    did = _duty_driver(ctx, driver_id)
    source = "driver_app" if ctx.principal.role == Role.DRIVER else "dispatch"
    with ctx.ws.change(ctx.actor, "driver_duty", "driver", did, body.activity) as s:
        ops.duty_set(s, did, body.activity, body.at, source)
    return {"meta": _meta(s), "duty": ops.duty_view(s, did)}


@router.post("/driver/tours/{tour_id}/incident", status_code=201)
def driver_incident(
    tour_id: str, body: DriverIncidentIn, ctx: DriverApp, driver_id: str | None = None
) -> dict[str, object]:
    did = _driver_id(ctx, driver_id)
    with ctx.ws.change(ctx.actor, "driver_report", "tour", tour_id, body.kind) as s:
        inc = ops.driver_incident(s, tour_id, did, body, ctx.actor)
    return _ok(s, incident=inc.model_dump(mode="json"))


# =========================================================================== Verwaltung


@router.put("/settings")
def settings_update(body: SettingsIn, ctx: Settings) -> dict[str, object]:
    detail = ", ".join(sorted(body.values))
    with ctx.ws.change(ctx.actor, "update", "settings", None, detail):
        try:
            ctx.ws.update_config(body.values)
        except (ValueError, TypeError) as exc:
            raise TmsError(str(exc), 422) from exc
    return {"meta": _meta(ctx.read()), "settings": config_to_dict(ctx.ws.config)}


@router.post("/users", status_code=201)
def user_create(body: UserIn, ctx: Users) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "create", "user") as s:
        u = ops.create_user(s, body)
    return _ok(s, user=ops.user_view(u))


@router.patch("/users/{user_id}")
def user_update(user_id: str, body: UserPatch, ctx: Users) -> dict[str, object]:
    with ctx.ws.change(ctx.actor, "update", "user", user_id) as s:
        u = ops.update_user(s, user_id, body, ctx.principal.user_id)
    return _ok(s, user=ops.user_view(u))
