"""Storage of proposals, and execution of an approved inter-store transfer.

Two implementations share one interface:

- `PostgresProposalStore` (default): proposals live in the `proposition`
  table, so a request sent to another store survives a backend restart. An
  approved transfer moves the stock in the SAME transaction as the decision:
  donor `stock_physique` down, receiver up, one 'Sortie' and one 'Entrée'
  written to `mouvement_stock`. Either everything is written, or nothing.
- `MemoryProposalStore`: used by the tests, never touches the database.

The donor row is locked (`FOR UPDATE`) before being read: two approvals
cannot both spend the same available stock.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import date
from typing import Callable, Protocol

from ..errors import ApiError
from ..schemas.models import Proposal, ProposalStatus, ProposalType
from . import db_store

# A decision step: receives the current proposal, raises to abort, returns the
# updated proposal to store.
Decision = Callable[[Proposal], Proposal]


class ProposalStore(Protocol):
    def add(self, proposal: Proposal) -> None: ...
    def get(self, proposal_id: str) -> Proposal | None: ...
    def list(self) -> list[Proposal]: ...
    def decide(self, proposal_id: str, decision: Decision) -> Proposal: ...
    def clear(self) -> None: ...


def _not_found(proposal_id: str) -> ApiError:
    return ApiError(
        404, "proposal_not_found", "Proposition introuvable.", {"proposal_id": proposal_id}
    )


def _is_stock_move(before: Proposal, after: Proposal) -> bool:
    return (
        before.type is ProposalType.TRANSFER
        and before.status is ProposalStatus.PENDING
        and after.status is ProposalStatus.APPROVED
    )


# ---------- In memory (tests) ----------
class MemoryProposalStore:
    def __init__(self) -> None:
        self._items: dict[str, Proposal] = {}
        self._lock = threading.Lock()
        # Transfers that would have moved stock, for assertions.
        self.applied_transfers: list[Proposal] = []

    def add(self, proposal: Proposal) -> None:
        with self._lock:
            self._items[proposal.proposal_id] = proposal

    def get(self, proposal_id: str) -> Proposal | None:
        with self._lock:
            return self._items.get(proposal_id)

    def list(self) -> list[Proposal]:
        with self._lock:
            return list(self._items.values())

    def decide(self, proposal_id: str, decision: Decision) -> Proposal:
        with self._lock:
            current = self._items.get(proposal_id)
            if current is None:
                raise _not_found(proposal_id)
            updated = decision(current)
            if _is_stock_move(current, updated):
                self.applied_transfers.append(updated)
            self._items[proposal_id] = updated
            return updated

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self.applied_transfers.clear()


# ---------- PostgreSQL ----------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS proposition (
    id                TEXT PRIMARY KEY,
    type              TEXT NOT NULL,
    statut            TEXT NOT NULL,
    magasin_demandeur TEXT NOT NULL,
    source            TEXT NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL,
    data              JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proposition_source ON proposition (source, statut);
CREATE INDEX IF NOT EXISTS idx_proposition_demandeur ON proposition (magasin_demandeur, statut);
"""


def _dump(proposal: Proposal) -> str:
    return json.dumps(proposal.model_dump(mode="json"), ensure_ascii=False)


def _load(raw) -> Proposal:
    return Proposal.model_validate_json(raw) if isinstance(raw, str) else Proposal.model_validate(raw)


