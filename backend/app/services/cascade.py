"""Deterministic availability cascade (levels 1, 2, 3) and recommendation.

Reference: Jay/documents/cascade-spec/document.md. Every number produced here
comes from the CSV inputs through the formulas below; no language model is
involved. Same inputs and same `rules_version` give the same output.
"""
from __future__ import annotations

import threading
import uuid
from datetime import date, datetime, timezone

from ..config import (
    CONSUMPTION_WINDOW_DAYS,
    RULES_VERSION,
    SCORE_WEIGHTS,
    SECURITY_COEFFICIENT,
    TIME_VALUE_PER_DAY_EUR,
)
from ..errors import ApiError
from ..persistence import csv_store as store
from ..schemas.models import (
    CalculationDetail,
    CascadeRequest,
    CascadeRequestData,
    DecisionTrace,
    EvaluatedEquivalent,
    Level1Local,
    Level2Pooling,
    Level3Suppliers,
    Meta,
    Recommendation,
    RecommendationOption,
    ScoreWeights,
    SupplierOffer,
    TransferCandidate,
    TransferVsPurchase,
    User,
    Role,
)

# ---------- Rounding helpers (full precision in, rounded at output) ----------
def _money(value: float) -> float:
    return round(value + 0.0, 2)


def _ratio(value: float) -> float:
    return round(value + 0.0, 4)


def _score(value: float) -> float:
    return round(min(100.0, max(0.0, value)), 1)


# ---------- Shared meta ----------
def _meta() -> Meta:
    return Meta(
        data_date=store.data_date(),
        sources=store.sources(),
        rules_version=RULES_VERSION,
    )


# ---------- Consumption and safety stock ----------
def _avg_daily_consumption(store_id: str, part_id: str, reference: date) -> float:
    """Mean daily outbound quantity over the rolling consumption window."""
    start = store.window_start(reference, CONSUMPTION_WINDOW_DAYS)
    movements = store.outbound_movements().get((store_id, part_id), [])
    total = sum(
        mv.quantity
        for mv in movements
        if mv.movement_date is not None and start < mv.movement_date <= reference
    )
    return total / float(CONSUMPTION_WINDOW_DAYS)


def _safety_stock(store_id: str, part_id: str, reference: date, lead_days: float) -> tuple[float, float]:
    """Brief formula, applied as-is with no floor: avg_daily * delivery_days * 1.5."""
    avg = _avg_daily_consumption(store_id, part_id, reference)
    return avg * lead_days * SECURITY_COEFFICIENT, avg


# ---------- Level 1: local stock ----------
def _level1(
    store_id: str,
    part_id: str,
    quantity: int,
    stocks: dict[tuple[str, str], store.StockRow],
) -> Level1Local:
    order = store.evaluation_order(part_id)
    exact_row = stocks.get((store_id, part_id))
    exact_available = exact_row.available_stock if exact_row else 0.0

    evaluated: list[EvaluatedEquivalent] = []
    covered = 0.0
    remaining = float(quantity)
    for member in order:
        row = stocks.get((store_id, member.part_id))
        available = row.available_stock if row else 0.0
        evaluated.append(
            EvaluatedEquivalent(
                part_id=member.part_id,
                manufacturer_type=member.manufacturer_type,
                available_stock=_ratio(available),
            )
        )
        take = min(available, remaining)
        if take > 0:
            covered += take
            remaining -= take

    if covered >= quantity:
        status = "covered"
    elif covered > 0:
        status = "partial"
    else:
        status = "insufficient"

    return Level1Local(
        status=status,
        requested_quantity=float(quantity),
        exact_available_stock=_ratio(exact_available),
        evaluated_equivalents=evaluated,
        covered_quantity=_ratio(covered),
        calculation=CalculationDetail(
            formula="available_stock = physical_stock - reserved_stock",
            inputs={
                "store_id": store_id,
                "part_id": part_id,
                "physical_stock": exact_row.physical_stock if exact_row else 0.0,
                "reserved_stock": exact_row.reserved_stock if exact_row else 0.0,
            },
            result=_ratio(exact_available),
        ),
    )


