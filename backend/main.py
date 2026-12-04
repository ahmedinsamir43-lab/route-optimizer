"""FastAPI-Einstiegspunkt der Routenoptimierung.

Start (aus dem Ordner ``backend``):  uvicorn main:app --reload --port 8000
Container/Cloud Run: Port aus der Umgebungsvariablen PORT (siehe Dockerfile).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.config import Settings, load_settings
from app.google_routes import GoogleApiError, RoutesClient
from app.models import OptimizeRequest, OptimizeResponse
from app.security import guard, guard_auth_check, guard_autocomplete, password_required
from app.service import OptimizationError, optimize
from app.tms.api import install as install_tms
from app.tms.runtime import get_runtime
from app.usage import AUTOCOMPLETE, UsageGuard, get_store

# Gemeinsame .env im Projektordner (route-optimizer/.env), optional überschrieben durch
# backend/.env. Bereits gesetzte Umgebungsvariablen haben Vorrang.
_HERE = Path(__file__).resolve().parent
load_dotenv(_HERE / ".env")
load_dotenv(_HERE.parent / ".env")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.http = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
    if os.getenv("TMS_PREWARM", "1") == "1":
        get_runtime().prewarm()  # Demodatensatz im Hintergrund erzeugen (ca. 3–4 s)
    try:
        yield
    finally:
        await app.state.http.aclose()


app = FastAPI(title="Routenoptimierung und Transportmanagement", version="2.0.0", lifespan=lifespan)
install_tms(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-App-Password", "Authorization"],
)


def get_routes_client() -> RoutesClient:
    key = os.getenv("GOOGLE_MAPS_API_KEY", "")
    try:
        return RoutesClient(key, http=app.state.http)
    except GoogleApiError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def get_settings() -> Settings:
    return load_settings()


def get_usage(settings: Annotated[Settings, Depends(get_settings)]) -> UsageGuard:
    return UsageGuard(settings, get_store(settings))


@app.get("/api/health")
def health(
    settings: Annotated[Settings, Depends(get_settings)],
    usage: Annotated[UsageGuard, Depends(get_usage)],
) -> dict[str, object]:
    try:
        overview: dict[str, dict[str, int]] | None = usage.overview()
    except Exception:  # Zählerspeicher nicht erreichbar: Status trotzdem melden
        overview = None
    return {
        "status": "ok",
        "api_key_configured": bool(os.getenv("GOOGLE_MAPS_API_KEY")),
        "password_required": password_required(),
        "cost_mode": settings.cost_mode,
        "live_traffic": settings.live_traffic,
        "daily_fraction": settings.daily_fraction,
        "max_stops": settings.max_stops,
        "usage": overview,
    }


class AutocompleteRequest(BaseModel):
    input: str = Field(..., min_length=3, max_length=200)
    session_token: str | None = Field(None, max_length=100)


@app.post("/api/places/autocomplete", dependencies=[Depends(guard_autocomplete)])
async def places_autocomplete(
    body: AutocompleteRequest,
    client: Annotated[RoutesClient, Depends(get_routes_client)],
    usage: Annotated[UsageGuard, Depends(get_usage)],
) -> dict[str, list[dict[str, str]]]:
    usage.reserve(AUTOCOMPLETE, 1)
    try:
        return {"suggestions": await client.autocomplete(body.input.strip(), body.session_token)}
    except GoogleApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=504, detail=f"Places API nicht erreichbar: {exc}") from exc


@app.post("/api/auth/check", dependencies=[Depends(guard_auth_check)])
def auth_check() -> dict[str, bool]:
    return {"ok": True}


@app.post("/api/optimize", response_model=OptimizeResponse, dependencies=[Depends(guard)])
async def optimize_route(
    request: OptimizeRequest,
    client: Annotated[RoutesClient, Depends(get_routes_client)],
    settings: Annotated[Settings, Depends(get_settings)],
    usage: Annotated[UsageGuard, Depends(get_usage)],
) -> OptimizeResponse:
    try:
        return await optimize(request, client, settings, usage)
    except OptimizationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GoogleApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=504, detail=f"Google Routes API nicht erreichbar: {exc}"
        ) from exc
