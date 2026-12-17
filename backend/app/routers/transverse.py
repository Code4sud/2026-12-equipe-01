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
    EtatComposant,
    Error,
    FormuleRegle,
    Freshness,
    Health,
    LoginRequest,
    LoginResponse,
    MagasinList,
    PonderationsScoreFournisseur,
    RulesConfig,
    StatutHealth,
    User,
)
from ..security import create_token

router = APIRouter(tags=["Transverse"])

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
    user = DEMO_USERS.get(body.identifiant)
    if user is None or DEMO_PASSWORDS.get(body.identifiant) != body.mot_de_passe:
        raise ApiError(401, "invalid_credentials", "Identifiant ou mot de passe incorrect.")
    token, expires_in = create_token(body.identifiant)
    return LoginResponse(
        access_token=token,
        expires_in=expires_in,
        utilisateur=user.model_copy(update={"id": body.identifiant}),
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
    "/magasins",
    operation_id="listMagasins",
    summary="Magasins et paramètres de transfert",
    response_model=MagasinList,
    responses=error_responses(ERR_401),
)
def list_stores(user: CurrentUser) -> MagasinList:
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
        coefficient_securite=SECURITY_COEFFICIENT,
        ponderations_score_fournisseur=PonderationsScoreFournisseur(**SCORE_WEIGHTS),
        seuils_dormants_mois=DORMANT_THRESHOLDS_MONTHS,
        formules=[
            FormuleRegle(nom="stock_disponible", expression="stock_physique - stock_reserve"),
            FormuleRegle(
                nom="stock_securite",
                expression="consommation_moyenne_jour * delai_fournisseur_jours * 1.5",
            ),
            FormuleRegle(
                nom="qte_cessible",
                expression="max(0 ; stock_disponible - stock_securite)",
            ),
            FormuleRegle(
                nom="couverture_jours",
                expression="stock_disponible / max(0.01 ; consommation_moyenne_jour)",
            ),
            FormuleRegle(
                nom="score_fournisseur",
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
    database = EtatComposant.UP if check_database() else EtatComposant.DOWN
    # The assistant (Oreus SDK) is not wired yet: report it honestly.
    oreus = EtatComposant.DOWN
    healthy = database is EtatComposant.UP and oreus is EtatComposant.UP
    return Health(
        status=StatutHealth.OK if healthy else StatutHealth.DEGRADED,
        database=database,
        oreus_sdk=oreus,
    )