# ---------- Level 2: pooling between stores ----------
def _level2(
    requesting_store_id: str,
    part_id: str,
    remaining: float,
    reference: date,
    stocks: dict[tuple[str, str], store.StockRow],
    store_rows: dict[str, store.StoreRow],
    lead_times: dict[str, float],
    hide_donor_stock: bool,
) -> tuple[Level2Pooling, list[TransferCandidate]]:
    if remaining <= 0:
        return (
            Level2Pooling(status="not_evaluated", covered_quantity=0.0, candidates=[]),
            [],
        )

    group_part_ids = [row.part_id for row in store.evaluation_order(part_id)]
    ranked: list[TransferCandidate] = []
    rejected = 0
    total_transferable = 0.0

    for (donor_id, donor_part), row in sorted(stocks.items()):
        if donor_id == requesting_store_id or donor_part not in group_part_ids:
            continue
        available = row.available_stock
        lead_days = lead_times.get(donor_part, 0.0)
        safety, avg = _safety_stock(donor_id, donor_part, reference, lead_days)
        floor = max(safety, row.min_threshold)
        transferable = max(0.0, available - floor)
        if transferable <= 0:
            rejected += 1
            continue
        total_transferable += transferable
        donor_store = store_rows.get(donor_id)
        transfer_days = donor_store.internal_transfer_days if donor_store else 0.0
        shipping = donor_store.estimated_shipping_cost if donor_store else 0.0
        manufacturer_type = next(
            (
                eq.manufacturer_type
                for eq in store.evaluation_order(donor_part)
                if eq.part_id == donor_part
            ),
            None,
        )
        ranked.append(
            TransferCandidate(
                store_id=donor_id,
                part_id=donor_part,
                manufacturer_type=manufacturer_type,
                available_stock=None if hide_donor_stock else _ratio(available),
                safety_stock=None if hide_donor_stock else _ratio(safety),
                transferable_quantity=_ratio(transferable),
                proposed_quantity=0.0,
                donor_stockout_risk=False,
                transfer_days=_ratio(transfer_days),
                shipping_cost=_money(shipping),
                total_transfer_cost=_money(shipping),
                calculation=CalculationDetail(
                    formula="transferable_quantity = max(0, available_stock - max(safety_stock, min_threshold))",
                    inputs={
                        "available_stock": _ratio(available),
                        "safety_stock": _ratio(safety),
                        "avg_daily_consumption": _ratio(avg),
                        "delivery_days": _ratio(lead_days),
                        "min_threshold": _ratio(row.min_threshold),
                        "consumption_window_days": CONSUMPTION_WINDOW_DAYS,
                    },
                    result=_ratio(transferable),
                ),
            )
        )

    ranked.sort(key=lambda c: (c.shipping_cost, c.transfer_days, c.store_id, c.part_id))

    covered = 0.0
    left = remaining
    candidates: list[TransferCandidate] = []
    for candidate in ranked:
        take = min(candidate.transferable_quantity, left)
        candidates.append(candidate.model_copy(update={"proposed_quantity": _ratio(take)}))
        if take > 0:
            covered += take
            left -= take
        if left <= 0:
            break

    if covered >= remaining:
        status = "covered"
    elif candidates:
        status = "partial"
    else:
        status = "no_candidate"

    level = Level2Pooling(
        status=status,
        covered_quantity=_ratio(covered),
        candidates=candidates,
        calculation=CalculationDetail(
            formula="transferable_quantity = max(0, available_stock - max(safety_stock, min_threshold))",
            inputs={
                "donor_pairs_evaluated": len(
                    [
                        k
                        for k in stocks
                        if k[0] != requesting_store_id and k[1] in group_part_ids
                    ]
                ),
                "rejected_by_threshold": rejected,
                "consumption_window_days": CONSUMPTION_WINDOW_DAYS,
            },
            result=_ratio(total_transferable),
        ),
    )
    return level, candidates


