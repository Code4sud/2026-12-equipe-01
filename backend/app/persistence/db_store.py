"""Typed PostgreSQL reading layer.

The five hackathon CSV files are loaded once into PostgreSQL by the `init`
compose service (scripts/sql/*); this module is the single place where the
backend reads them back, as English-typed rows. If the database is
unreachable, every loader raises a 503 `database_unavailable` instead of
silently falling back to files.

Row lists are sorted by natural keys before being consumed: determinism is a
contract requirement (same inputs, same rules_version, same output).

Table mapping (source of truth: scripts/sql/01_schema.sql):
  magasin         -> referentiel_magasins.csv
  pieces          -> referentiel_equivalences.csv
  stock_mag       -> stocks_magasins.csv
  mouvement_stock -> mouvements_stocks.csv
  catalogue       -> catalogue_fournisseurs.csv
  fournisseur     -> derived from catalogue ids
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import os
from dataclasses import dataclass, field
from datetime import date, timedelta

from ..errors import ApiError
from ..schemas.models import ManufacturerType


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "")
    if not url:
        raise ApiError(
            503,
            "database_unavailable",
            "DATABASE_URL n'est pas configurée : la base PostgreSQL est la seule source de données du backend.",
        )
    # asyncpg wants the plain scheme, not the SQLAlchemy dialect prefix.
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _run(coro):
    """Run a coroutine from sync code, even inside a running event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def _fetch_all() -> dict[str, list]:
    import asyncpg

    conn = await asyncpg.connect(_database_url())
    try:
        return {
            "stocks": await conn.fetch(
                """
                SELECT m.code AS store_code, p.code AS part_code, s.designation,
                       s.categorie, s.stock_physique, s.stock_reserve, s.seuil_min,
                       s.pmp_euro, s.date_extraction
                FROM stock_mag s
                JOIN magasin m ON m.id = s.id_mag
                JOIN pieces p ON p.id = s.id_piece
                ORDER BY m.code, p.code
                """
            ),
            "movements": await conn.fetch(
                """
                SELECT mv.code_source AS movement_code, m.code AS store_code,
                       p.code AS part_code, mv.mouvement_type, mv.quantite,
                       mv.date_mvt
                FROM mouvement_stock mv
                JOIN magasin m ON m.id = mv.id_mag
                JOIN pieces p ON p.id = mv.id_piece
                ORDER BY mv.date_mvt, mv.code_source, m.code, p.code
                """
            ),
            "equivalences": await conn.fetch(
                """
                SELECT code AS part_code, id_equivalence, fabricant_anon,
                       type_fabricant, ids_vehicule_comp
                FROM pieces
                WHERE id_equivalence IS NOT NULL
                ORDER BY id_equivalence, code
                """
            ),
            "stores": await conn.fetch(
                """
                SELECT code AS store_code, zone_anon,
                       delai_transfert_interne_jours, cout_expedition_estime
                FROM magasin
                ORDER BY code
                """
            ),
            "catalog": await conn.fetch(
                """
                SELECT c.id_fournisseur, p.code AS part_code, c.prix_unitaire_ht,
                       c.delai_livraison_jours, c.quantite_min_commande,
                       c.disponibilite
                FROM catalogue c
                JOIN pieces p ON p.id = c.id_piece
                ORDER BY c.id_fournisseur, p.code
                """
            ),
        }
    finally:
        await conn.close()


def _num(raw, default: float = 0.0) -> float:
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return default
    return float(raw)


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
    """stock_mag row."""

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
    """mouvement_stock row."""

    movement_id: str
    store_id: str
    part_id: str
    movement_type: str
    quantity: float
    movement_date: date | None


@dataclass(frozen=True)
class EquivalenceRow:
    """pieces referential row."""

    part_id: str
    equivalence_id: str
    manufacturer_anon: str | None
    manufacturer_type: ManufacturerType | None
    compatible_vehicle_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class StoreRow:
    """magasin row."""

    store_id: str
    zone_anon: str | None
    internal_transfer_days: float
    estimated_shipping_cost: float


@dataclass(frozen=True)
class CatalogRow:
    """catalogue row."""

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


# ---------- Cache (filled once from PostgreSQL) ----------
_CACHE: dict[str, tuple] = {}


