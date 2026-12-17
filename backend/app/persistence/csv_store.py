"""Typed CSV reading layer.

The five hackathon CSV files keep their French headers; the rest of the code
only ever sees English attributes. This is the single place where French column
names are read. Row lists are sorted by natural keys before being consumed:
determinism is a contract requirement (same inputs, same rules_version, same
output).

Table/column mapping (source of truth: database structure doc):
  Magasin        -> referentiel_magasins.csv
  Pieces         -> referentiel_equivalences.csv
  Stock_mag      -> stocks_magasins.csv
  Mouvement_stock-> mouvements_stocks.csv
  Catalogue      -> catalogue_fournisseurs.csv
  Fournisseur    -> derived from catalogue ids
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from ..schemas.models import ManufacturerType


def data_dir() -> Path:
    configured = os.getenv("DATA_DIR", "data")
    candidate = Path(configured)
    if candidate.is_dir():
        return candidate
    sibling = Path(__file__).resolve().parents[3] / "data"
    return sibling if sibling.is_dir() else candidate


def _rows(filename: str) -> list[dict[str, str]]:
    path = data_dir() / filename
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=";"))


def _num(raw: str | None, default: float = 0.0) -> float:
    if raw is None or raw.strip() == "":
        return default
    return float(raw)


def _day(raw: str | None) -> date | None:
    if raw is None or raw.strip() == "":
        return None
    return date.fromisoformat(raw.strip())


# CSV speaks EQUIPEMENTIER, contract knows OEM / AFTERMARKET only.
_MANUFACTURER = {"OEM": ManufacturerType.OEM, "EQUIPEMENTIER": ManufacturerType.AFTERMARKET}
_AVAILABILITY_SCORE = {"EN_STOCK": 100.0, "STOCK_FAIBLE": 50.0, "SUR_COMMANDE": 0.0}

SOURCES = (
    "stocks_magasins.csv",
    "mouvements_stocks.csv",
    "referentiel_equivalences.csv",
    "referentiel_magasins.csv",
    "catalogue_fournisseurs.csv",
)


# ---------- Row records ----------
@dataclass(frozen=True)
class StockRow:
    """Stock_mag row."""

    store_id: str
    part_id: str
    description: str
    category: str | None
    physical_stock: float
    reserved_stock: float
    min_threshold: float
    weighted_avg_cost_eur: float
    extraction_date: date | None

    @property
    def available_stock(self) -> float:
        return self.physical_stock - self.reserved_stock


@dataclass(frozen=True)
class MovementRow:
    """Mouvement_stock row."""

    movement_id: str
    store_id: str
    part_id: str
    movement_type: str
    quantity: float
    movement_date: date | None


@dataclass(frozen=True)
class EquivalenceRow:
    """Pieces row."""

    part_id: str
    equivalence_id: str
    manufacturer_anon: str | None
    manufacturer_type: ManufacturerType | None
    compatible_vehicle_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class StoreRow:
    """Magasin row."""

    store_id: str
    zone_anon: str | None
    internal_transfer_days: float
    estimated_shipping_cost: float


@dataclass(frozen=True)
class CatalogRow:
    """Catalogue row."""

    supplier_id: str
    part_id: str
    unit_price_excl_tax: float
    delivery_days: float
    min_order_quantity: float
    availability: str

    @property
    def availability_score(self) -> float:
        return _AVAILABILITY_SCORE.get(self.availability, 0.0)

    @property
    def immediately_available(self) -> bool:
        return self.availability == "EN_STOCK"


# ---------- Loaders (cached per data directory) ----------
@lru_cache(maxsize=8)
def _stocks(path: str) -> tuple[StockRow, ...]:
    return tuple(sorted((
        StockRow(
            store_id=r["id_magasin"],
            part_id=r["id_piece"],
            description=r.get("designation") or "",
            category=r.get("categorie") or None,
            physical_stock=_num(r.get("stock_physique")),
            reserved_stock=_num(r.get("stock_reserve")),
            min_threshold=_num(r.get("seuil_min")),
            weighted_avg_cost_eur=_num(r.get("pmp_euro")),
            extraction_date=_day(r.get("date_extraction")),
        )
        for r in _rows("stocks_magasins.csv")
    ), key=lambda x: (x.store_id, x.part_id)))


@lru_cache(maxsize=8)
def _movements(path: str) -> tuple[MovementRow, ...]:
    return tuple(sorted((
        MovementRow(
            movement_id=r.get("id_mouvement") or "",
            store_id=r["id_magasin"],
            part_id=r["id_piece"],
            movement_type=(r.get("type_mvt") or "").upper(),
            quantity=_num(r.get("quantite")),
            movement_date=_day(r.get("date_mvt")),
        )
        for r in _rows("mouvements_stocks.csv")
    ), key=lambda x: (x.movement_date or date.min, x.movement_id, x.store_id, x.part_id)))


@lru_cache(maxsize=8)
def _equivalences(path: str) -> tuple[EquivalenceRow, ...]:
    return tuple(sorted((
        EquivalenceRow(
            part_id=r["id_piece"],
            equivalence_id=r.get("id_equivalence") or "",
            manufacturer_anon=r.get("fabricant_anon") or None,
            manufacturer_type=_MANUFACTURER.get((r.get("type_fabricant") or "").upper()),
            compatible_vehicle_ids=[
                v for v in (r.get("ids_vehicules_compatibles") or "").split("|") if v
            ],
        )
        for r in _rows("referentiel_equivalences.csv")
    ), key=lambda x: (x.equivalence_id, x.part_id)))


@lru_cache(maxsize=8)
def _stores(path: str) -> tuple[StoreRow, ...]:
    return tuple(sorted((
        StoreRow(
            store_id=r["id_magasin"],
            zone_anon=r.get("zone_anon") or None,
            internal_transfer_days=_num(r.get("delai_transfert_interne_jours")),
            estimated_shipping_cost=_num(r.get("cout_expedition_estime")),
        )
        for r in _rows("referentiel_magasins.csv")
    ), key=lambda x: x.store_id))


@lru_cache(maxsize=8)
def _catalog(path: str) -> tuple[CatalogRow, ...]:
    return tuple(sorted((
        CatalogRow(
            supplier_id=r["id_fournisseur"],
            part_id=r["id_piece"],
            unit_price_excl_tax=_num(r.get("prix_unitaire_ht")),
            delivery_days=_num(r.get("delai_livraison_jours")),
            min_order_quantity=_num(r.get("quantite_min_commande"), 1.0),
            availability=(r.get("disponibilite") or "").upper(),
        )
        for r in _rows("catalogue_fournisseurs.csv")
    ), key=lambda x: (x.supplier_id, x.part_id)))


def clear_cache() -> None:
    for loader in (_stocks, _movements, _equivalences, _stores, _catalog):
        loader.cache_clear()


# ---------- Typed views ----------
def load_stocks() -> tuple[StockRow, ...]:
    return _stocks(str(data_dir()))


def load_movements() -> tuple[MovementRow, ...]:
    return _movements(str(data_dir()))


def load_equivalences() -> tuple[EquivalenceRow, ...]:
    return _equivalences(str(data_dir()))


def load_stores() -> tuple[StoreRow, ...]:
    return _stores(str(data_dir()))


def load_catalog() -> tuple[CatalogRow, ...]:
    return _catalog(str(data_dir()))


def sources() -> list[str]:
    """CSV files actually present and read, in fixed order (meta.sources)."""
    directory = data_dir()
    return [name for name in SOURCES if (directory / name).is_file()]


# ---------- Derived indexes ----------
def data_date() -> date:
    dates = {row.extraction_date for row in load_stocks() if row.extraction_date}
    return max(dates) if dates else date.today()


def stores_index() -> dict[str, StoreRow]:
    return {row.store_id: row for row in load_stores()}


def stock_pairs() -> dict[tuple[str, str], StockRow]:
    return {(row.store_id, row.part_id): row for row in load_stocks()}


def known_part_ids() -> set[str]:
    return {row.part_id for row in load_equivalences()} | {row.part_id for row in load_stocks()}


def part_manufacturer_types() -> dict[str, ManufacturerType | None]:
    return {row.part_id: row.manufacturer_type for row in load_equivalences()}


def equivalence_group(part_id: str) -> list[EquivalenceRow]:
    """Group of `part_id`: OEM first, then equipment makers, each by part_id."""
    anchor = next((row for row in load_equivalences() if row.part_id == part_id), None)
    if anchor is None or not anchor.equivalence_id:
        return [
            EquivalenceRow(
                part_id=part_id,
                equivalence_id="",
                manufacturer_anon=None,
                manufacturer_type=None,
            )
        ]
    members = [row for row in load_equivalences() if row.equivalence_id == anchor.equivalence_id]
    members.sort(
        key=lambda row: (0 if row.manufacturer_type is ManufacturerType.OEM else 1, row.part_id)
    )
    return members


def evaluation_order(part_id: str) -> list[EquivalenceRow]:
    """Exact part first, then the rest of its group in OEM-then-aftermarket order."""
    group = equivalence_group(part_id)
    exact = [row for row in group if row.part_id == part_id]
    if not exact:
        exact = [
            EquivalenceRow(
                part_id=part_id,
                equivalence_id=group[0].equivalence_id if group else "",
                manufacturer_anon=None,
                manufacturer_type=None,
            )
        ]
    return exact + [row for row in group if row.part_id != part_id]


def catalog_by_part() -> dict[str, list[CatalogRow]]:
    grouped: dict[str, list[CatalogRow]] = {}
    for row in load_catalog():
        grouped.setdefault(row.part_id, []).append(row)
    for offers in grouped.values():
        offers.sort(key=lambda offer: (offer.supplier_id, offer.part_id))
    return grouped


def shortest_delivery_days() -> dict[str, float]:
    """Shortest supplier lead time per part: donor replenishment delay."""
    shortest: dict[str, float] = {}
    for row in load_catalog():
        current = shortest.get(row.part_id)
        if current is None or row.delivery_days < current:
            shortest[row.part_id] = row.delivery_days
    return shortest


def outbound_movements() -> dict[tuple[str, str], list[MovementRow]]:
    grouped: dict[tuple[str, str], list[MovementRow]] = {}
    for row in load_movements():
        if row.movement_type != "SORTIE":
            continue
        grouped.setdefault((row.store_id, row.part_id), []).append(row)
    for entries in grouped.values():
        entries.sort(key=lambda mv: (mv.movement_date or date.min, mv.movement_id))
    return grouped


def category_pairs() -> dict[tuple[str, str], str]:
    """Category per (store, part), read from `stocks_magasins.csv` only.

    The movements file carries no category: a pair absent from the stock file
    has no resolvable category and is excluded by a category filter.
    """
    return {
        (row.store_id, row.part_id): row.category
        for row in load_stocks()
        if row.category
    }


def movement_part_ids() -> set[str]:
    """Every part id seen in the movements file (stocked or not)."""
    return {row.part_id for row in load_movements()}


def month_key(day: date) -> str:
    """Calendar month of a date, `AAAA-MM`."""
    return f"{day.year:04d}-{day.month:02d}"


def outbound_months() -> dict[tuple[str, str], dict[str, list[float]]]:
    """Outbound movements grouped per (store, part) then per calendar month.

    Each month keeps the list of movement quantities (not their sum) because
    the forecast engine caps EVERY movement before aggregating it. ENTRÉE
    movements are excluded: they measure replenishment, not demand.
    """
    grouped: dict[tuple[str, str], dict[str, list[float]]] = {}
    for row in load_movements():
        if row.movement_type != "SORTIE" or row.movement_date is None:
            continue
        per_month = grouped.setdefault((row.store_id, row.part_id), {})
        per_month.setdefault(month_key(row.movement_date), []).append(row.quantity)
    return grouped


def percentile(values: list[float], ratio: float) -> float:
    """Linear-interpolation percentile of a non-empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * ratio
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    fraction = position - low
    return ordered[low] + (ordered[high] - ordered[low]) * fraction