# ---------- Level 3: suppliers ----------
def _level3(
    part_id: str,
    remaining: float,
    catalog: dict[str, list[store.CatalogRow]],
) -> Level3Suppliers:
    group_part_ids = [row.part_id for row in store.evaluation_order(part_id)]
    offers_rows: list[store.CatalogRow] = []
    for member in group_part_ids:
        offers_rows.extend(catalog.get(member, []))

    if not offers_rows:
        return Level3Suppliers(status="no_offers", offers=[])

    weights = ScoreWeights(**SCORE_WEIGHTS)
    priced: list[tuple[store.CatalogRow, float, float, float]] = []
    for row in offers_rows:
        ordered = max(remaining, row.min_order_quantity)
        total = row.unit_price_excl_tax * ordered
        priced.append((row, ordered, total, row.availability_score))

    prices = [total for _, _, total, _ in priced]
    leads = [row.delivery_days for row, _, _, _ in priced]
    min_price, max_price = min(prices), max(prices)
    min_lead, max_lead = min(leads), max(leads)

    def _minmax(value: float, low: float, high: float) -> float:
        if high == low:
            return 100.0
        return 100.0 * (high - value) / (high - low)

    scored: list[SupplierOffer] = []
    for row, ordered, total, availability_score in priced:
        price_score = _minmax(total, min_price, max_price)
        lead_score = _minmax(row.delivery_days, min_lead, max_lead)
        score = (
            weights.price * price_score
            + weights.lead_time * lead_score
            + weights.availability * availability_score
        )
        manufacturer_type = next(
            (
                eq.manufacturer_type
                for eq in store.evaluation_order(row.part_id)
                if eq.part_id == row.part_id
            ),
            None,
        )
        scored.append(
            SupplierOffer(
                rank=0,
                supplier_id=row.supplier_id,
                part_id=row.part_id,
                manufacturer_type=manufacturer_type,
                unit_price_excl_tax=_money(row.unit_price_excl_tax),
                min_order_quantity=_ratio(row.min_order_quantity),
                ordered_quantity=_ratio(ordered),
                total_price_excl_tax=_money(total),
                delivery_days=_ratio(row.delivery_days),
                immediately_available=row.immediately_available,
                score=_score(score),
            )
        )

    scored.sort(key=lambda o: (-o.score, o.total_price_excl_tax, o.supplier_id, o.part_id))
    offers = [offer.model_copy(update={"rank": index + 1}) for index, offer in enumerate(scored)]

    return Level3Suppliers(
        status="evaluated",
        weights=weights,
        offers=offers,
        calculation=CalculationDetail(
            formula="score = 0.6 * price_score + 0.3 * lead_time_score + 0.1 * availability_score",
            inputs={
                "min_total_price_excl_tax": _money(min_price),
                "max_total_price_excl_tax": _money(max_price),
                "min_delivery_days": _ratio(min_lead),
                "max_delivery_days": _ratio(max_lead),
                "availability_scale": {"EN_STOCK": 100, "STOCK_FAIBLE": 50, "SUR_COMMANDE": 0},
                "offers_evaluated": len(scored),
            },
            result=_ratio(float(len(scored))),
        ),
    )


