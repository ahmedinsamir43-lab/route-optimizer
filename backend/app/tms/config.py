"""Zentrale TMS-Konfiguration: Kostensätze, Fahrzeugtypen, Zielwerte, Schwellen.

Alle Werte sind Standardannahmen für den Demobetrieb (siehe docs/ARCHITECTURE.md,
Abschnitt „Annahmen“) und lassen sich ohne Codeänderung über eine JSON-Datei
überschreiben: Umgebungsvariable ``TMS_CONFIG_FILE`` (flache Schlüssel wie unten).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields, replace
from functools import lru_cache

from .domain import VehicleType

# Fahrzeugtypen mit typischen Kenndaten. Kapazitäten und Verbräuche sind Richtwerte
# [Quelle erforderlich: Herstellerangaben bzw. BGL-Kostenrechnung]; Mautsätze vereinfacht
# als Durchschnitt je km Gesamtstrecke (Mautpflicht > 3,5 t zGG seit 01.07.2024,
# [Quelle erforderlich: BFStrMG, Anlage 1]).
DEFAULT_VEHICLE_TYPES: tuple[VehicleType, ...] = (
    VehicleType(
        code="VAN35",
        label="Transporter 3,5 t",
        payload_kg=1_200,
        volume_m3=14.0,
        pallets=4,
        length_m=6.0,
        width_m=2.0,
        height_m=2.6,
        fuel_type="Diesel",
        consumption_l_per_100km=10.5,
        cost_per_km_eur=0.12,
        fixed_cost_per_day_eur=45.0,
        toll_eur_per_km=0.0,
        avg_speed_kmh=72.0,
        license_class="B",
    ),
    VehicleType(
        code="LKW75",
        label="Lkw 7,5 t",
        payload_kg=2_800,
        volume_m3=36.0,
        pallets=15,
        length_m=8.5,
        width_m=2.5,
        height_m=3.4,
        fuel_type="Diesel",
        consumption_l_per_100km=18.0,
        cost_per_km_eur=0.18,
        fixed_cost_per_day_eur=85.0,
        toll_eur_per_km=0.10,
        avg_speed_kmh=66.0,
        license_class="C1",
    ),
    VehicleType(
        code="LKW12",
        label="Lkw 12 t",
        payload_kg=5_000,
        volume_m3=45.0,
        pallets=18,
        length_m=10.0,
        width_m=2.55,
        height_m=3.6,
        fuel_type="Diesel",
        consumption_l_per_100km=22.0,
        cost_per_km_eur=0.22,
        fixed_cost_per_day_eur=110.0,
        toll_eur_per_km=0.15,
        avg_speed_kmh=64.0,
        license_class="C",
    ),
    VehicleType(
        code="SZM40",
        label="Sattelzug 40 t",
        payload_kg=24_000,
        volume_m3=90.0,
        pallets=33,
        length_m=16.5,
        width_m=2.55,
        height_m=4.0,
        fuel_type="Diesel",
        consumption_l_per_100km=29.0,
        cost_per_km_eur=0.30,
        fixed_cost_per_day_eur=190.0,
        toll_eur_per_km=0.24,
        avg_speed_kmh=62.0,
        license_class="CE",
    ),
)


@dataclass(frozen=True)
class TmsConfig:
    fuel_price_eur_per_l: float = 1.65
    hourly_wage_eur: float = 25.0
    detour_factor: float = 1.3  # Straßen- zu Luftlinienentfernung
    otd_target_percent: float = 95.0
    utilization_target_percent: float = 75.0
    risk_delay_minutes: float = 10.0
    critical_delay_minutes: float = 30.0
    drive_time_warning_minutes: float = 45.0
    gps_stale_minutes: float = 10.0
    # Abstand der GPS-Position von der (schematischen) Planstrecke; je Abschnitt gilt
    # mindestens der jeweilige Anteil der Abschnittslänge, weil Straßen von der Luftlinie
    # abweichen (Umwegfaktor ≈ 1,3) – Modellannahme, siehe ARCHITECTURE Abschnitt 7
    off_route_warning_km: float = 10.0
    off_route_critical_km: float = 25.0
    co2_kg_per_l_diesel: float = 2.65  # Tank-to-Wheel [Quelle erforderlich: DIN EN 16258]
    history_days: int = 35
    demo_seed: int = 20_260_101
    vehicle_types: tuple[VehicleType, ...] = field(default=DEFAULT_VEHICLE_TYPES)

    def vehicle_type(self, code: str) -> VehicleType:
        for vt in self.vehicle_types:
            if vt.code == code:
                return vt
        raise KeyError(code)


@lru_cache(maxsize=1)
def load_config() -> TmsConfig:
    config = TmsConfig()
    path = os.getenv("TMS_CONFIG_FILE")
    if not path:
        return config
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    scalar = {f.name for f in fields(TmsConfig) if f.name != "vehicle_types"}
    overrides = {k: v for k, v in raw.items() if k in scalar}
    if "vehicle_types" in raw:
        overrides["vehicle_types"] = tuple(VehicleType(**vt) for vt in raw["vehicle_types"])
    return replace(config, **overrides)


EDITABLE_SETTINGS: dict[str, tuple[float, float]] = {
    # Schlüssel: (Minimum, Maximum) für die Validierung in den Einstellungen
    "fuel_price_eur_per_l": (0.5, 5.0),
    "hourly_wage_eur": (5.0, 120.0),
    "detour_factor": (1.0, 2.0),
    "otd_target_percent": (50.0, 100.0),
    "utilization_target_percent": (10.0, 100.0),
    "risk_delay_minutes": (1.0, 240.0),
    "critical_delay_minutes": (2.0, 480.0),
    "drive_time_warning_minutes": (5.0, 120.0),
    "gps_stale_minutes": (1.0, 120.0),
    "off_route_warning_km": (1.0, 200.0),
    "off_route_critical_km": (2.0, 500.0),
    "co2_kg_per_l_diesel": (1.0, 4.0),
}


def config_to_dict(config: TmsConfig) -> dict[str, object]:
    out: dict[str, object] = {k: getattr(config, k) for k in EDITABLE_SETTINGS}
    out["vehicle_types"] = [vt.model_dump() for vt in config.vehicle_types]
    return out


def apply_settings(config: TmsConfig, values: dict[str, object]) -> TmsConfig:
    """Geprüfte Übernahme geänderter Einstellungen (unbekannte Schlüssel werden abgelehnt)."""
    overrides: dict[str, object] = {}
    for key, value in values.items():
        if key == "vehicle_types":
            types = tuple(VehicleType.model_validate(vt) for vt in value)  # type: ignore[union-attr]
            codes = [vt.code for vt in types]
            if len(set(codes)) != len(codes) or not types:
                raise ValueError("Fahrzeugtypen benötigen eindeutige Kürzel")
            overrides[key] = types
            continue
        if key not in EDITABLE_SETTINGS:
            raise ValueError(f"Unbekannte Einstellung: {key}")
        low, high = EDITABLE_SETTINGS[key]
        number = float(value)  # type: ignore[arg-type]
        if not low <= number <= high:
            raise ValueError(f"{key} muss zwischen {low} und {high} liegen")
        overrides[key] = number
    merged = replace(config, **overrides)
    if merged.risk_delay_minutes >= merged.critical_delay_minutes:
        raise ValueError("Die Risikoschwelle muss unter der kritischen Schwelle liegen")
    if merged.off_route_warning_km >= merged.off_route_critical_km:
        raise ValueError("Die Warnschwelle der Routenabweichung muss unter der kritischen liegen")
    return merged
