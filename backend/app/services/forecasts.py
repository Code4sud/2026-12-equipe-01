"""Deterministic consumption forecasts at 1, 3 and 6 months.

This engine forecasts DEMAND (outbound consumption), not stock-outs: it never
reads `stocks_magasins.csv` for the amounts and knows nothing of coverage. The
stock-out alerts live in `services/analytics.py` (`/alerts`) and do not call
this module.

Reference: Jay/documents/previsions-consommation-spec/document.md.
Every number comes from the CSV movement lines through the formulas below; no
language model is involved and the stock file is never read for the amounts
(only to resolve a category or a store list). Same inputs and same
`rules_version` give the same output.

The pure entry point `forecast(...)` is callable outside any HTTP route, for
the Oreus agent (same constraint as `services.cascade`).
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date

from ..config import (
    FORECAST_CAP_PERCENTILE,
    FORECAST_HORIZONS_MONTHS,
    FORECAST_INTERVAL_Z,
    FORECAST_MAD_FLOOR_UNITS,
    FORECAST_METHOD,
    FORECAST_MIN_ACTIVE_MONTHS_PER_HORIZON,
    FORECAST_RELIABILITY_RULES,
    FORECAST_SERIES_HISTORY_MONTHS,
    FORECAST_WINDOW_MONTHS,
    RULES_VERSION,
)
from ..errors import ApiError
from ..persistence import csv_store as store
from ..schemas.models import (
    Category,
    Forecast,
    ForecastList,
    ForecastPoint,
    ForecastScope,
    Meta,
    Reliability,
)

MOVEMENTS_SOURCE = "mouvements_stocks.csv"
STOCKS_SOURCE = "stocks_magasins.csv"


# ---------- Rounding (full precision inside, rounded at output) ----------
def _amount(value: float) -> float:
    """Forecast amounts: 6 decimals keep exact rationals like 115.25."""
    return round(value + 0.0, 6)


def _bound(value: float) -> float:
    return round(value + 0.0, 4)


# ---------- Calendar helpers ----------
def _month_index(period: str) -> int:
    """`AAAA-MM` -> linear month counter."""
    year, month = period.split("-")
    return int(year) * 12 + int(month)


def _period(index: int) -> str:
    year, month = divmod(index - 1, 12)
    return f"{year:04d}-{month + 1:02d}"


def _closed_months(reference: date, count: int) -> list[str]:
    """The `count` calendar months CLOSED before `reference`, oldest first.

    The current month is excluded because it is incomplete: including it would
    add an artificial zero (spec § 1.1).
    """
    last_closed = reference.year * 12 + reference.month - 1
    return [_period(last_closed - offset) for offset in range(count - 1, -1, -1)]


# ---------- Window collection ----------
@dataclass
class _Window:
    """Capped outbound history of one scope on the forecast window."""

    values: list[float]  # capped monthly totals, 24 closed months, oldest first
    events: int  # outbound movements inside the window
    active_months: int  # distinct months with at least one outbound in the window
    capped: int  # movements above the p95 cap inside the window
    depth_months: int  # months between the first outbound and data_date
    unknown_category_value: float  # window demand with no resolvable category


def _all_store_ids(store_ids: list[str]) -> list[str]:
    """Store ids to sum, restricted to what actually exists."""
    known = set(store.stores_index())
    known.update(store_id for store_id, _ in store.outbound_months())
    if not store_ids:
        return sorted(known)
    return [store_id for store_id in store_ids if store_id in known]


def _collect(
    ids: list[str],
    part_id: str | None,
    category: str | None,
    data_date: date,
) -> _Window:
    """Sum the capped outbound movements of the scope over the closed window.

    A pair is in scope when its category resolves to the requested one; a pair
    with no category (no stock line) is excluded when a filter is active, and
    its demand is counted aside to be reported in `reliability_reason` (§ 6).
    """
    months = _closed_months(data_date, FORECAST_WINDOW_MONTHS)
    month_set = set(months)
    sums = {period: 0.0 for period in months}
    cap = store.outbound_cap(FORECAST_CAP_PERCENTILE)
    pairs = store.category_pairs() if category is not None else {}
    wanted = set(ids)

    events = 0
    capped = 0
    active: set[str] = set()
    first_month: int | None = None
    unknown_value = 0.0

    for (store_id, item_id), per_month in store.outbound_months().items():
        if store_id not in wanted:
            continue
        if part_id is not None and item_id != part_id:
            continue
        pair_category = pairs.get((store_id, item_id))
        in_scope = category is None or pair_category == category

        if in_scope:
            # Depth is measured on the whole history, never on the window.
            local_first = min(_month_index(period) for period in per_month)
            first_month = (
                local_first if first_month is None else min(first_month, local_first)
            )

        for period, quantities in per_month.items():
            if period not in month_set:
                continue
            value = sum(min(q, cap) for q in quantities)
            if not in_scope:
                if category is not None and pair_category is None:
                    unknown_value += value
                continue
            sums[period] += value
            events += len(quantities)
            active.add(period)
            capped += sum(1 for q in quantities if q > cap)

    reference_index = data_date.year * 12 + data_date.month
    depth = reference_index - first_month if first_month is not None else 0

    return _Window(
        values=[sums[period] for period in months],
        events=events,
        active_months=len(active),
        capped=capped,
        depth_months=depth,
        unknown_category_value=unknown_value,
    )


# ---------- Reliability ----------
def _base_reliability(depth: int, active: int, events: int) -> Reliability:
    high = FORECAST_RELIABILITY_RULES["HIGH"]
    medium = FORECAST_RELIABILITY_RULES["MEDIUM"]
    if (
        depth >= high["min_depth_months"]
        and active >= high["min_active_months"]
        and events >= high["min_events"]
    ):
        return Reliability.HIGH
    if depth >= medium["min_depth_months"] and (
        active >= medium["min_active_months"] or events >= medium["min_events"]
    ):
        return Reliability.MEDIUM
    return Reliability.LOW


def _reliability(
    depth: int, active: int, events: int, horizon: int
) -> tuple[Reliability, Reliability]:
    """(tier before the horizon clause, tier actually published)."""
    base = _base_reliability(depth, active, events)
    if active < horizon * FORECAST_MIN_ACTIVE_MONTHS_PER_HORIZON:
        return base, Reliability.LOW
    return base, base


def _plural(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count <= 1 else plural}"


def _reason(
    window: _Window,
    base: Reliability,
    applied: Reliability,
    horizon: int,
    category: str | None,
) -> str:
    """The rule that produced the index, written in numbers (spec § 4.3)."""
    counters = (
        f"profondeur {window.depth_months} mois, "
        f"{_plural(window.active_months, 'mois non nul', 'mois non nuls')} "
        f"sur {FORECAST_WINDOW_MONTHS}, "
        f"{_plural(window.events, 'événement', 'événements')}"
    )
    if window.events == 0:
        text = (
            f"aucune sortie sur la fenêtre des {FORECAST_WINDOW_MONTHS} mois clos : "
            f"prévision nulle, fiabilité {applied.value}"
        )
    elif applied is not base:
        text = (
            f"{counters} : {base.value} à h={horizon}, déclassé {applied.value} "
            f"({window.active_months} mois non nuls < {horizon})"
        )
    elif base is Reliability.LOW:
        text = f"{counters} : {base.value} (historique insuffisant)"
    else:
        text = f"{counters} : {base.value}"
    if window.capped:
        text += (
            f" ; {window.capped} mouvement(s) écrêté(s) au p95 sur la fenêtre"
        )
    if category is not None:
        in_scope = sum(window.values)
        total = in_scope + window.unknown_category_value
        share = 100.0 * window.unknown_category_value / total if total > 0 else 0.0
        text += (
            f" ; filtre catégorie {category} : {window.unknown_category_value:.0f} u "
            f"exclues faute de catégorie résoluble ({share:.1f} % de la fenêtre)"
        )
    return text


# ---------- Interval ----------
def _mad(values: list[float]) -> float:
    """Robust spread: 1.4826 x median absolute deviation (spec § 3.1)."""
    median = statistics.median(values)
    return 1.4826 * statistics.median([abs(value - median) for value in values])


# ---------- Series ----------
def _series(
    values: list[float],
    horizon: int,
    monthly: float,
    spread: float,
    data_date: date,
) -> list[ForecastPoint]:
    """12 closed history months, then `horizon` projected months (spec § 9.2, 9.3).

    History points carry `actual` only, projected points carry `forecasted`,
    `low` and `high` only, at the monthly scale: the horizon total and its
    interval live on the `Forecast` itself. No point ever carries both.
    """
    closed = _closed_months(data_date, FORECAST_WINDOW_MONTHS)
    history_periods = closed[-FORECAST_SERIES_HISTORY_MONTHS:]
    history_values = values[-FORECAST_SERIES_HISTORY_MONTHS:]
    last_closed = _month_index(closed[-1])
    points = [
        ForecastPoint(period=period, actual=_bound(value))
        for period, value in zip(history_periods, history_values)
    ]
    z = FORECAST_INTERVAL_Z[horizon]
    for step in range(1, horizon + 1):
        # Projected points are CUMULATIVE over the horizon (spec § 2.1, § 3.1):
        # the point at step k carries mu * k and the band z_h * spread * sqrt(k),
        # which reproduces the reference bounds exactly at k = h.
        value = max(0.0, monthly * step)
        if monthly == 0.0:
            low = high = 0.0
        else:
            sigma = z * spread * math.sqrt(step)
            low = max(0.0, value - sigma)
            high = value + sigma
        points.append(
            ForecastPoint(
                period=_period(last_closed + step),
                forecasted=_amount(value),
                low=_bound(low),
                high=_bound(high),
            )
        )
    return points


# ---------- Meta ----------
def _meta(category: str | None) -> Meta:
    """Only the files actually read: the stock file only serves the category join."""
    used = {MOVEMENTS_SOURCE}
    if category is not None:
        used.add(STOCKS_SOURCE)
    return Meta(
        data_date=store.data_date(),
        sources=[name for name in store.sources() if name in used],
        rules_version=RULES_VERSION,
    )


# ---------- One Forecast ----------
def _build(
    scope: ForecastScope,
    window: _Window,
    horizon: int,
    data_date: date,
    category: str | None,
) -> Forecast:
    base, applied = _reliability(
        window.depth_months, window.active_months, window.events, horizon
    )

    spread = max(_mad(window.values), FORECAST_MAD_FLOOR_UNITS)
    if window.events == 0 or sum(window.values) == 0.0:
        monthly = 0.0
        forecasted = 0.0
    else:
        monthly = sum(window.values) / FORECAST_WINDOW_MONTHS
        forecasted = max(0.0, monthly * horizon)

    return Forecast(
        scope=scope,
        horizon_months=horizon,
        forecasted_quantity=_amount(forecasted),
        reliability=applied,
        reliability_reason=_reason(window, base, applied, horizon, category),
        method=FORECAST_METHOD,
        series=_series(window.values, horizon, monthly, spread, data_date),
    )


def _scope(store_id: str | None, part_id: str | None, category: str | None) -> ForecastScope:
    return ForecastScope(
        store_id=store_id,
        part_id=part_id,
        category=Category(category) if category is not None else None,
    )


# ---------- Pure entry point (Oreus agent) ----------
def forecast(
    store_ids: list[str],
    part_id: str | None,
    category: str | None,
    horizon: int,
    data_date: date,
) -> Forecast:
    """Compute one forecast without any HTTP layer.

    `store_ids` lists the stores summed into the scope. An empty list means
    the consolidated view over every known store (`scope.store_id = None`).
    """
    return _run(store_ids, part_id, category, [horizon], data_date)[0]


def _run(
    store_ids: list[str],
    part_id: str | None,
    category: str | None,
    horizons: list[int],
    data_date: date,
) -> list[Forecast]:
    for horizon in horizons:
        if horizon not in FORECAST_HORIZONS_MONTHS:
            raise ApiError(
                422,
                "invalid_horizon",
                "Horizon de prévision invalide : 1, 3 ou 6 mois.",
                {"horizon": horizon},
            )
    ids = _all_store_ids(store_ids)
    window = _collect(ids, part_id, category, data_date)
    store_id = store_ids[0] if len(store_ids) == 1 else None
    scope = _scope(store_id, part_id, category)
    return [
        _build(scope, window, horizon, data_date, category) for horizon in horizons
    ]


# ---------- Route-level services ----------
def _horizons(horizon: int | None) -> list[int]:
    if horizon is None:
        return list(FORECAST_HORIZONS_MONTHS)
    if horizon not in FORECAST_HORIZONS_MONTHS:
        raise ApiError(
            422,
            "invalid_horizon",
            "Horizon de prévision invalide : 1, 3 ou 6 mois.",
            {"horizon": horizon},
        )
    return [horizon]


def list_forecasts(
    store_id: str | None,
    category: Category | None,
    horizon: int | None,
) -> ForecastList:
    """Aggregated forecasts: one store, or consolidated when `store_id` is absent."""
    data_date = store.data_date()
    horizons = _horizons(horizon)
    category_value = category.value if category is not None else None
    store_ids = [store_id] if store_id else []
    ids = _all_store_ids(store_ids)

    items: list[Forecast] = []
    if category_value is None or _has_category_series(ids, None, category_value):
        items = _run(store_ids, None, category_value, horizons, data_date)
    return ForecastList(meta=_meta(category_value), items=items)


def part_forecast(
    part_id: str,
    store_id: str | None,
    horizon: int | None,
) -> ForecastList:
    """Forecast of one part, in one store or consolidated across every store."""
    known = store.known_part_ids() | store.movement_part_ids()
    if part_id not in known:
        raise ApiError(404, "not_found", "Pièce inconnue.", {"part_id": part_id})
    data_date = store.data_date()
    horizons = _horizons(horizon)
    store_ids = [store_id] if store_id else []
    items = _run(store_ids, part_id, None, horizons, data_date)
    return ForecastList(meta=_meta(None), items=items)


def _has_category_series(
    ids: list[str], part_id: str | None, category: str
) -> bool:
    """True when the scope resolves at least one stock line of that category.

    A category with no resolvable series is omitted from the answer, never
    served as a silent zero forecast (spec § 5).
    """
    wanted = set(ids)
    for (store_id, item_id), pair_category in store.category_pairs().items():
        if store_id not in wanted:
            continue
        if part_id is not None and item_id != part_id:
            continue
        if pair_category == category:
            return True
    return False