# ---------- Recommendation ----------
def _fmt_money(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _fmt_num(value: float) -> str:
    return f"{value:g}"


def _fmt_days(value: float) -> str:
    return f"{value:g} jour" + ("" if value == 1 else "s")


def _comparison(
    candidate: TransferCandidate,
    offer: SupplierOffer,
) -> TransferVsPurchase:
    savings = offer.total_price_excl_tax - candidate.total_transfer_cost
    lead_gain = offer.delivery_days - candidate.transfer_days
    return TransferVsPurchase(
        reference_supplier_id=offer.supplier_id,
        transfer_cost_excl_tax=_money(candidate.total_transfer_cost),
        purchase_cost_excl_tax=_money(offer.total_price_excl_tax),
        savings_excl_tax=_money(savings),
        transfer_days=_ratio(candidate.transfer_days),
        purchase_lead_days=_ratio(offer.delivery_days),
        lead_time_gain_days=_ratio(lead_gain),
        calculation=CalculationDetail(
            formula="savings = purchase_cost - transfer_cost ; lead_time_gain = purchase_lead_days - transfer_days",
            inputs={
                "purchase_cost_excl_tax": _money(offer.total_price_excl_tax),
                "transfer_cost_excl_tax": _money(candidate.total_transfer_cost),
                "purchase_lead_days": _ratio(offer.delivery_days),
                "transfer_days": _ratio(candidate.transfer_days),
            },
            result={"savings_excl_tax": _money(savings), "lead_time_gain_days": _ratio(lead_gain)},
        ),
    )


def _recommendation(
    level1: Level1Local,
    level2: Level2Pooling,
    candidates: list[TransferCandidate],
    level3: Level3Suppliers,
    requesting_store_id: str,
) -> Recommendation:
    if level1.status == "covered":
        winner_part = next(
            (
                item.part_id
                for item in level1.evaluated_equivalents
                if item.available_stock > 0
            ),
            None,
        )
        rationale = (
            f"{requesting_store_id} dispose de {_fmt_num(level1.covered_quantity)} unités "
            f"en stock local, la demande de {_fmt_num(level1.requested_quantity)} est couverte."
        )
        return Recommendation(
            option=RecommendationOption.LOCAL_STOCK,
            source_id=requesting_store_id,
            part_id=winner_part,
            quantity=level1.covered_quantity,
            total_cost_excl_tax=0.0,
            rationale=rationale,
        )

    best_offer = level3.offers[0] if level3.offers else None
    best_transfer = next((c for c in candidates if c.proposed_quantity > 0), None)

    if best_transfer is None and best_offer is None:
        return Recommendation(
            option=RecommendationOption.NONE,
            rationale=(
                "Ni le stock local, ni les autres magasins, ni le catalogue fournisseur "
                "ne peuvent couvrir la demande."
            ),
        )

    if best_transfer is None:
        rationale = (
            f"Aucun magasin ne peut céder ; commande de {_fmt_num(best_offer.ordered_quantity)} "
            f"unités chez {best_offer.supplier_id} pour "
            f"{_fmt_money(best_offer.total_price_excl_tax)} EUR, livraison en "
            f"{_fmt_days(best_offer.delivery_days)}."
        )
        return Recommendation(
            option=RecommendationOption.SUPPLIER_ORDER,
            source_id=best_offer.supplier_id,
            part_id=best_offer.part_id,
            quantity=best_offer.ordered_quantity,
            total_cost_excl_tax=best_offer.total_price_excl_tax,
            rationale=rationale,
        )

    if best_offer is None:
        rationale = (
            f"{best_transfer.store_id} cède {_fmt_num(best_transfer.proposed_quantity)} unités "
            f"sans passer sous son seuil ; transfert à "
            f"{_fmt_money(best_transfer.total_transfer_cost)} EUR en "
            f"{_fmt_days(best_transfer.transfer_days)}."
        )
        return Recommendation(
            option=RecommendationOption.TRANSFER,
            source_id=best_transfer.store_id,
            part_id=best_transfer.part_id,
            quantity=best_transfer.proposed_quantity,
            total_cost_excl_tax=best_transfer.total_transfer_cost,
            rationale=rationale,
        )

    comparison = _comparison(best_transfer, best_offer)
    savings = comparison.savings_excl_tax
    lead_gain = comparison.lead_time_gain_days

    if savings >= 0 and lead_gain >= 0:
        transfer_wins = True
    elif savings < 0 and lead_gain < 0:
        transfer_wins = False
    else:
        # Axes in conflict: full cost = option cost + days * lambda.
        full_cost_gap = savings + lead_gain * TIME_VALUE_PER_DAY_EUR
        transfer_wins = full_cost_gap > 0

    if transfer_wins:
        rationale = (
            f"{best_transfer.store_id} cède {_fmt_num(best_transfer.proposed_quantity)} unités "
            f"sans passer sous son seuil ; transfert à "
            f"{_fmt_money(best_transfer.total_transfer_cost)} EUR en "
            f"{_fmt_days(best_transfer.transfer_days)} contre "
            f"{_fmt_money(best_offer.total_price_excl_tax)} EUR en "
            f"{_fmt_days(best_offer.delivery_days)} chez {best_offer.supplier_id}."
        )
        return Recommendation(
            option=RecommendationOption.TRANSFER,
            source_id=best_transfer.store_id,
            part_id=best_transfer.part_id,
            quantity=best_transfer.proposed_quantity,
            total_cost_excl_tax=best_transfer.total_transfer_cost,
            comparison=comparison,
            rationale=rationale,
        )

    rationale = (
        f"Commande de {_fmt_num(best_offer.ordered_quantity)} unités chez "
        f"{best_offer.supplier_id} pour {_fmt_money(best_offer.total_price_excl_tax)} EUR, "
        f"livraison en {_fmt_days(best_offer.delivery_days)} ; le transfert depuis "
        f"{best_transfer.store_id} coûterait {_fmt_money(best_transfer.total_transfer_cost)} EUR "
        f"en {_fmt_days(best_transfer.transfer_days)}."
    )
    return Recommendation(
        option=RecommendationOption.SUPPLIER_ORDER,
        source_id=best_offer.supplier_id,
        part_id=best_offer.part_id,
        quantity=best_offer.ordered_quantity,
        total_cost_excl_tax=best_offer.total_price_excl_tax,
        comparison=comparison,
        rationale=rationale,
    )


# ---------- Entry point ----------
def validate_inputs(user: User, body: CascadeRequest) -> None:
    """Checks run before any computation, in the order of the spec."""
    from ..deps import enforce_store_scope

    enforce_store_scope(user, body.store_id)
    store_rows = store.stores_index()
    if body.store_id not in store_rows:
        raise ApiError(404, "store_not_found", "Magasin inconnu.", {"store_id": body.store_id})
    if body.part_id not in store.known_part_ids():
        raise ApiError(404, "part_not_found", "Pièce inconnue.", {"part_id": body.part_id})


def run_cascade(user: User, body: CascadeRequest) -> DecisionTrace:
    """Run the three levels, persist the trace and return it."""
    validate_inputs(user, body)

    reference = store.data_date()
    stocks = store.stock_pairs()
    store_rows = store.stores_index()
    lead_times = store.shortest_delivery_days()
    catalog = store.catalog_by_part()
    hide_donor_stock = user.role is Role.STORE_MANAGER

    level1 = _level1(body.store_id, body.part_id, body.quantity, stocks)
    remaining_after_1 = float(body.quantity) - level1.covered_quantity

    level2, candidates = _level2(
        body.store_id,
        body.part_id,
        remaining_after_1,
        reference,
        stocks,
        store_rows,
        lead_times,
        hide_donor_stock,
    )
    # Level 3 is always evaluated on the residual left by level 1: its best
    # offer is the purchase reference used to compare a transfer to a new buy,
    # even when level 2 has already covered the need.
    remaining_for_level3 = max(0.0, remaining_after_1)

    level3 = _level3(body.part_id, remaining_for_level3, catalog)

    if level1.status == "covered":
        level_reached = 1
    elif level2.status == "covered":
        level_reached = 2
    else:
        level_reached = 3

    recommendation = _recommendation(
        level1, level2, candidates, level3, body.store_id
    )

    levels = [level1, level2]
    # Level 3 is always computed: it is the purchase reference for the transfer.
    levels.append(level3)

    trace = DecisionTrace(
        trace_id=f"tr_{uuid.uuid4().hex[:12]}",
        meta=_meta(),
        request=CascadeRequestData(
            store_id=body.store_id,
            part_id=body.part_id,
            quantity=body.quantity,
        ),
        level_reached=level_reached,
        levels=levels,
        recommendation=recommendation,
        created_at=datetime.now(timezone.utc),
        created_by=user.id,
    )
    save_trace(trace)
    return trace


# ---------- Trace store (in-memory until PostgreSQL is wired) ----------
_TRACES: dict[str, DecisionTrace] = {}
_TRACES_LOCK = threading.Lock()


def save_trace(trace: DecisionTrace) -> None:
    with _TRACES_LOCK:
        _TRACES[trace.trace_id] = trace


def load_trace(trace_id: str) -> DecisionTrace | None:
    with _TRACES_LOCK:
        return _TRACES.get(trace_id)


def clear_traces() -> None:
    with _TRACES_LOCK:
        _TRACES.clear()
