"""Page 1 · Dashboard: KPIs, stock-out alerts, dormant stock, forecasts."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from ..deps import (
    ERR_401,
    ERR_403,
    ERR_404,
    CategoryFilterQuery,
    CurrentUser,
    Pagination,
    StoreIdQuery,
    error_responses,
    resolve_store_scope,
)
from ..errors import not_implemented
from ..schemas.models import (
    AlertDetail,
    AlertList,
    Criticality,
    DashboardSummary,
    DormantList,
    ForecastList,
)

router = APIRouter(tags=["Page 1 · Dashboard"])

AlertIdPath = Annotated[str, Path(alias="alert_id", description="Identifiant de l'alerte.")]


@router.get(
    "/dashboard/summary",
    operation_id="getDashboardSummary",
    summary="KPIs du tableau de bord",
    response_model=DashboardSummary,
    responses=error_responses(ERR_401, ERR_403),
)
def get_dashboard_summary(
    user: CurrentUser,
    store_id: StoreIdQuery = None,
    category: CategoryFilterQuery = None,
) -> DashboardSummary:
    resolve_store_scope(user, store_id)
    raise not_implemented("getDashboardSummary")


@router.get(
    "/alerts",
    operation_id="listAlerts",
    summary="Ruptures anticipées classées par criticité",
    response_model=AlertList,
    responses=error_responses(ERR_401, ERR_403),
)
def list_alerts(
    user: CurrentUser,
    store_id: StoreIdQuery = None,
    category: CategoryFilterQuery = None,
    criticality: Annotated[
        Criticality | None,
        Query(alias="criticality", description="Filtre sur la criticité."),
    ] = None,
    pagination: Pagination = None,
) -> AlertList:
    resolve_store_scope(user, store_id)
    raise not_implemented("listAlerts")


@router.get(
    "/alerts/{alert_id}",
    operation_id="getAlert",
    summary="Détail d'une alerte",
    response_model=AlertDetail,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_alert(user: CurrentUser, alert_id: AlertIdPath) -> AlertDetail:
    raise not_implemented("getAlert")


@router.get(
    "/dormant-stock",
    operation_id="listDormants",
    summary="Stocks dormants et redistribution suggérée",
    response_model=DormantList,
    responses=error_responses(ERR_401, ERR_403),
)
def list_dormant_stock(
    user: CurrentUser,
    threshold_months: Annotated[
        int, Query(alias="threshold_months", description="Durée minimale sans sortie, en mois.")
    ] = 12,
    store_id: StoreIdQuery = None,
    category: CategoryFilterQuery = None,
    pagination: Pagination = None,
) -> DormantList:
    resolve_store_scope(user, store_id)
    raise not_implemented("listDormants")


@router.get(
    "/forecasts",
    operation_id="listForecasts",
    summary="Prévisions agrégées à 1, 3 et 6 mois",
    response_model=ForecastList,
    responses=error_responses(ERR_401, ERR_403),
)
def list_forecasts(
    user: CurrentUser,
    store_id: StoreIdQuery = None,
    category: CategoryFilterQuery = None,
    horizon: Annotated[
        int | None, Query(description="Horizon de prévision en mois (1, 3 ou 6).")
    ] = None,
) -> ForecastList:
    resolve_store_scope(user, store_id)
    raise not_implemented("listForecasts")
