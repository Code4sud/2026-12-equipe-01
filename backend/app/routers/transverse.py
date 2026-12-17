"""Cross-cutting routes: login, profile, stores, freshness, rules, health."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from ..config import (
    DEMO_PASSWORDS,
    DEMO_USERS,
    DORMANT_THRESHOLDS_MONTHS,
    RULES_VERSION,
    SCORE_WEIGHTS,
    SECURITY_COEFFICIENT,
)
from ..deps import CurrentUser, ERR_401, ERR_403, ERR_404, error_responses, get_current_user
from ..errors import ApiError, not_implemented
from ..persistence.health import check_database
from ..schemas.models import (
    ComponentState,
    Error,
    FormulaRule,
    Freshness,
    Health,
    LoginRequest,
    LoginResponse,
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
    raise not_implemented("listMagasins")


@router.get(
    "/meta/freshness",
    operation_id="getFreshness",
    summary="Date des données de chaque fichier",
    response_model=Freshness,
    responses=error_responses(ERR_401),
)
def get_freshness(user: CurrentUser) -> Freshness:
    raise not_implemented("getFreshness")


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
                expression="max(0, available_stock - safety_stock)",
            ),
            FormulaRule(
                name="coverage_days",
                expression="available_stock / max(0.01, avg_daily_consumption)",
            ),
            FormulaRule(
                name="supplier_score",
                expression="60 % prix total HT + 30 % délai + 10 % disponibilité immédiate",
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