def _ensure_loaded() -> None:
    if _CACHE:
        return
    try:
        raw = _run(_fetch_all())
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(
            503,
            "database_unavailable",
            f"Base PostgreSQL injoignable : {exc}",
        ) from exc

    stocks = tuple(sorted((
        StockRow(
            store_id=r["store_code"],
            part_id=r["part_code"],
            description=r["designation"] or "",
            category=r["categorie"],
            physical_stock=_num(r["stock_physique"]),
            reserved_stock=_num(r["stock_reserve"]),
            min_threshold=_num(r["seuil_min"]),
            weighted_avg_cost_eur=_num(r["pmp_euro"]),
            extraction_date=r["date_extraction"],
        )
        for r in raw["stocks"]
    ), key=lambda x: (x.store_id, x.part_id)))

    movements = tuple(sorted((
        MovementRow(
            movement_id=r["movement_code"] or "",
            store_id=r["store_code"],
            part_id=r["part_code"],
            # The database keeps the French casing ('Sortie', 'Entrée'); the
            # rest of the code only ever sees the accent-free uppercase form.
            movement_type="SORTIE" if r["mouvement_type"] == "Sortie" else "ENTREE",
            quantity=_num(r["quantite"]),
            movement_date=r["date_mvt"],
        )
        for r in raw["movements"]
    ), key=lambda x: (x.movement_date or date.min, x.movement_id, x.store_id, x.part_id)))

    equivalences = tuple(sorted((
        EquivalenceRow(
            part_id=r["part_code"],
            equivalence_id=r["id_equivalence"] or "",
            manufacturer_anon=r["fabricant_anon"] or None,
            manufacturer_type=_MANUFACTURER.get((r["type_fabricant"] or "").upper()),
            compatible_vehicle_ids=[
                v for v in (r["ids_vehicule_comp"] or "").split(",") if v
            ],
        )
        for r in raw["equivalences"]
    ), key=lambda x: (x.equivalence_id, x.part_id)))

    stores = tuple(sorted((
        StoreRow(
            store_id=r["store_code"],
            zone_anon=r["zone_anon"] or None,
            internal_transfer_days=_num(r["delai_transfert_interne_jours"]),
            estimated_shipping_cost=_num(r["cout_expedition_estime"]),
        )
        for r in raw["stores"]
    ), key=lambda x: x.store_id))

    catalog = tuple(sorted((
        CatalogRow(
            supplier_id=r["id_fournisseur"],
            part_id=r["part_code"],
            unit_price_excl_tax=_num(r["prix_unitaire_ht"]),
            delivery_days=_num(r["delai_livraison_jours"]),
            min_order_quantity=_num(r["quantite_min_commande"]) or 1.0,
            availability=(r["disponibilite"] or "").upper(),
        )
        for r in raw["catalog"]
    ), key=lambda x: (x.supplier_id, x.part_id)))

    _CACHE.update(
        stocks=stocks,
        movements=movements,
        equivalences=equivalences,
        stores=stores,
        catalog=catalog,
    )


def clear_cache() -> None:
    _CACHE.clear()


# ---------- Typed views ----------
def load_stocks() -> tuple[StockRow, ...]:
    _ensure_loaded()
    return _CACHE["stocks"]


def load_movements() -> tuple[MovementRow, ...]:
    _ensure_loaded()
    return _CACHE["movements"]


def load_equivalences() -> tuple[EquivalenceRow, ...]:
    _ensure_loaded()
    return _CACHE["equivalences"]


def load_stores() -> tuple[StoreRow, ...]:
    _ensure_loaded()
    return _CACHE["stores"]


def load_catalog() -> tuple[CatalogRow, ...]:
    _ensure_loaded()
    return _CACHE["catalog"]


def sources() -> list[str]:
    """Source files behind the loaded dataset, in fixed order (meta.sources)."""
    return list(SOURCES)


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
    """Category per (store, part), read from the stock table only.

    The movements table carries no category: a pair absent from the stock
    table has no resolvable category and is excluded by a category filter.
    """
    return {
        (row.store_id, row.part_id): row.category
        for row in load_stocks()
        if row.category
    }


def movement_part_ids() -> set[str]:
    """Every part id seen in the movements table (stocked or not)."""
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
    """Description and category per part, from the stock table (one row per part)."""
    descriptions: dict[str, tuple[str, str | None]] = {}
    for row in load_stocks():
        descriptions.setdefault(row.part_id, (row.description, row.category))
    return descriptions


def freshness() -> list[tuple[str, date]]:
    """Extraction date of each source, in `SOURCES` order.

    Only the stock table carries `date_extraction`; the movement table
    carries the date of its last movement; the three reference tables have
    no date column and share the stock extraction date (same delivery batch).
    """
    reference = data_date()
    dates: dict[str, date] = {}
    dates["stocks_magasins.csv"] = reference
    movement_dates = [row.movement_date for row in load_movements() if row.movement_date]
    if movement_dates:
        dates["mouvements_stocks.csv"] = max(movement_dates)
    for name in SOURCES:
        dates.setdefault(name, reference)
    return [(name, dates[name]) for name in SOURCES]
