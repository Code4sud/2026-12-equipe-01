"""Human validation: turn a trace option into a proposal, then decide on it.

The scope stops here: a proposal is approved or rejected by a person, and no
order or transfer is ever executed by the API.
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone

from ..deps import enforce_store_scope
from ..errors import ApiError
from ..schemas.models import (
    DecisionBody,
    HistoryEvent,
    HistoryItem,
    Proposal,
    ProposalCreate,
    ProposalStatus,
    ProposalType,
    RejectBody,
    User,
)
from . import cascade as cascade_service

_PROPOSALS: dict[str, Proposal] = {}
_PROPOSALS_LOCK = threading.Lock()


def clear_proposals() -> None:
    with _PROPOSALS_LOCK:
        _PROPOSALS.clear()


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
    with _PROPOSALS_LOCK:
        _PROPOSALS[proposal.proposal_id] = proposal
    return proposal


def _get(proposal_id: str) -> Proposal:
    with _PROPOSALS_LOCK:
        proposal = _PROPOSALS.get(proposal_id)
    if proposal is None:
        raise ApiError(
            404, "proposal_not_found", "Proposition introuvable.", {"proposal_id": proposal_id}
        )
    return proposal


def get_proposal(user: User, proposal_id: str) -> Proposal:
    proposal = _get(proposal_id)
    enforce_store_scope(user, proposal.requesting_store_id)
    return proposal


def _decide(
    user: User,
    proposal_id: str,
    new_status: ProposalStatus,
    event: HistoryEvent,
    comment: str | None,
) -> Proposal:
    """Read, check and write under ONE lock: a decision cannot be applied twice.

    Two concurrent validations of the same proposal would otherwise both see
    `pending` and both journal an approval, which is exactly what a decision
    trace must never show.
    """
    with _PROPOSALS_LOCK:
        proposal = _PROPOSALS.get(proposal_id)
        if proposal is None:
            raise ApiError(
                404, "proposal_not_found", "Proposition introuvable.", {"proposal_id": proposal_id}
            )
        enforce_store_scope(user, proposal.requesting_store_id)
        if proposal.status is not ProposalStatus.PENDING:
            raise ApiError(
                409,
                "proposal_already_decided",
                "Cette proposition a déjà reçu une décision.",
                {"proposal_id": proposal_id, "status": proposal.status.value},
            )
        decided_at = _now()
        updated = proposal.model_copy(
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
        _PROPOSALS[proposal_id] = updated
    return updated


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
