"""Page 2 · Part lookup: search, part sheet, equivalents, forecast."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from ..deps import (
    ERR_401,
    ERR_403,
    ERR_404,
    CategoryFilterQuery,
    CurrentUser,
    FreeTextQuery,
    Pagination,
    StoreIdQuery,
    error_responses,
    resolve_store_scope,
)
from ..errors import not_implemented
from ..schemas.models import (
    Equivalents,
    ForecastList,
    PartDetail,
    PartSearchResponse,
)

router = APIRouter(tags=["Page 2 · Recherche de pièce"])

PartIdPath = Annotated[str, Path(alias="id_piece", description="Référence de la pièce.")]


@router.get(
    "/parts/search",
    operation_id="searchParts",
    summary="Recherche de pièce",
    response_model=PartSearchResponse,
    responses=error_responses(ERR_401, ERR_403),
)
def search_parts(
    user: CurrentUser,
    text: FreeTextQuery = None,
    category: CategoryFilterQuery = None,
    vehicle_id: Annotated[
        str | None, Query(alias="id_vehicule", description="Filtre sur le véhicule compatible.")
    ] = None,
    manufacturer: Annotated[
        str | None, Query(alias="fabricant", description="Fabricant (anonymisé).")
    ] = None,
    store_id: StoreIdQuery = None,
    pagination: Pagination = None,
) -> PartSearchResponse:
    resolve_store_scope(user, store_id)
    raise not_implemented("searchParts")


@router.get(
    "/parts/{id_piece}",
    operation_id="getPart",
    summary="Fiche pièce",
    response_model=PartDetail,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_part(
    user: CurrentUser, part_id: PartIdPath, store_id: StoreIdQuery = None
) -> PartDetail:
    resolve_store_scope(user, store_id)
    raise not_implemented("getPart")


@router.get(
    "/parts/{id_piece}/equivalents",
    operation_id="getPartEquivalents",
    summary="Groupe d'équivalence d'une pièce",
    response_model=Equivalents,
    responses=error_responses(ERR_401, ERR_404),
)
def get_part_equivalents(user: CurrentUser, part_id: PartIdPath) -> Equivalents:
    raise not_implemented("getPartEquivalents")


@router.get(
    "/parts/{id_piece}/forecast",
    operation_id="getPartForecast",
    summary="Prévision d'une pièce",
    response_model=ForecastList,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_part_forecast(
    user: CurrentUser,
    part_id: PartIdPath,
    store_id: StoreIdQuery = None,
    horizon: Annotated[int | None, Query(description="Horizon en mois (1, 3 ou 6).")] = None,
) -> ForecastList:
    resolve_store_scope(user, store_id)
    raise not_implemented("getPartForecast")
