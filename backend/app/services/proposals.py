"""Human validation: turn a trace option into a proposal, then decide on it.

A transfer is a request from one store to another: the requesting store
creates it, the DONOR store (or the central manager) approves or rejects it.
Approval moves the stock between the two stores in the same transaction as
the decision (see persistence/proposals_store.py).

A supplier order stays a decision of the requesting store: approving it
places no order, it is only recorded.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal

from ..deps import enforce_store_scope
from ..errors import ApiError
from ..persistence.proposals_store import (
    MemoryProposalStore,
    PostgresProposalStore,
    ProposalStore,
)
from ..schemas.models import (
    DecisionBody,
    HistoryEvent,
    HistoryItem,
    Proposal,
    ProposalCreate,
    ProposalList,
    ProposalStatus,
    ProposalType,
    RejectBody,
    Role,
    User,
)
from . import cascade as cascade_service

_STORE: ProposalStore = PostgresProposalStore()


def use_store(store: ProposalStore) -> None:
    """Swap the storage (tests use `MemoryProposalStore`)."""
    global _STORE
    _STORE = store


def use_memory_store() -> MemoryProposalStore:
    store = MemoryProposalStore()
    use_store(store)
    return store


def clear_proposals() -> None:
    _STORE.clear()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _pick(rows, source_id: str, source_field: str, trace, part_field: str = "part_id"):
    """Row of `rows` from `source_id`; the recommended part wins when there are several.

    A donor store may cede its own reference AND an equivalent one: the same
    `store_id` then appears twice with different quantities and costs. The
    recommendation of the trace names the part it chose, so it is the anchor;
    `rows` is already ordered by rank, so taking the first is the fallback.
    """
    matches = [row for row in rows if getattr(row, source_field) == source_id]
    if not matches:
        return None
    recommended = getattr(trace.recommendation, "part_id", None)
    if recommended is not None and getattr(trace.recommendation, "source_id", None) == source_id:
        for row in matches:
            if getattr(row, part_field) == recommended:
                return row
    return matches[0]


def _transfer_candidate(trace, source_id: str):
    """Candidate served by level 2, matching `source_id`."""
    for level in trace.levels:
        if getattr(level, "level", None) != 2:
            continue
        candidate = _pick(level.candidates, source_id, "store_id", trace)
        if candidate is not None and candidate.proposed_quantity > 0:
            return candidate
    return None


def _supplier_offer(trace, source_id: str):
    """Offer of level 3, matching `source_id`."""
    for level in trace.levels:
        if getattr(level, "level", None) != 3:
            continue
        offer = _pick(level.offers, source_id, "supplier_id", trace)
        if offer is not None:
            return offer
    return None


def create_proposal(user: User, body: ProposalCreate) -> Proposal:
    """Build a pending proposal from the trace: part, quantity and costs come from it."""
    trace = cascade_service.load_trace(body.trace_id)
    if trace is None:
        raise ApiError(
            404, "trace_not_found", "Trace de décision introuvable.", {"trace_id": body.trace_id}
        )
    enforce_store_scope(user, trace.request.store_id)

    comparison = trace.recommendation.comparison
    if body.option is ProposalType.TRANSFER:
        candidate = _transfer_candidate(trace, body.source_id)
        if candidate is None:
            raise ApiError(
                422,
                "source_not_in_trace",
                "Aucun candidat de transfert retenu ne correspond à ce magasin dans la trace.",
                {"trace_id": body.trace_id, "source_id": body.source_id},
            )
        part_id = candidate.part_id
        quantity = candidate.proposed_quantity
        total_cost = candidate.total_transfer_cost
    else:
        offer = _supplier_offer(trace, body.source_id)
        if offer is None:
            raise ApiError(
                422,
                "source_not_in_trace",
                "Aucune offre fournisseur ne correspond à ce fournisseur dans la trace.",
                {"trace_id": body.trace_id, "source_id": body.source_id},
            )
        part_id = offer.part_id
        quantity = offer.ordered_quantity
        total_cost = offer.total_price_excl_tax

    created_at = _now()
    proposal = Proposal(
        proposal_id=f"pr_{uuid.uuid4().hex[:12]}",
        trace_id=trace.trace_id,
        type=body.option,
        status=ProposalStatus.PENDING,
        requesting_store_id=trace.request.store_id,
        part_id=part_id,
        quantity=quantity,
        source_id=body.source_id,
        total_cost_excl_tax=total_cost,
        savings_vs_purchase_excl_tax=(
            comparison.savings_excl_tax if comparison is not None else None
        ),
        lead_time_gain_days=(
            comparison.lead_time_gain_days if comparison is not None else None
        ),
        created_by=user.id,
        created_at=created_at,
        history=[
            HistoryItem(
                timestamp=created_at,
                event=HistoryEvent.CREATED,
                user=user.id,
                comment=body.comment,
            )
        ],
    )
    _STORE.add(proposal)
    return proposal


def _can_read(user: User, proposal: Proposal) -> bool:
    if user.role is Role.CENTRAL_MANAGER:
        return True
    if proposal.requesting_store_id == user.store_id:
        return True
    return proposal.type is ProposalType.TRANSFER and proposal.source_id == user.store_id


def get_proposal(user: User, proposal_id: str) -> Proposal:
    proposal = _STORE.get(proposal_id)
    if proposal is None:
        raise ApiError(
            404, "proposal_not_found", "Proposition introuvable.", {"proposal_id": proposal_id}
        )
    if not _can_read(user, proposal):
        raise ApiError(
            403,
            "forbidden_scope",
            "Un responsable de magasin ne peut consulter que les propositions de son magasin.",
        )
    return proposal


def list_proposals(
    user: User,
    box: Literal["incoming", "outgoing"] | None,
    status: ProposalStatus | None,
) -> ProposalList:
    """Requests received (transfers asked FROM my store) or sent (BY my store).

    The central manager sees every proposal; `box` then filters nothing.
    """
    items = [p for p in _STORE.list() if _can_read(user, p)]
    if user.role is Role.STORE_MANAGER and box == "incoming":
        items = [
            p for p in items
            if p.type is ProposalType.TRANSFER and p.source_id == user.store_id
        ]
    elif user.role is Role.STORE_MANAGER and box == "outgoing":
        items = [p for p in items if p.requesting_store_id == user.store_id]
    if status is not None:
        items = [p for p in items if p.status is status]
    items.sort(key=lambda p: p.created_at, reverse=True)
    pending_incoming = sum(
        1
        for p in _STORE.list()
        if p.status is ProposalStatus.PENDING
        and p.type is ProposalType.TRANSFER
        and (user.role is Role.CENTRAL_MANAGER or p.source_id == user.store_id)
    )
    return ProposalList(items=items, pending_incoming=pending_incoming)


def _enforce_decider(user: User, proposal: Proposal) -> None:
    """A transfer is decided by the donor store; a supplier order by the requester."""
    if user.role is Role.CENTRAL_MANAGER:
        return
    if proposal.type is ProposalType.TRANSFER:
        if proposal.source_id != user.store_id:
            raise ApiError(
                403,
                "forbidden_scope",
                f"Seul le magasin cédant ({proposal.source_id}) peut accepter ou refuser "
                "cette demande de transfert.",
            )
        return
    enforce_store_scope(user, proposal.requesting_store_id)


def _decide(
    user: User,
    proposal_id: str,
    new_status: ProposalStatus,
    event: HistoryEvent,
    comment: str | None,
) -> Proposal:
    """Check and write in one storage step: a decision cannot be applied twice."""

    def decision(proposal: Proposal) -> Proposal:
        if not _can_read(user, proposal):
            raise ApiError(
                403,
                "forbidden_scope",
                "Un responsable de magasin ne peut agir que pour son propre magasin.",
            )
        _enforce_decider(user, proposal)
        if proposal.status is not ProposalStatus.PENDING:
            raise ApiError(
                409,
                "proposal_already_decided",
                "Cette proposition a déjà reçu une décision.",
                {"proposal_id": proposal_id, "status": proposal.status.value},
            )
        decided_at = _now()
        return proposal.model_copy(
            update={
                "status": new_status,
                "decided_by": user.id,
                "decided_at": decided_at,
                "decision_comment": comment,
                "history": [
                    *proposal.history,
                    HistoryItem(
                        timestamp=decided_at,
                        event=event,
                        user=user.id,
                        comment=comment,
                    ),
                ],
            }
        )

    return _STORE.decide(proposal_id, decision)


def validate_proposal(user: User, proposal_id: str, body: DecisionBody | None) -> Proposal:
    comment = body.comment if body is not None else None
    return _decide(user, proposal_id, ProposalStatus.APPROVED, HistoryEvent.APPROVED, comment)


def reject_proposal(user: User, proposal_id: str, body: RejectBody) -> Proposal:
    if not body.comment.strip():
        raise ApiError(
            400,
            "comment_required",
            "Un commentaire est obligatoire pour rejeter une proposition.",
        )
    return _decide(user, proposal_id, ProposalStatus.REJECTED, HistoryEvent.REJECTED, body.comment)
