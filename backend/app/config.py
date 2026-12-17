"""Backend configuration. Everything is set through environment variables (see .env.example)."""
from __future__ import annotations

import os

from .schemas.models import Role, User

RULES_VERSION = "1.1"
# Reference formulas from the brief, served by GET /config/rules.
SECURITY_COEFFICIENT = 1.5
# Rolling window (days) used for avg_daily_consumption of the safety stock.
CONSUMPTION_WINDOW_DAYS = 180
# Value of one day of wait (EUR), used to break transfer vs purchase conflicts.
TIME_VALUE_PER_DAY_EUR = 5.0
# Keys mirror the fields of the contract model `SupplierScoreWeights`.
SCORE_WEIGHTS = {"price": 0.6, "lead_time": 0.3, "availability": 0.1}
DORMANT_THRESHOLDS_MONTHS = [6, 12, 24]

TOKEN_SECRET = os.getenv("JWT_SECRET", "dev-secret-a-changer-en-production")
TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", "28800"))
DATA_DIR = os.getenv("DATA_DIR", "data")
DATABASE_URL = os.getenv("DATABASE_URL", "")

# Demo accounts (hackathon): one per profile.
# Passwords can be overridden through environment variables.
DEMO_USERS: dict[str, User] = {
    "demo_manager": User(
        id="u_demo_resp",
        name="Responsable MAG_01",
        role=Role.STORE_MANAGER,
        store_id="MAG_01",
    ),
    "demo_central": User(
        id="u_demo_central",
        name="Gestionnaire central",
        role=Role.CENTRAL_MANAGER,
        store_id=None,
    ),
}
DEMO_PASSWORDS: dict[str, str] = {
    "demo_manager": os.getenv("DEMO_PASSWORD_MANAGER", "motdepasse_demo"),
    "demo_central": os.getenv("DEMO_PASSWORD_CENTRAL", "motdepasse_demo"),
}
