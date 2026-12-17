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
from ..schemas.models import (
    Equivalents,
    ForecastList,
    PartDetail,
    PartMovements,
    PartSearchResponse,
    PartStocks,
    PartSuppliers,
)
from ..services import analytics
from ..services import forecasts as forecast_service
from ..services import parts as parts_service

router = APIRouter(tags=["Page 2 · Part lookup"])

PartIdPath = Annotated[str, Path(alias="part_id", description="Référence de la pièce.")]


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
        str | None, Query(alias="vehicle_id", description="Filtre sur le véhicule compatible.")
    ] = None,
    manufacturer: Annotated[
        str | None, Query(alias="manufacturer", description="Fabricant (anonymisé).")
    ] = None,
    store_id: StoreIdQuery = None,
    pagination: Pagination = None,
) -> PartSearchResponse:
    scope = resolve_store_scope(user, store_id)
    return parts_service.search(
        text=text,
        category=category,
        vehicle_id=vehicle_id,
        manufacturer=manufacturer,
        store_id=scope,
        page=pagination.page,
        page_size=pagination.page_size,
    )


@router.get(
    "/parts/{part_id}",
    operation_id="getPart",
    summary="Fiche pièce",
    response_model=PartDetail,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_part(
    user: CurrentUser, part_id: PartIdPath, store_id: StoreIdQuery = None
) -> PartDetail:
    scope = resolve_store_scope(user, store_id)
    return parts_service.get_part(part_id, scope)


@router.get(
    "/parts/{part_id}/equivalents",
    operation_id="getPartEquivalents",
    summary="Groupe d'équivalence d'une pièce",
    response_model=Equivalents,
    responses=error_responses(ERR_401, ERR_404),
)
def get_part_equivalents(user: CurrentUser, part_id: PartIdPath) -> Equivalents:
    return parts_service.equivalents(part_id)


@router.get(
    "/parts/{part_id}/forecast",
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
    scope = resolve_store_scope(user, store_id)
    return forecast_service.part_forecast(part_id, scope, horizon)


@router.get(
    "/parts/{part_id}/stocks",
    operation_id="getPartStocks",
    summary="Stock d'une pièce dans chaque magasin",
    response_model=PartStocks,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_part_stocks(
    user: CurrentUser, part_id: PartIdPath, store_id: StoreIdQuery = None
) -> PartStocks:
    scope = resolve_store_scope(user, store_id)
    return analytics.part_stocks(part_id, scope)


@router.get(
    "/parts/{part_id}/suppliers",
    operation_id="getPartSuppliers",
    summary="Offres fournisseurs d'une pièce",
    response_model=PartSuppliers,
    responses=error_responses(ERR_401, ERR_404),
)
def get_part_suppliers(
    user: CurrentUser,
    part_id: PartIdPath,
    include_equivalents: Annotated[
        bool,
        Query(description="Inclure les offres des pièces équivalentes."),
    ] = False,
) -> PartSuppliers:
    return analytics.part_suppliers(part_id, include_equivalents)


@router.get(
    "/parts/{part_id}/movements",
    operation_id="getPartMovements",
    summary="Historique des mouvements d'une pièce",
    response_model=PartMovements,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_part_movements(
    user: CurrentUser,
    part_id: PartIdPath,
    store_id: StoreIdQuery = None,
    pagination: Pagination = None,
) -> PartMovements:
    scope = resolve_store_scope(user, store_id)
    return analytics.part_movements(part_id, scope, pagination.page, pagination.page_size)
