"""Shared dependencies: auth, roles, store scope, pagination.

Wire names (query parameters, path parameters, JSON keys) stay French because
they come from openapi.yaml; Python identifiers are English and carry an alias.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import DEMO_USERS
from .errors import ApiError
from .schemas.models import Categorie, Error, Role, User
from .security import decode_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> User:
    """Validate the demo account token. 401 otherwise."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise ApiError(401, "unauthorized", "Jeton Bearer absent.")
    payload = decode_token(credentials.credentials)
    if payload is None:
        raise ApiError(401, "invalid_token", "Jeton absent, expiré ou invalide.")
    login = payload.get("sub", "")
    user = DEMO_USERS.get(login)
    if user is None:
        raise ApiError(401, "invalid_token", "Utilisateur inconnu.")
    return user.model_copy(update={"id": login})


def require_roles(*roles: Role):
    """Require one of `roles`, on top of authentication."""

    def dependency(user: Annotated[User, Depends(get_current_user)]) -> User:
        if user.role not in roles:
            raise ApiError(
                403,
                "forbidden_role",
                "Rôle insuffisant pour cette route : "
                + ", ".join(r.value for r in roles)
                + ".",
            )
        return user

    return dependency


# The two profiles of the brief.
CurrentUser = Annotated[
    User,
    Depends(require_roles(Role.STORE_MANAGER, Role.CENTRAL_MANAGER)),
]


def resolve_store_scope(user: User, store_id: str | None) -> str | None:
    """Apply the store manager isolation rule.

    A manager only sees his own store: without a parameter he gets his own;
    asking for another store returns 403. The central manager sees everything.
    """
    if user.role is Role.STORE_MANAGER:
        if store_id is None:
            return user.id_magasin
        if store_id != user.id_magasin:
            raise ApiError(
                403,
                "forbidden_scope",
                "Un responsable de magasin ne peut consulter que son propre magasin.",
            )
    return store_id


def enforce_store_scope(user: User, store_id: str) -> None:
    """Store isolation on an explicit request (cascade, proposal)."""
    if user.role is Role.STORE_MANAGER and store_id != user.id_magasin:
        raise ApiError(
            403,
            "forbidden_scope",
            "Un responsable de magasin ne peut agir que pour son propre magasin.",
        )


# ---------- Recurring request parameters ----------
StoreIdQuery = Annotated[
    str | None,
    Query(
        alias="id_magasin",
        description="Filtre par magasin (voir règle de cloisonnement).",
        examples=["MAG_01"],
    ),
]
CategoryFilterQuery = Annotated[
    Categorie | None,
    Query(alias="categorie", description="Parc concerné : AUTO ou MOTO."),
]
FreeTextQuery = Annotated[
    str | None,
    Query(
        alias="q",
        max_length=200,
        description="Texte libre (référence, désignation, véhicule).",
    ),
]


class PageParams:
    def __init__(
        self,
        page: Annotated[int, Query(ge=1, description="Numéro de page, à partir de 1.")] = 1,
        page_size: Annotated[
            int, Query(ge=1, le=200, description="Taille de page (50 par défaut, 200 max).")
        ] = 50,
    ) -> None:
        self.page = page
        self.page_size = page_size


Pagination = Annotated[PageParams, Depends(PageParams)]

# ---------- Reusable error responses ----------
ERR_400 = {400: {"model": Error, "description": "Requête invalide."}}
ERR_401 = {401: {"model": Error, "description": "Jeton absent ou invalide."}}
ERR_403 = {403: {"model": Error, "description": "Accès refusé (rôle ou périmètre de magasin)."}}
ERR_404 = {404: {"model": Error, "description": "Ressource introuvable."}}
ERR_409 = {409: {"model": Error, "description": "Conflit d'état."}}
ERR_422 = {422: {"model": Error, "description": "Requête bien formée mais impossible sur le plan métier."}}


def error_responses(*blocks: dict) -> dict:
    """Merge several error response blocks."""
    merged: dict = {}
    for block in blocks:
        merged.update(block)
    return merged
