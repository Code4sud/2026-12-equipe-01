"""Backend configuration. Everything is set through environment variables (see .env.example)."""
from __future__ import annotations

import os

from .schemas.models import Role, User

RULES_VERSION = "1.0"
# Reference formulas from the brief, served by GET /config/rules.
SECURITY_COEFFICIENT = 1.5
# Keys mirror the fields of the contract model `PonderationsScoreFournisseur`.
SCORE_WEIGHTS = {"prix": 0.6, "delai": 0.3, "disponibilite": 0.1}
DORMANT_THRESHOLDS_MONTHS = [6, 12, 24]

TOKEN_SECRET = os.getenv("JWT_SECRET", "dev-secret-a-changer-en-production")
TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", "28800"))
DATA_DIR = os.getenv("DATA_DIR", "data")
DATABASE_URL = os.getenv("DATABASE_URL", "")

# Demo accounts (hackathon): one per profile.
# Passwords can be overridden through environment variables.
DEMO_USERS: dict[str, User] = {
    "demo_responsable": User(
        id="u_demo_resp",
        nom="Responsable MAG_01",
        role=Role.STORE_MANAGER,
        id_magasin="MAG_01",
    ),
    "demo_central": User(
        id="u_demo_central",
        nom="Gestionnaire central",
        role=Role.CENTRAL_MANAGER,
        id_magasin=None,
    ),
}
DEMO_PASSWORDS: dict[str, str] = {
    "demo_responsable": os.getenv("DEMO_PASSWORD_RESPONSABLE", "motdepasse_demo"),
    "demo_central": os.getenv("DEMO_PASSWORD_CENTRAL", "motdepasse_demo"),
}
