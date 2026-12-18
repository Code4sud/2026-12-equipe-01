"""Backend configuration. Everything is set through environment variables (see .env.example)."""
from __future__ import annotations

import os

from .schemas.models import Role, User

# 1.2: dormant stock validates its threshold against the enum and applies the
# hardened redistribution rule (donor cessibility + receiver tension). Two
# behaviours changed, so answers are no longer the ones rendered under 1.1.
# Spec: Jay/documents/stocks-dormants-spec/document.md (S 9).
RULES_VERSION = "1.2"
# Reference formulas from the brief, served by GET /config/rules.
SECURITY_COEFFICIENT = 1.5
# Rolling window (days) used for avg_daily_consumption of the safety stock.
CONSUMPTION_WINDOW_DAYS = 180
# Rolling window (days) under which a pair still counts as having activity.
# Shared by the MODERATE alert level and the dormant demand window (S 9).
ACTIVITY_WINDOW_DAYS = 365
# Value of one day of wait (EUR), used to break transfer vs purchase conflicts.
TIME_VALUE_PER_DAY_EUR = 5.0
# Keys mirror the fields of the contract model `SupplierScoreWeights`.
SCORE_WEIGHTS = {"price": 0.6, "lead_time": 0.3, "availability": 0.1}
# ---------- Dormant stock (P1) ----------
# Spec: Jay/documents/stocks-dormants-spec/document.md (S 9).
# Thresholds allowed by the contract, also used to validate the query param.
DORMANT_THRESHOLDS_MONTHS = [6, 12, 24]
# Default of the route AND of the dashboard KPI: a single source.
DORMANT_DEFAULT_THRESHOLD_MONTHS = 12
# Rolling window before data_date qualifying an active need elsewhere. Reuses
# the alerts constant: same definition of activity across the dashboard.
DORMANT_DEMAND_WINDOW_DAYS = ACTIVITY_WINDOW_DAYS

# ---------- Forecasts (P3) ----------
# Spec: Jay/documents/previsions-consommation-spec/document.md (§ 8).
# These constants are distinct from the brief's consumption window on purpose:
# a forecast never reuses avg_daily_consumption (see spec § 7), and a forecast
# never feeds an alert: /alerts keeps reading the brief's 180-day window.
FORECAST_HORIZONS_MONTHS = [1, 3, 6]
# Calendar months CLOSED before data_date; the current month is excluded.
FORECAST_WINDOW_MONTHS = 24
# Per-movement capping threshold, recomputed from the loaded dataset.
FORECAST_CAP_PERCENTILE = 0.95
# Spread floor, avoids a zero-width interval on flat series.
FORECAST_MAD_FLOOR_UNITS = 0.5
# Calibrated on the delivered dataset for ~80 % empirical coverage.
FORECAST_INTERVAL_Z = {1: 1.5, 3: 1.8, 6: 2.0}
FORECAST_RELIABILITY_RULES = {
    "HIGH": {"min_depth_months": 24, "min_active_months": 6, "min_events": 8},
    "MEDIUM": {"min_depth_months": 12, "min_active_months": 2, "min_events": 3},
}
# Floor on active months per horizon unit: LOW when active_months < h.
FORECAST_MIN_ACTIVE_MONTHS_PER_HORIZON = 1
# Historical months rendered before the projected points of `series`.
FORECAST_SERIES_HISTORY_MONTHS = 12
FORECAST_METHOD = "moyenne_mobile_24_mois_ecretee"

TOKEN_SECRET = os.getenv("JWT_SECRET", "dev-secret-a-changer-en-production")
TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", "28800"))
DATABASE_URL = os.getenv("DATABASE_URL", "")

# Demo accounts (hackathon): one store manager per store, plus the central manager.
# Login is `demo_mag01`, `demo_mag02`... Passwords can be overridden through
# environment variables: DEMO_PASSWORD_MAG_01 for one store, otherwise
# DEMO_PASSWORD_MANAGER for every store, and DEMO_PASSWORD_CENTRAL.
DEMO_STORE_IDS = ["MAG_01", "MAG_02", "MAG_03"]
_DEFAULT_DEMO_PASSWORD = "motdepasse_demo"
_STORE_PASSWORD = os.getenv("DEMO_PASSWORD_MANAGER", _DEFAULT_DEMO_PASSWORD)


def _store_login(store_id: str) -> str:
    return "demo_" + store_id.lower().replace("_", "")


DEMO_USERS: dict[str, User] = {
    **{
        _store_login(store_id): User(
            id=f"u_demo_resp_{store_id.lower()}",
            name=f"Responsable {store_id}",
            role=Role.STORE_MANAGER,
            store_id=store_id,
        )
        for store_id in DEMO_STORE_IDS
    },
    "demo_central": User(
        id="u_demo_central",
        name="Gestionnaire central",
        role=Role.CENTRAL_MANAGER,
        store_id=None,
    ),
}
DEMO_PASSWORDS: dict[str, str] = {
    **{
        _store_login(store_id): os.getenv(f"DEMO_PASSWORD_{store_id}", _STORE_PASSWORD)
        for store_id in DEMO_STORE_IDS
    },
    "demo_central": os.getenv("DEMO_PASSWORD_CENTRAL", _DEFAULT_DEMO_PASSWORD),
}
