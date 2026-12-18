"""Dashboard analytics: stock-out alerts, dormant stock, KPIs.

This module owns the ALERT side of the dashboard: is the available stock enough
to cover the replenishment lead time. It does NOT produce consumption forecasts:
that is `services/forecasts.py`, a separate engine on separate routes
(`/forecasts`, `/parts/{id}/forecast`). The two must never be presented as one
feature: an alert reads `stocks_magasins.csv` and a 180-day average, a forecast
reads outbound movements only over 24 closed months and knows nothing of stock.

Deterministic, read from PostgreSQL through `db_store`; no language model is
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

from ..config import (
    ACTIVITY_WINDOW_DAYS,
    CONSUMPTION_WINDOW_DAYS,
    DORMANT_DEFAULT_THRESHOLD_MONTHS,
    DORMANT_DEMAND_WINDOW_DAYS,
    DORMANT_THRESHOLDS_MONTHS,
    RULES_VERSION,
    SECURITY_COEFFICIENT,
)
from ..errors import ApiError
from ..persistence import db_store as store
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
    Meta,
    MonthlyMovements,
    MovementItem,
    Pagination,
    PartMovements,
    PartStocks,
    PartSuppliers,
    RecentTrend,
    Redistribution,
    StoreStock,
    SuggestedAction,
)

TREND_WINDOW_DAYS = 90
TREND_TOLERANCE = 0.2
_CRITICALITY_ORDER = {Criticality.CRITICAL: 0, Criticality.HIGH: 1, Criticality.MODERATE: 2}


def _r(value: float, digits: int = 4) -> float:
    return round(value + 0.0, digits)


def _money(value: float) -> float:
    return round(value + 0.0, 2)


def meta(sources: list[str] | None = None) -> Meta:
    """Transparency block. `sources` restricts the list to the files actually read."""
    return Meta(
        data_date=store.data_date(),
        sources=sources if sources is not None else store.sources(),
        rules_version=RULES_VERSION,
    )


def _paginate(items: list, page: int, page_size: int) -> tuple[list, Pagination]:
    start = (page - 1) * page_size
    return items[start : start + page_size], Pagination(
        page=page, page_size=page_size, total=len(items)
    )


def _require_part(part_id: str) -> None:
    if part_id not in store.known_part_ids():
        raise ApiError(404, "part_not_found", "Pièce inconnue.", {"part_id": part_id})


def _months_between(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(0, months)


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


# ---------- Precomputed indexes (one pass over the CSV rows) ----------
@dataclass(frozen=True)
class _Index:
    reference: date
    outbound: dict[tuple[str, str], list[store.MovementRow]]
    last_outbound: dict[tuple[str, str], date]
    window_outbound: dict[tuple[str, str], float]
    demand_outbound: dict[tuple[str, str], float]
    lead_days: dict[str, tuple[float, str]]
    group_of: dict[str, list[str]]
    categories: dict[str, Category | None]
    first_movement: date | None
    active_pairs: frozenset[tuple[str, str]]


@lru_cache(maxsize=4)
def _build_index(_key: tuple[str, int, int, int]) -> _Index:
    reference = date.fromisoformat(_key[0])
    start = store.window_start(reference, CONSUMPTION_WINDOW_DAYS)
    demand_start = store.window_start(reference, DORMANT_DEMAND_WINDOW_DAYS)
    outbound = store.outbound_movements()
    last_outbound: dict[tuple[str, str], date] = {}
    window_outbound: dict[tuple[str, str], float] = {}
    demand_outbound: dict[tuple[str, str], float] = {}
    for key, rows in outbound.items():
        dated = [mv.movement_date for mv in rows if mv.movement_date]
        if dated:
            last_outbound[key] = max(dated)
        window_outbound[key] = sum(
            mv.quantity
            for mv in rows
            if mv.movement_date is not None and start < mv.movement_date <= reference
        )
        demand_outbound[key] = sum(
            mv.quantity
            for mv in rows
            if mv.movement_date is not None and demand_start < mv.movement_date <= reference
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
        demand_outbound=demand_outbound,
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


def _index(reference: date | None = None) -> _Index:
    ref = reference or store.data_date()
    return _build_index(
        (
            ref.isoformat(),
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
def _safety_stock(idx: _Index, lead: float, store_id: str, part_id: str) -> float:
    """Brief formula, no floor: avg_daily * delivery_days * 1.5 (S 5.2b)."""
    return _avg_daily(idx, store_id, part_id) * lead * SECURITY_COEFFICIENT


def _months_label(quantity: float) -> str:
    return f"{int(quantity)} unité" + ("s" if quantity != 1 else "")


def _dormant_redistribution(
    idx: _Index,
    row: store.StockRow,
    shortest: dict[str, float],
    stocks: dict[tuple[str, str], store.StockRow],
    stores: list[str],
) -> Redistribution | None:
    """Hardened rule (S 5.2): a need elsewhere, receiver in tension, donor able to cede."""
    group = idx.group_of.get(row.part_id, [row.part_id])
    lead_donor = shortest.get(row.part_id, 0.0)
    donor_floor = max(
        _safety_stock(idx, lead_donor, row.store_id, row.part_id), row.min_threshold
    )
    transferable = max(0.0, row.available_stock - donor_floor)
    if transferable <= 0:
        return None

    best: tuple[tuple[float, str], float, str, float] | None = None
    for other in stores:
        if other == row.store_id:
            continue
        used = sum(idx.demand_outbound.get((other, part), 0.0) for part in group)
        if used <= 0:
            continue
        needs: list[float] = []
        for part in group:
            other_row = stocks.get((other, part))
            available = other_row.available_stock if other_row else 0.0
            lead_other = shortest.get(part, 0.0)
            floor = max(
                _safety_stock(idx, lead_other, other, part),
                other_row.min_threshold if other_row else 0.0,
            )
            if available < floor:
                needs.append(floor - available)
        if not needs:
            continue
        key = (-used, other)
        if best is None or key < best[0]:
            best = (key, used, other, max(needs))
    if best is None:
        return None

    _, used, target, need = best
    quantity = min(transferable, max(0.0, need))
    reason = (
        f"{int(used)} sortie{'s' if int(used) != 1 else ''} sur les "
        f"{DORMANT_DEMAND_WINDOW_DAYS} derniers jours à {target} ; "
        f"cession possible de {_months_label(quantity)} sur {int(row.physical_stock)} "
        f"(cessible {int(transferable)}, disponible {int(row.available_stock)}, "
        f"seuil {int(donor_floor)})"
    )
    return Redistribution(target_store_id=target, reason=reason)


def _dormant_items(
    threshold_months: int,
    store_id: str | None,
    category: Category | str | None,
    reference: date | None = None,
) -> list[DormantItem]:
    if threshold_months not in DORMANT_THRESHOLDS_MONTHS:
        raise ApiError(
            400,
            "invalid_threshold",
            "Le seuil doit être l'une des valeurs autorisées : "
            + ", ".join(str(v) for v in DORMANT_THRESHOLDS_MONTHS)
            + ".",
            {"threshold_months": threshold_months, "allowed": DORMANT_THRESHOLDS_MONTHS},
        )
    resolved = store.data_date() if reference is None else reference
    idx = _index(resolved)
    if isinstance(category, str) and category in ("AUTO", "MOTO"):
        category = Category(category)
    elif isinstance(category, str):
        category = None
    stocks = store.stock_pairs()
    shortest = store.shortest_delivery_days()
    stores = sorted({key[0] for key in idx.demand_outbound})
    items: list[DormantItem] = []
    for row in store.load_stocks():
        if row.physical_stock <= 0 or not _in_scope(row, store_id, category):
            continue
        last = idx.last_outbound.get((row.store_id, row.part_id))
        # Floor: the pipeline's first movement when the pair has no known outbound.
        since = last or idx.first_movement or idx.reference
        months = _months_between(since, idx.reference)
        if months < threshold_months:
            continue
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
                redistribution=_dormant_redistribution(idx, row, shortest, stocks, stores),
            )
        )
    items.sort(key=lambda i: (-i.tied_up_value_excl_tax, i.store_id, i.part_id))
    return items


def dormant(
    threshold_months: int,
    store_id: str | None,
    category: str | None,
    data_date: date,
) -> list[DormantItem]:
    """Pure entry point (no FastAPI): value at stake computable outside HTTP."""
    return _dormant_items(threshold_months, store_id, category, reference=data_date)


def list_dormant(
    threshold_months: int,
    store_id: str | None,
    category: Category | None,
    page: int,
    page_size: int,
) -> DormantList:
    items = _dormant_items(threshold_months, store_id, category)
    window, pagination = _paginate(items, page, page_size)
    sources = [
        "stocks_magasins.csv",
        "mouvements_stocks.csv",
        "referentiel_equivalences.csv",
    ]
    if any(i.redistribution is not None for i in items):
        sources.append("catalogue_fournisseurs.csv")
    return DormantList(
        meta=meta(sources),
        threshold_months=threshold_months,
        total_value_excl_tax=_money(sum(i.tied_up_value_excl_tax for i in items)),
        items=window,
        pagination=pagination,
    )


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
    dormant = _dormant_items(DORMANT_DEFAULT_THRESHOLD_MONTHS, store_id, category)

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
            threshold_months=DORMANT_DEFAULT_THRESHOLD_MONTHS,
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