async def _move_stock(conn, proposal: Proposal) -> None:
    """Donor -> receiver, inside the caller's transaction."""
    quantity = proposal.quantity
    if quantity != int(quantity) or quantity < 1:
        raise ApiError(
            422,
            "invalid_quantity",
            "La quantité à transférer doit être un nombre entier de pièces.",
            {"quantity": quantity},
        )
    quantity = int(quantity)
    donor, receiver, part = proposal.source_id, proposal.requesting_store_id, proposal.part_id

    donor_row = await conn.fetchrow(
        """
        SELECT s.id_mag, s.id_piece, s.designation, s.categorie, s.pmp_euro,
               s.date_extraction, s.stock_physique, s.stock_reserve
        FROM stock_mag s
        JOIN magasin m ON m.id = s.id_mag
        JOIN pieces p ON p.id = s.id_piece
        WHERE m.code = $1 AND p.code = $2
        FOR UPDATE OF s
        """,
        donor,
        part,
    )
    available = (
        donor_row["stock_physique"] - donor_row["stock_reserve"] if donor_row else 0
    )
    if donor_row is None or available < quantity:
        raise ApiError(
            409,
            "insufficient_stock",
            f"{donor} n'a plus assez de stock disponible pour céder {quantity} × {part}.",
            {"store_id": donor, "part_id": part, "available": available, "quantity": quantity},
        )
    receiver_id = await conn.fetchval("SELECT id FROM magasin WHERE code = $1", receiver)
    if receiver_id is None:
        raise ApiError(404, "store_not_found", "Magasin demandeur introuvable.", {"store_id": receiver})

    await conn.execute(
        "UPDATE stock_mag SET stock_physique = stock_physique - $3 WHERE id_mag = $1 AND id_piece = $2",
        donor_row["id_mag"],
        donor_row["id_piece"],
        quantity,
    )
    # A receiver without a row for this part gets one, described like the donor's.
    # Its extraction date is the donor's, so the dataset date does not move.
    await conn.execute(
        """
        INSERT INTO stock_mag (id_mag, id_piece, designation, date_extraction, categorie,
                               stock_physique, stock_reserve, seuil_min, pmp_euro)
        VALUES ($1, $2, $3, $4, $5, $6, 0, 0, $7)
        ON CONFLICT (id_mag, id_piece)
        DO UPDATE SET stock_physique = stock_mag.stock_physique + EXCLUDED.stock_physique
        """,
        receiver_id,
        donor_row["id_piece"],
        donor_row["designation"],
        donor_row["date_extraction"],
        donor_row["categorie"],
        quantity,
        donor_row["pmp_euro"],
    )
    today = date.today()
    for store_uuid, kind, suffix in (
        (donor_row["id_mag"], "Sortie", "S"),
        (receiver_id, "Entrée", "E"),
    ):
        await conn.execute(
            """
            INSERT INTO mouvement_stock (id_mouvement, code_source, id_mag, id_piece,
                                         mouvement_type, quantite, date_mvt, exercice)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            uuid.uuid4(),
            f"TRF-{proposal.proposal_id}-{suffix}",
            store_uuid,
            donor_row["id_piece"],
            kind,
            quantity,
            today,
            today.year,
        )


class PostgresProposalStore:
    def __init__(self) -> None:
        self._schema_ready = False
        self._schema_lock = threading.Lock()

    async def _connect(self):
        import asyncpg

        conn = await asyncpg.connect(db_store._database_url())
        if not self._schema_ready:
            with self._schema_lock:
                if not self._schema_ready:
                    await conn.execute(_SCHEMA)
                    self._schema_ready = True
        return conn

    def _call(self, work):
        async def runner():
            conn = await self._connect()
            try:
                return await work(conn)
            finally:
                await conn.close()

        try:
            return db_store._run(runner())
        except ApiError:
            raise
        except Exception as exc:
            raise ApiError(
                503, "database_unavailable", f"Base PostgreSQL injoignable : {exc}"
            ) from exc

    def add(self, proposal: Proposal) -> None:
        async def work(conn):
            await conn.execute(
                """
                INSERT INTO proposition (id, type, statut, magasin_demandeur, source, created_at, data)
                VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)
                """,
                proposal.proposal_id,
                proposal.type.value,
                proposal.status.value,
                proposal.requesting_store_id,
                proposal.source_id,
                proposal.created_at,
                _dump(proposal),
            )

        self._call(work)

    def get(self, proposal_id: str) -> Proposal | None:
        async def work(conn):
            raw = await conn.fetchval("SELECT data FROM proposition WHERE id = $1", proposal_id)
            return None if raw is None else _load(raw)

        return self._call(work)

    def list(self) -> list[Proposal]:
        async def work(conn):
            rows = await conn.fetch("SELECT data FROM proposition ORDER BY created_at DESC")
            return [_load(row["data"]) for row in rows]

        return self._call(work)

    def decide(self, proposal_id: str, decision: Decision) -> Proposal:
        async def work(conn):
            async with conn.transaction():
                raw = await conn.fetchval(
                    "SELECT data FROM proposition WHERE id = $1 FOR UPDATE", proposal_id
                )
                if raw is None:
                    raise _not_found(proposal_id)
                current = _load(raw)
                updated = decision(current)
                if _is_stock_move(current, updated):
                    await _move_stock(conn, updated)
                await conn.execute(
                    "UPDATE proposition SET statut = $2, data = $3::jsonb WHERE id = $1",
                    proposal_id,
                    updated.status.value,
                    _dump(updated),
                )
                return current, updated

        current, updated = self._call(work)
        if _is_stock_move(current, updated):
            # Every reading (stocks, alerts, cascade...) now sees the new quantities.
            db_store.clear_cache()
        return updated

    def clear(self) -> None:
        async def work(conn):
            await conn.execute("DELETE FROM proposition")

        self._call(work)
