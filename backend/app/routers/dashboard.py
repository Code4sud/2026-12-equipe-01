"""Page 1 · Dashboard: KPIs, stock-out alerts, dormant stock, forecasts."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from ..config import DORMANT_DEFAULT_THRESHOLD_MONTHS, DORMANT_THRESHOLDS_MONTHS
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
from ..schemas.models import Role
from ..services import analytics
from ..services import forecasts as forecast_service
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
    scope = resolve_store_scope(user, store_id)
    return analytics.dashboard_summary(scope, category)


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
    scope = resolve_store_scope(user, store_id)
    return analytics.list_alerts(
        scope, category, criticality, pagination.page, pagination.page_size
    )


@router.get(
    "/alerts/{alert_id}",
    operation_id="getAlert",
    summary="Détail d'une alerte",
    response_model=AlertDetail,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_alert(user: CurrentUser, alert_id: AlertIdPath) -> AlertDetail:
    return analytics.get_alert(
        alert_id, user.store_id, restrict=user.role is Role.STORE_MANAGER
    )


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
        int,
        Query(
            alias="threshold_months",
            description=(
                "Durée minimale sans sortie, en mois. Valeurs admises : "
                + ", ".join(str(v) for v in DORMANT_THRESHOLDS_MONTHS)
                + ". Toute autre valeur est refusée en 400 invalid_threshold."
            ),
        ),
    ] = DORMANT_DEFAULT_THRESHOLD_MONTHS,
    store_id: StoreIdQuery = None,
    category: CategoryFilterQuery = None,
    pagination: Pagination = None,
) -> DormantList:
    scope = resolve_store_scope(user, store_id)
    return analytics.list_dormant(
        threshold_months, scope, category, pagination.page, pagination.page_size
    )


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
    scoped_store = resolve_store_scope(user, store_id)
    return forecast_service.list_forecasts(scoped_store, category, horizon)
