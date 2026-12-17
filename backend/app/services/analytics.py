"""Dashboard analytics: stock-out alerts, dormant stock, forecasts, KPIs.

Deterministic, read from the CSV files through `csv_store`; no language model is
involved. Same inputs and same `rules_version` give the same output. The
formulas mirror `GET /config/rules`:

- available_stock   = physical_stock - reserved_stock
- avg_daily         = outbound quantity over CONSUMPTION_WINDOW_DAYS / window
- coverage_days     = available_stock / max(0.01, avg_daily)
- safety_stock      = avg_daily * delivery_days * SECURITY_COEFFICIENT
- criticality       = CRITICAL if coverage < lead, HIGH if coverage < lead * coef,
                      MODERATE if available_stock < min_threshold and the pair had an
                      outbound movement over the last ACTIVITY_WINDOW_DAYS days
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

from ..config import CONSUMPTION_WINDOW_DAYS, RULES_VERSION, SECURITY_COEFFICIENT
from ..errors import ApiError
from ..persistence import csv_store as store
from ..schemas.models import (
    Alert,
    AlertCounters,
    AlertDetail,
    AlertList,
    CalculationDetail,
    Category,
    CatalogOffer,
    Criticality,
    DashboardScope,
    DashboardSummary,
    DormantCounters,
    DormantItem,
    DormantList,
    Forecast,
    ForecastList,
    ForecastPoint,
    ForecastScope,
    Meta,
    MonthlyMovements,
    MovementItem,
    Pagination,
    PartMovements,
    PartStocks,
    PartSuppliers,
    RecentTrend,
    Redistribution,
    Reliability,
    StoreStock,
    SuggestedAction,
)

TREND_WINDOW_DAYS = 90
ACTIVITY_WINDOW_DAYS = 365
TREND_TOLERANCE = 0.2
FORECAST_HISTORY_MONTHS = 12
HORIZONS = (1, 3, 6)
_CRITICALITY_ORDER = {Criticality.CRITICAL: 0, Criticality.HIGH: 1, Criticality.MODERATE: 2}


def _r(value: float, digits: int = 4) -> float:
    return round(value + 0.0, digits)


def _money(value: float) -> float:
    return round(value + 0.0, 2)


def meta() -> Meta:
    return Meta(data_date=store.data_date(), sources=store.sources(), rules_version=RULES_VERSION)


def _paginate(items: list, page: int, page_size: int) -> tuple[list, Pagination]:
    start = (page - 1) * page_size
    return items[start : start + page_size], Pagination(
        page=page, page_size=page_size, total=len(items)
    )


def _require_part(part_id: str) -> None:
    if part_id not in store.known_part_ids():
        raise ApiError(404, "part_not_found", "Pièce inconnue.", {"part_id": part_id})


def _check_horizon(horizon: int | None) -> tuple[int, ...]:
    if horizon is None:
        return HORIZONS
    if horizon not in HORIZONS:
        raise ApiError(
            400,
            "invalid_horizon",
            "L'horizon doit valoir 1, 3 ou 6 mois.",
            {"horizon": horizon},
        )
    return (horizon,)


def _months_between(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(0, months)


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


# ---------- Precomputed indexes (one pass over the CSV rows) ----------
@dataclass(frozen=True)
class _Index:
    reference: date
    outbound: dict[tuple[str, str], list[store.MovementRow]]
    last_outbound: dict[tuple[str, str], date]
    window_outbound: dict[tuple[str, str], float]
    lead_days: dict[str, tuple[float, str]]
    group_of: dict[str, list[str]]
    categories: dict[str, Category | None]
    first_movement: date | None
    active_pairs: frozenset[tuple[str, str]]


@lru_cache(maxsize=4)
def _build_index(_key: tuple[str, int, int, int]) -> _Index:
    reference = store.data_date()
    start = store.window_start(reference, CONSUMPTION_WINDOW_DAYS)
    outbound = store.outbound_movements()
    last_outbound: dict[tuple[str, str], date] = {}
    window_outbound: dict[tuple[str, str], float] = {}
    for key, rows in outbound.items():
        dated = [mv.movement_date for mv in rows if mv.movement_date]
        if dated:
            last_outbound[key] = max(dated)
        window_outbound[key] = sum(
            mv.quantity
            for mv in rows
            if mv.movement_date is not None and start < mv.movement_date <= reference
        )

    groups: dict[str, list[str]] = {}
    for row in store.load_equivalences():
        if row.equivalence_id:
            groups.setdefault(row.equivalence_id, []).append(row.part_id)
    group_of: dict[str, list[str]] = {}
    for row in store.load_equivalences():
        group_of[row.part_id] = sorted(groups.get(row.equivalence_id, [row.part_id]))

    shortest = store.shortest_delivery_days()
    catalog_max = max((row.delivery_days for row in store.load_catalog()), default=0.0)
    lead_days: dict[str, tuple[float, str]] = {}
    for part_id in store.known_part_ids():
        if part_id in shortest:
            lead_days[part_id] = (shortest[part_id], "catalog_part")
            continue
        group_leads = [shortest[p] for p in group_of.get(part_id, []) if p in shortest]
        if group_leads:
            lead_days[part_id] = (min(group_leads), "catalog_equivalent")
        else:
            lead_days[part_id] = (catalog_max, "catalog_max_fallback")

    categories: dict[str, Category | None] = {}
    for part_id, (_, raw) in store.parts_descriptions().items():
        categories[part_id] = Category(raw) if raw in ("AUTO", "MOTO") else None

    dates = [mv.movement_date for mv in store.load_movements() if mv.movement_date]
    return _Index(
        reference=reference,
        outbound=outbound,
        last_outbound=last_outbound,
        window_outbound=window_outbound,
        lead_days=lead_days,
        group_of=group_of,
        categories=categories,
        first_movement=min(dates) if dates else None,
        active_pairs=frozenset(
            key
            for key, last in last_outbound.items()
            if last > reference - timedelta(days=ACTIVITY_WINDOW_DAYS)
        ),
    )


def _index() -> _Index:
    return _build_index(
        (
            str(store.data_dir()),
            id(store.load_stocks()),
            id(store.load_movements()),
            id(store.load_catalog()),
        )
    )


def _avg_daily(idx: _Index, store_id: str, part_id: str) -> float:
    return idx.window_outbound.get((store_id, part_id), 0.0) / float(CONSUMPTION_WINDOW_DAYS)


def _in_scope(row: store.StockRow, store_id: str | None, category: Category | None) -> bool:
    if store_id is not None and row.store_id != store_id:
        return False
    if category is not None and row.category != category.value:
        return False
    return True


# ---------- Alerts ----------
@dataclass(frozen=True)
class _AlertCalc:
    alert: Alert
    lead_source: str
    physical_stock: float
    reserved_stock: float
    min_threshold: float
    safety_stock: float
    donor: tuple[str, str, float, float] | None  # store, part, transferable, shipping


def _donor(
    idx: _Index,
    stocks: dict[tuple[str, str], store.StockRow],
    stores: dict[str, store.StoreRow],
    store_id: str,
    part_id: str,
) -> tuple[str, str, float, float] | None:
    """Cheapest other store holding a transferable quantity of the part or an equivalent."""
    best: tuple[float, float, str, str, float] | None = None
    for candidate_part in idx.group_of.get(part_id, [part_id]):
        lead, _ = idx.lead_days.get(candidate_part, (0.0, ""))
        for donor_id, donor_store in stores.items():
            if donor_id == store_id:
                continue
            row = stocks.get((donor_id, candidate_part))
            if row is None:
                continue
            safety = _avg_daily(idx, donor_id, candidate_part) * lead * SECURITY_COEFFICIENT
            transferable = max(0.0, row.available_stock - max(safety, row.min_threshold))
            if transferable <= 0:
                continue
            key = (donor_store.estimated_shipping_cost, donor_store.internal_transfer_days,
                   donor_id, candidate_part, transferable)
            if best is None or key[:4] < best[:4]:
                best = key
    if best is None:
        return None
    shipping, _, donor_id, donor_part, transferable = best
    return donor_id, donor_part, transferable, shipping


def _compute_alerts() -> list[_AlertCalc]:
    idx = _index()
    stocks = store.stock_pairs()
    stores = store.stores_index()
    alerts: list[_AlertCalc] = []
    for row in store.load_stocks():
        available = row.available_stock
        avg = _avg_daily(idx, row.store_id, row.part_id)
        lead, lead_source = idx.lead_days.get(row.part_id, (0.0, "unknown"))
        coverage = available / max(0.01, avg)
        if avg > 0 and coverage < lead:
            criticality = Criticality.CRITICAL
        elif avg > 0 and coverage < lead * SECURITY_COEFFICIENT:
            criticality = Criticality.HIGH
        elif available < row.min_threshold and (row.store_id, row.part_id) in idx.active_pairs:
            criticality = Criticality.MODERATE
        else:
            continue
        donor = _donor(idx, stocks, stores, row.store_id, row.part_id)
        if donor is not None:
            action = SuggestedAction.REBALANCE_TRANSFER
        elif criticality is Criticality.MODERATE:
            action = SuggestedAction.MONITOR
        else:
            action = SuggestedAction.SUPPLIER_PREORDER
        alerts.append(
            _AlertCalc(
                alert=Alert(
                    alert_id=f"AL_{row.store_id}_{row.part_id}",
                    store_id=row.store_id,
                    part_id=row.part_id,
                    description=row.description,
                    category=Category(row.category) if row.category in ("AUTO", "MOTO") else None,
                    criticality=criticality,
                    available_stock=_r(available),
                    avg_daily_consumption=_r(avg),
                    coverage_days=_r(coverage, 1),
                    replenishment_lead_days=_r(lead),
                    suggested_action=action,
                ),
                lead_source=lead_source,
                physical_stock=row.physical_stock,
                reserved_stock=row.reserved_stock,
                min_threshold=row.min_threshold,
                safety_stock=avg * lead * SECURITY_COEFFICIENT,
                donor=donor,
            )
        )
    alerts.sort(
        key=lambda c: (
            _CRITICALITY_ORDER[c.alert.criticality],
            c.alert.coverage_days,
            c.alert.store_id,
            c.alert.part_id,
        )
    )
    return alerts


def _scoped_alerts(
    store_id: str | None, category: Category | None, criticality: Criticality | None = None
) -> list[_AlertCalc]:
    return [
        c
        for c in _compute_alerts()
        if (store_id is None or c.alert.store_id == store_id)
        and (category is None or c.alert.category is category)
        and (criticality is None or c.alert.criticality is criticality)
    ]


def list_alerts(
    store_id: str | None,
    category: Category | None,
    criticality: Criticality | None,
    page: int,
    page_size: int,
) -> AlertList:
    items = [c.alert for c in _scoped_alerts(store_id, category, criticality)]
    window, pagination = _paginate(items, page, page_size)
    return AlertList(meta=meta(), items=window, pagination=pagination)


def _recent_trend(idx: _Index, store_id: str, part_id: str) -> tuple[RecentTrend, float, float]:
    recent_start = idx.reference - timedelta(days=TREND_WINDOW_DAYS)
    previous_start = recent_start - timedelta(days=TREND_WINDOW_DAYS)
    recent = previous = 0.0
    for mv in idx.outbound.get((store_id, part_id), []):
        if mv.movement_date is None:
            continue
        if recent_start < mv.movement_date <= idx.reference:
            recent += mv.quantity
        elif previous_start < mv.movement_date <= recent_start:
            previous += mv.quantity
    if previous == 0:
        trend = RecentTrend.RISING if recent > 0 else RecentTrend.STABLE
    elif recent > previous * (1 + TREND_TOLERANCE):
        trend = RecentTrend.RISING
    elif recent < previous * (1 - TREND_TOLERANCE):
        trend = RecentTrend.FALLING
    else:
        trend = RecentTrend.STABLE
    return trend, recent, previous


def get_alert(alert_id: str, scope_store_id: str | None, restrict: bool) -> AlertDetail:
    calc = next((c for c in _compute_alerts() if c.alert.alert_id == alert_id), None)
    if calc is None:
        raise ApiError(404, "alert_not_found", "Alerte introuvable.", {"alert_id": alert_id})
    if restrict and calc.alert.store_id != scope_store_id:
        raise ApiError(
            403,
            "forbidden_scope",
            "Un responsable de magasin ne peut consulter que son propre magasin.",
        )
    idx = _index()
    trend, recent, previous = _recent_trend(idx, calc.alert.store_id, calc.alert.part_id)
    return AlertDetail(
        **calc.alert.model_dump(),
        meta=meta(),
        calculation=CalculationDetail(
            formula=(
                "coverage_days = available_stock / max(0.01, avg_daily_consumption); "
                "CRITICAL si coverage_days < replenishment_lead_days, "
                f"HIGH si coverage_days < replenishment_lead_days * {SECURITY_COEFFICIENT}, "
                "MODERATE si available_stock < min_threshold avec au moins une sortie "
                f"sur les {ACTIVITY_WINDOW_DAYS} derniers jours"
            ),
            inputs={
                "physical_stock": calc.physical_stock,
                "reserved_stock": calc.reserved_stock,
                "available_stock": calc.alert.available_stock,
                "min_threshold": calc.min_threshold,
                "avg_daily_consumption": calc.alert.avg_daily_consumption,
                "consumption_window_days": CONSUMPTION_WINDOW_DAYS,
                "replenishment_lead_days": calc.alert.replenishment_lead_days,
                "lead_days_source": calc.lead_source,
                "safety_stock": _r(calc.safety_stock),
                "outbound_last_90_days": recent,
                "outbound_previous_90_days": previous,
                "transfer_donor_store_id": calc.donor[0] if calc.donor else None,
                "transfer_donor_part_id": calc.donor[1] if calc.donor else None,
                "transfer_donor_transferable_quantity": _r(calc.donor[2]) if calc.donor else None,
            },
            result=calc.alert.coverage_days,
        ),
        recent_trend=trend,
        trace_id=None,
    )


# ---------- Dormant stock ----------
def _dormant_items(
    threshold_months: int, store_id: str | None, category: Category | None
) -> list[DormantItem]:
    if threshold_months < 1:
        raise ApiError(
            400, "invalid_threshold", "Le seuil doit être d'au moins 1 mois.",
            {"threshold_months": threshold_months},
        )
    idx = _index()
    stores = sorted(store.stores_index())
    items: list[DormantItem] = []
    for row in store.load_stocks():
        if row.physical_stock <= 0 or not _in_scope(row, store_id, category):
            continue
        last = idx.last_outbound.get((row.store_id, row.part_id))
        since = last or idx.first_movement or idx.reference
        months = _months_between(since, idx.reference)
        if months < threshold_months:
            continue
        redistribution = None
        best: tuple[float, str] | None = None
        for other in stores:
            if other == row.store_id:
                continue
            used = sum(
                idx.window_outbound.get((other, p), 0.0)
                for p in idx.group_of.get(row.part_id, [row.part_id])
            )
            if used > 0 and (best is None or used > best[0]):
                best = (used, other)
        if best is not None:
            redistribution = Redistribution(
                target_store_id=best[1],
                reason=(
                    f"{best[0]:g} sorties sur les {CONSUMPTION_WINDOW_DAYS} derniers jours "
                    "pour cette référence ou un équivalent"
                ),
            )
        items.append(
            DormantItem(
                store_id=row.store_id,
                part_id=row.part_id,
                description=row.description,
                category=Category(row.category) if row.category in ("AUTO", "MOTO") else None,
                last_outbound_date=last,
                months_without_outbound=months,
                quantity=row.physical_stock,
                weighted_avg_cost_eur=row.weighted_avg_cost_eur,
                tied_up_value_excl_tax=_money(row.physical_stock * row.weighted_avg_cost_eur),
                redistribution=redistribution,
            )
        )
    items.sort(key=lambda i: (-i.tied_up_value_excl_tax, i.store_id, i.part_id))
    return items


def list_dormant(
    threshold_months: int,
    store_id: str | None,
    category: Category | None,
    page: int,
    page_size: int,
) -> DormantList:
    items = _dormant_items(threshold_months, store_id, category)
    window, pagination = _paginate(items, page, page_size)
    return DormantList(
        meta=meta(),
        threshold_months=threshold_months,
        total_value_excl_tax=_money(sum(i.tied_up_value_excl_tax for i in items)),
        items=window,
        pagination=pagination,
    )


# ---------- Forecasts ----------
def _forecast(
    scope: ForecastScope,
    part_ids: set[str] | None,
    horizons: tuple[int, ...],
) -> list[Forecast]:
    idx = _index()
    monthly: dict[str, float] = {}
    first: date | None = None
    for (mv_store, mv_part), rows in idx.outbound.items():
        if scope.store_id is not None and mv_store != scope.store_id:
            continue
        if part_ids is not None and mv_part not in part_ids:
            continue
        if part_ids is None and scope.category is not None:
            if idx.categories.get(mv_part) is not scope.category:
                continue
        for mv in rows:
            if mv.movement_date is None or mv.movement_date > idx.reference:
                continue
            key = _month_key(mv.movement_date)
            monthly[key] = monthly.get(key, 0.0) + mv.quantity
            if first is None or mv.movement_date < first:
                first = mv.movement_date

    ref_year, ref_month = idx.reference.year, idx.reference.month
    history_keys = []
    for delta in range(-FORECAST_HISTORY_MONTHS, 0):
        year, month = _shift_month(ref_year, ref_month, delta)
        history_keys.append(f"{year:04d}-{month:02d}")
    values = [monthly.get(key, 0.0) for key in history_keys]
    mean = sum(values) / len(values)
    std = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
    non_zero = sum(1 for v in values if v > 0)
    depth = _months_between(first, idx.reference) if first else 0
    if non_zero >= 9 and depth >= 24:
        reliability = Reliability.HIGH
    elif non_zero >= 4:
        reliability = Reliability.MEDIUM
    else:
        reliability = Reliability.LOW
    reason = (
        f"{non_zero} mois non nuls sur les {FORECAST_HISTORY_MONTHS} derniers mois complets, "
        f"{depth} mois d'historique. HIGH si >= 9 mois non nuls et >= 24 mois d'historique, "
        "MEDIUM si >= 4 mois non nuls, LOW sinon."
    )
    history = [ForecastPoint(period=key, actual=value) for key, value in zip(history_keys, values)]

    forecasts = []
    for horizon in horizons:
        future = []
        for delta in range(horizon):
            year, month = _shift_month(ref_year, ref_month, delta)
            future.append(
                ForecastPoint(
                    period=f"{year:04d}-{month:02d}",
                    forecasted=_r(mean, 2),
                    low=_r(max(0.0, mean - std), 2),
                    high=_r(mean + std, 2),
                )
            )
        forecasts.append(
            Forecast(
                scope=scope,
                horizon_months=horizon,
                forecasted_quantity=_r(mean * horizon, 2),
                reliability=reliability,
                reliability_reason=reason,
                method=(
                    f"moyenne mobile des sorties mensuelles sur {FORECAST_HISTORY_MONTHS} mois "
                    "complets, intervalle = moyenne ± 1 écart-type"
                ),
                series=history + future,
            )
        )
    return forecasts


def list_forecasts(
    store_id: str | None, category: Category | None, horizon: int | None
) -> ForecastList:
    horizons = _check_horizon(horizon)
    scope = ForecastScope(store_id=store_id, category=category)
    return ForecastList(meta=meta(), items=_forecast(scope, None, horizons))


def part_forecast(part_id: str, store_id: str | None, horizon: int | None) -> ForecastList:
    _require_part(part_id)
    horizons = _check_horizon(horizon)
    scope = ForecastScope(store_id=store_id, part_id=part_id)
    return ForecastList(meta=meta(), items=_forecast(scope, {part_id}, horizons))


# ---------- Dashboard summary ----------
def _cheapest_unit_price(part_id: str, idx: _Index) -> float | None:
    offers = store.catalog_by_part()
    prices = [o.unit_price_excl_tax for o in offers.get(part_id, [])]
    if not prices:
        prices = [
            o.unit_price_excl_tax
            for p in idx.group_of.get(part_id, [])
            for o in offers.get(p, [])
        ]
    return min(prices) if prices else None


def dashboard_summary(store_id: str | None, category: Category | None) -> DashboardSummary:
    idx = _index()
    value = sum(
        row.physical_stock * row.weighted_avg_cost_eur
        for row in store.load_stocks()
        if _in_scope(row, store_id, category)
    )
    alerts = _scoped_alerts(store_id, category)
    counters = AlertCounters(
        critical=sum(1 for c in alerts if c.alert.criticality is Criticality.CRITICAL),
        high=sum(1 for c in alerts if c.alert.criticality is Criticality.HIGH),
        moderate=sum(1 for c in alerts if c.alert.criticality is Criticality.MODERATE),
    )
    dormant = _dormant_items(12, store_id, category)

    savings = 0.0
    for calc in alerts:
        if calc.donor is None:
            continue
        need = max(calc.min_threshold, calc.safety_stock) - calc.alert.available_stock
        quantity = min(math.ceil(max(need, 1.0)), calc.donor[2])
        price = _cheapest_unit_price(calc.alert.part_id, idx)
        if price is None or quantity <= 0:
            continue
        savings += max(0.0, quantity * price - calc.donor[3])

    return DashboardSummary(
        meta=meta(),
        scope=DashboardScope(store_id=store_id, category=category),
        stock_value_excl_tax=_money(value),
        alerts=counters,
        dormant_stock=DormantCounters(
            threshold_months=12,
            reference_count=len(dormant),
            tied_up_value_excl_tax=_money(sum(i.tied_up_value_excl_tax for i in dormant)),
        ),
        potential_savings_excl_tax=_money(savings),
    )


# ---------- Part views for the assistant ----------
def part_stocks(part_id: str, store_id: str | None) -> PartStocks:
    _require_part(part_id)
    rows = [
        row
        for row in store.load_stocks()
        if row.part_id == part_id and (store_id is None or row.store_id == store_id)
    ]
    return PartStocks(
        meta=meta(),
        part_id=part_id,
        items=[
            StoreStock(
                store_id=row.store_id,
                physical_stock=row.physical_stock,
                reserved_stock=row.reserved_stock,
                available_stock=_r(row.available_stock),
                min_threshold=row.min_threshold,
                weighted_avg_cost_eur=row.weighted_avg_cost_eur,
            )
            for row in rows
        ],
        total_available_stock=_r(sum(row.available_stock for row in rows)),
        total_value_excl_tax=_money(
            sum(row.physical_stock * row.weighted_avg_cost_eur for row in rows)
        ),
    )


def part_suppliers(part_id: str, include_equivalents: bool) -> PartSuppliers:
    _require_part(part_id)
    idx = _index()
    part_ids = idx.group_of.get(part_id, [part_id]) if include_equivalents else [part_id]
    offers = store.catalog_by_part()
    items = [
        CatalogOffer(
            supplier_id=o.supplier_id,
            part_id=o.part_id,
            unit_price_excl_tax=o.unit_price_excl_tax,
            delivery_days=o.delivery_days,
            min_order_quantity=o.min_order_quantity,
            availability=o.availability,
            immediately_available=o.immediately_available,
        )
        for p in part_ids
        for o in offers.get(p, [])
    ]
    items.sort(key=lambda o: (o.unit_price_excl_tax, o.delivery_days, o.supplier_id, o.part_id))
    return PartSuppliers(meta=meta(), part_id=part_id, items=items)


def part_movements(
    part_id: str, store_id: str | None, page: int, page_size: int
) -> PartMovements:
    _require_part(part_id)
    rows = [
        mv
        for mv in store.load_movements()
        if mv.part_id == part_id and (store_id is None or mv.store_id == store_id)
    ]
    rows.sort(key=lambda mv: (mv.movement_date or date.min, mv.movement_id), reverse=True)
    monthly: dict[str, list[float]] = {}
    for mv in rows:
        if mv.movement_date is None:
            continue
        bucket = monthly.setdefault(_month_key(mv.movement_date), [0.0, 0.0])
        if mv.movement_type == "ENTREE":
            bucket[0] += mv.quantity
        elif mv.movement_type == "SORTIE":
            bucket[1] += mv.quantity
    items = [
        MovementItem(
            movement_id=mv.movement_id,
            store_id=mv.store_id,
            movement_type=mv.movement_type,
            quantity=mv.quantity,
            movement_date=mv.movement_date,
        )
        for mv in rows
    ]
    window, pagination = _paginate(items, page, page_size)
    return PartMovements(
        meta=meta(),
        part_id=part_id,
        store_id=store_id,
        total_inbound=sum(mv.quantity for mv in rows if mv.movement_type == "ENTREE"),
        total_outbound=sum(mv.quantity for mv in rows if mv.movement_type == "SORTIE"),
        monthly=[
            MonthlyMovements(period=key, inbound=value[0], outbound=value[1])
            for key, value in sorted(monthly.items())
        ],
        items=window,
        pagination=pagination,
    )
