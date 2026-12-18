"""Part lookup: search, part sheet, equivalence group.

Everything is read from PostgreSQL through `db_store`; no value is
inferred from a label comparison. Descriptions come from the stock table
(the only table that carries them); a part absent from it borrows its group
designation and says so explicitly.
"""
from __future__ import annotations

from functools import lru_cache

from ..config import RULES_VERSION
from ..errors import ApiError
from ..persistence import db_store as store
from .libelles import correspond, harmoniser
from ..schemas.models import (
    Category,
    Equivalents,
    ManufacturerType,
    Meta,
    Pagination,
    PartDetail,
    PartSearchResponse,
    PartSummary,
    StoreStock,
)


@lru_cache(maxsize=None)
def _label_key(description: str) -> str:
    """Comparison key of a designation (see `libelles.py`): abbreviations
    expanded, typos fixed, accents and stop words removed."""
    return harmoniser(description).cle


class PartNotFound(Exception):
    """Raised when a `part_id` is absent from every referential."""


def meta() -> Meta:
    return Meta(
        data_date=store.data_date(),
        sources=store.sources(),
        rules_version=RULES_VERSION,
    )


def _category_from_vehicles(vehicle_ids: list[str]) -> Category | None:
    """Category read from the vehicle prefix (`VEH_AUTO_*`, `VEH_MOTO_*`)."""
    if not vehicle_ids:
        return None
    kinds = {v.split("_")[1] for v in vehicle_ids if v.startswith("VEH_") and "_" in v}
    if kinds == {"AUTO"}:
        return Category.AUTO
    if kinds == {"MOTO"}:
        return Category.MOTO
    return None


def _catalog() -> tuple[
    dict[str, tuple[str, str | None]],
    dict[str, list[store.EquivalenceRow]],
    dict[str, store.EquivalenceRow],
    dict[str, list[store.StockRow]],
]:
    descriptions = store.parts_descriptions()
    by_equivalence: dict[str, list[store.EquivalenceRow]] = {}
    by_part: dict[str, store.EquivalenceRow] = {}
    for row in store.load_equivalences():
        by_part[row.part_id] = row
        if row.equivalence_id:
            by_equivalence.setdefault(row.equivalence_id, []).append(row)
    stocks_by_part: dict[str, list[store.StockRow]] = {}
    for row in store.load_stocks():
        stocks_by_part.setdefault(row.part_id, []).append(row)
    return descriptions, by_equivalence, by_part, stocks_by_part


def _description(part_id: str, descriptions: dict[str, tuple[str, str | None]],
                 group_rows: list[store.EquivalenceRow], own: store.EquivalenceRow | None) -> str:
    """Own designation; otherwise the group's harmonised designation.

    `stocks_magasins.csv` is the only file carrying designations and it lists
    only stocked references: a counterpart absent from it borrows the group's
    label rather than an invented one. The `equivalence_id` field says so.
    """
    if part_id in descriptions:
        return descriptions[part_id][0]
    for member in group_rows:
        if member.part_id != part_id and member.part_id in descriptions:
            return descriptions[member.part_id][0]
    return ""


def _category(part_id: str, descriptions: dict[str, tuple[str, str | None]],
              own: store.EquivalenceRow | None) -> Category | None:
    if part_id in descriptions and descriptions[part_id][1]:
        return Category(descriptions[part_id][1])
    if own is not None:
        return _category_from_vehicles(own.compatible_vehicle_ids)
    return None


def _summary(
    part_id: str,
    descriptions: dict[str, tuple[str, str | None]],
    by_equivalence: dict[str, list[store.EquivalenceRow]],
    by_part: dict[str, store.EquivalenceRow],
    stocks: dict[str, list[store.StockRow]],
    store_id: str | None,
) -> PartSummary:
    own = by_part.get(part_id)
    group = by_equivalence.get(own.equivalence_id, []) if own else []
    available: float | None = None
    if store_id is not None:
        rows = [row for row in stocks.get(part_id, []) if row.store_id == store_id]
        available = rows[0].available_stock if rows else 0.0
    return PartSummary(
        part_id=part_id,
        description=_description(part_id, descriptions, group, own),
        category=_category(part_id, descriptions, own),
        equivalence_id=own.equivalence_id if own else "",
        manufacturer_anon=own.manufacturer_anon if own else None,
        manufacturer_type=own.manufacturer_type if own else None,
        available_stock=round(available, 4) if available is not None else None,
    )