def outbound_cap(percentile_ratio: float) -> float:
    """Cap threshold applied to each outbound movement (recomputed, never hardcoded)."""
    quantities = [
        row.quantity
        for row in load_movements()
        if row.movement_type == "SORTIE" and row.movement_date is not None
    ]
    return percentile(quantities, percentile_ratio)


def window_start(reference: date, days: int) -> date:
    """First day of a rolling window of `days` days ending on `reference`."""
    return reference - timedelta(days=days)


def part_description(part_id: str) -> tuple[str, str | None]:
    for row in load_stocks():
        if row.part_id == part_id:
            return row.description, row.category
    return "", None


def parts_descriptions() -> dict[str, tuple[str, str | None]]:
    """Description and category per part, from the stock file (one row per part)."""
    descriptions: dict[str, tuple[str, str | None]] = {}
    for row in load_stocks():
        descriptions.setdefault(row.part_id, (row.description, row.category))
    return descriptions


def freshness() -> list[tuple[str, date]]:
    """Extraction date of each source file, in `SOURCES` order.

    Only `stocks_magasins.csv` carries `date_extraction`; the movement file
    carries the date of its last movement; the three reference files have no
    date column and share the stock extraction date (same delivery batch).
    """
    reference = data_date()
    dates: dict[str, date] = {}
    dates["stocks_magasins.csv"] = reference
    movement_dates = [row.movement_date for row in load_movements() if row.movement_date]
    if movement_dates:
        dates["mouvements_stocks.csv"] = max(movement_dates)
    for name in SOURCES:
        dates.setdefault(name, reference)
    return [(name, dates[name]) for name in SOURCES if (data_dir() / name).is_file()]
