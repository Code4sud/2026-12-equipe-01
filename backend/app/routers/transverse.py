"""Cross-cutting routes: login, profile, stores, freshness, rules, health."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from ..config import (
    CONSUMPTION_WINDOW_DAYS,
    DEMO_PASSWORDS,
    DEMO_USERS,
    DORMANT_DEFAULT_THRESHOLD_MONTHS,
    DORMANT_DEMAND_WINDOW_DAYS,
    DORMANT_THRESHOLDS_MONTHS,
    RULES_VERSION,
    SCORE_WEIGHTS,
    SECURITY_COEFFICIENT,
    TIME_VALUE_PER_DAY_EUR,
)
from ..deps import CurrentUser, ERR_401, ERR_403, ERR_404, error_responses, get_current_user
from ..errors import ApiError
from ..persistence import db_store as store
from ..persistence.health import check_database
from ..schemas.models import (
    ComponentState,
    Error,
    FileFreshness,
    FormulaRule,
    Freshness,
    Health,
    LoginRequest,
    LoginResponse,
    Meta,
    Role,
    Store,
    StoreList,
    SupplierScoreWeights,
    RulesConfig,
    HealthStatus,
    User,
)
from ..security import create_token

router = APIRouter(tags=["Cross-cutting"])

PUBLIC = {"security": []}


@router.post(
    "/auth/login",
    operation_id="login",
    summary="Se connecter",
    description=(
        "Échange un identifiant et un mot de passe contre un jeton `Bearer` à fournir sur toutes les autres\n"
        "routes. Route publique. Pour le hackathon, deux comptes de démonstration (un par profil) suffisent.\n"
    ),
    response_model=LoginResponse,
    responses=error_responses(
        {400: ERR_401[401], 401: {"model": Error, "description": "Identifiants incorrects."}}
    ),
    openapi_extra=PUBLIC,
)
def login(body: LoginRequest) -> LoginResponse:
    """Exchange demo credentials for a Bearer token, keeping the contract description below."""
    user = DEMO_USERS.get(body.username)
    if user is None or DEMO_PASSWORDS.get(body.username) != body.password:
        raise ApiError(401, "invalid_credentials", "Identifiant ou mot de passe incorrect.")
    token, expires_in = create_token(body.username)
    return LoginResponse(
        access_token=token,
        expires_in=expires_in,
        user=user.model_copy(update={"id": body.username}),
    )


@router.get(
    "/me",
    operation_id="getMe",
    summary="Profil de l'utilisateur connecté",
    response_model=User,
    responses=error_responses(ERR_401),
)
def get_me(user: Annotated[User, Depends(get_current_user)]) -> User:
    return user


@router.get(
    "/stores",
    operation_id="listMagasins",
    summary="Magasins et paramètres de transfert",
    response_model=StoreList,
    responses=error_responses(ERR_401),
)
def list_stores(user: CurrentUser) -> StoreList:
    """All stores for a central manager, own store only for a store manager."""
    rows = store.load_stores()
    if user.role is Role.STORE_MANAGER:
        rows = [row for row in rows if row.store_id == user.store_id]
    return StoreList(
        meta=Meta(
            data_date=store.data_date(),
            sources=store.sources(),
            rules_version=RULES_VERSION,
        ),
        items=[
            Store(
                store_id=row.store_id,
                internal_transfer_days=row.internal_transfer_days,
                estimated_shipping_cost=row.estimated_shipping_cost,
            )
            for row in rows
        ],
    )


@router.get(
    "/meta/freshness",
    operation_id="getFreshness",
    summary="Date des données de chaque fichier",
    response_model=Freshness,
    responses=error_responses(ERR_401),
)
def get_freshness(user: CurrentUser) -> Freshness:
    return Freshness(
        files=[
            FileFreshness(file=name, data_date=value)
            for name, value in store.freshness()
        ]
    )


@router.get(
    "/config/rules",
    operation_id="getRules",
    summary="Règles de calcul et pondérations (lecture seule)",
    response_model=RulesConfig,
    responses=error_responses(ERR_401),
)
def get_rules(user: CurrentUser) -> RulesConfig:
    return RulesConfig(
        version=RULES_VERSION,
        safety_coefficient=SECURITY_COEFFICIENT,
        supplier_score_weights=SupplierScoreWeights(**SCORE_WEIGHTS),
        dormant_thresholds_months=DORMANT_THRESHOLDS_MONTHS,
        formulas=[
            FormulaRule(name="available_stock", expression="physical_stock - reserved_stock"),
            FormulaRule(
                name="safety_stock",
                expression="avg_daily_consumption * delivery_days * 1.5",
            ),
            FormulaRule(
                name="transferable_quantity",
                expression="max(0, available_stock - max(safety_stock, min_threshold))",
            ),
            FormulaRule(
                name="coverage_days",
                expression="available_stock / max(0.01, avg_daily_consumption)",
            ),
            FormulaRule(
                name="consumption_window",
                expression=f"avg_daily_consumption over {CONSUMPTION_WINDOW_DAYS} rolling days before data_date",
            ),
            FormulaRule(
                name="full_cost_tiebreak",
                expression=(
                    "full_cost = option_cost + days * "
                    f"{TIME_VALUE_PER_DAY_EUR} EUR per day"
                ),
            ),
            FormulaRule(
                name="supplier_score",
                expression="60 % prix total HT + 30 % délai + 10 % disponibilité immédiate",
            ),
            FormulaRule(
                name="forecast_demand",
                expression="sum(SORTIE.quantite) par mois calendaire, movements only",
            ),
            FormulaRule(
                name="forecast_mu",
                expression=(
                    "mean(des 24 mois clos précédant data_date, "
                    "mouvements écrêtés au p95)"
                ),
            ),
            FormulaRule(
                name="forecast_value",
                expression="forecast_mu * horizon_months",
            ),
            FormulaRule(
                name="dormant_age",
                expression=(
                    "mois_revolus(derniere SORTIE du couple, data_date) ; si aucune sortie, "
                    "mois_revolus(premier mouvement du pipeline, data_date) : plancher ; "
                    "dormant si >= threshold_months "
                    f"(defaut {DORMANT_DEFAULT_THRESHOLD_MONTHS})"
                ),
            ),
            FormulaRule(
                name="dormant_tied_up_value",
                expression="physical_stock * weighted_avg_cost_eur",
            ),
            FormulaRule(
                name="dormant_redistribution",
                expression=(
                    "recepteur si sortie(groupe, "
                    f"{DORMANT_DEMAND_WINDOW_DAYS} j) et recepteur en tension "
                    "(available_stock < max(safety_stock, min_threshold)) "
                    "et max(0, available_stock - max(safety_stock, min_threshold)) > 0 ; "
                    "cession = min(cessible, besoin)"
                ),
            ),
            FormulaRule(
                name="dormant_demand_window",
                expression=(
                    "sorties sur "
                    f"{DORMANT_DEMAND_WINDOW_DAYS} jours glissants avant data_date, "
                    "pour la reference ou un equivalent, dans un autre magasin"
                ),
            ),
            FormulaRule(
                name="forecast_interval",
                expression=(
                    "forecast_value ± z_h * max(MAD, 0.5) * sqrt(horizon_months)"
                ),
            ),
        ],
    )


@router.get(
    "/health",
    operation_id="getHealth",
    summary="Santé de l'API, de la base et du SDK Oreus",
    response_model=Health,
    openapi_extra=PUBLIC,
)
def get_health() -> Health:
    database = ComponentState.UP if check_database() else ComponentState.DOWN
    # The assistant (Oreus SDK) is not wired yet: report it honestly.
    oreus = ComponentState.DOWN
    healthy = database is ComponentState.UP and oreus is ComponentState.UP
    return Health(
        status=HealthStatus.OK if healthy else HealthStatus.DEGRADED,
        database=database,
        oreus_sdk=oreus,
    )