def known_parts() -> list[str]:
    """Every part id seen in the equivalences file or in the stock file."""
    return sorted(store.known_part_ids())


def search(
    text: str | None,
    category: Category | None,
    vehicle_id: str | None,
    manufacturer: str | None,
    store_id: str | None,
    page: int,
    page_size: int,
) -> PartSearchResponse:
    """Filter the referentials, then paginate (1-based pages)."""
    descriptions, by_equivalence, by_part, stocks = _catalog()
    needle = text.strip().lower() if text else ""

    matched: list[str] = []
    for part_id in known_parts():
        own = by_part.get(part_id)
        group = by_equivalence.get(own.equivalence_id, []) if own else []
        description = _description(part_id, descriptions, group, own)

        if category is not None:
            if _category(part_id, descriptions, own) is not category:
                continue
        if vehicle_id and (own is None or vehicle_id not in own.compatible_vehicle_ids):
            continue
        if manufacturer:
            wanted = manufacturer.strip().lower()
            if own is None or (own.manufacturer_anon or "").lower() != wanted:
                continue
        if needle:
            haystacks = [part_id.lower(), description.lower()]
            if own is not None:
                haystacks.extend(v.lower() for v in own.compatible_vehicle_ids)
            # Exact substring first, then the harmonised label: « plaq av » finds
            # « PLAQUETTE FREIN AV … » and « PLAQUETTE DE FREIN AVANT … ».
            if not any(needle in h for h in haystacks) and not (
                description and correspond(text, _label_key(description))
            ):
                continue
        matched.append(part_id)

    total = len(matched)
    start = (page - 1) * page_size
    window = matched[start : start + page_size]
    return PartSearchResponse(
        meta=meta(),
        items=[
            _summary(part_id, descriptions, by_equivalence, by_part, stocks, store_id)
            for part_id in window
        ],
        pagination=Pagination(page=page, page_size=page_size, total=total),
    )


def get_part(part_id: str, store_id: str | None) -> PartDetail:
    """Part sheet: designation, manufacturer, vehicles, stock of the store."""
    if part_id not in store.known_part_ids():
        raise ApiError(404, "part_not_found", "Pièce inconnue.", {"part_id": part_id})
    descriptions, by_equivalence, by_part, stocks = _catalog()
    own = by_part.get(part_id)
    summary = _summary(part_id, descriptions, by_equivalence, by_part, stocks, store_id)

    row = None
    if store_id is not None:
        in_store = [r for r in stocks.get(part_id, []) if r.store_id == store_id]
        row = in_store[0] if in_store else None

    return PartDetail(
        **summary.model_dump(),
        meta=meta(),
        compatible_vehicle_ids=own.compatible_vehicle_ids if own else [],
        stock=(
            StoreStock(
                store_id=row.store_id,
                physical_stock=row.physical_stock,
                reserved_stock=row.reserved_stock,
                available_stock=round(row.available_stock, 4),
                min_threshold=row.min_threshold,
                weighted_avg_cost_eur=row.weighted_avg_cost_eur,
            )
            if row is not None
            else None
        ),
    )


def equivalents(part_id: str) -> Equivalents:
    """Group of the part: OEM first, then aftermarket, each by part_id."""
    if part_id not in store.known_part_ids():
        raise ApiError(404, "part_not_found", "Pièce inconnue.", {"part_id": part_id})
    descriptions, by_equivalence, by_part, stocks = _catalog()
    own = by_part.get(part_id)
    equivalence_id = own.equivalence_id if own else ""

    if equivalence_id:
        members = by_equivalence.get(equivalence_id, [])
    else:
        members = []
    ordered = sorted(
        members,
        key=lambda row: (
            0 if row.manufacturer_type is ManufacturerType.OEM else 1,
            row.part_id,
        ),
    )
    if not ordered:
        ordered = [
            store.EquivalenceRow(
                part_id=part_id,
                equivalence_id="",
                manufacturer_anon=None,
                manufacturer_type=None,
            )
        ]

    return Equivalents(
        meta=meta(),
        equivalence_id=equivalence_id,
        parts=[
            _summary(row.part_id, descriptions, by_equivalence, by_part, stocks, None)
            for row in ordered
        ],
    )
