"""Page 2 · Human validation: propose, approve, reject.

No route ever places an order or a transfer: scope stops at the human
decision, which is timestamped and traced.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from ..deps import (
    ERR_400,
    ERR_401,
    ERR_403,
    ERR_404,
    ERR_409,
    ERR_422,
    CurrentUser,
    error_responses,
)
from ..errors import not_implemented
from ..schemas.models import DecisionBody, Proposal, ProposalCreate, RejectBody

router = APIRouter(tags=["Page 2 · Validation humaine"])

ProposalIdPath = Annotated[str, Path(alias="proposal_id", description="Identifiant de la proposition.")]


@router.post(
    "/proposals",
    operation_id="createProposal",
    summary="Créer une proposition à partir d'une trace",
    status_code=201,
    response_model=Proposal,
    responses=error_responses(ERR_400, ERR_401, ERR_403, ERR_404, ERR_422),
)
def create_proposal(user: CurrentUser, body: ProposalCreate) -> Proposal:
    raise not_implemented("createProposal")


@router.get(
    "/proposals/{proposal_id}",
    operation_id="getProposal",
    summary="Détail et historique d'une proposition",
    response_model=Proposal,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_proposal(user: CurrentUser, proposal_id: ProposalIdPath) -> Proposal:
    raise not_implemented("getProposal")


@router.post(
    "/proposals/{proposal_id}/validate",
    operation_id="validateProposal",
    summary="Valider une proposition (décision humaine)",
    response_model=Proposal,
    responses=error_responses(ERR_401, ERR_403, ERR_404, ERR_409),
)
def validate_proposal(
    user: CurrentUser, proposal_id: ProposalIdPath, body: DecisionBody | None = None
) -> Proposal:
    raise not_implemented("validateProposal")


@router.post(
    "/proposals/{proposal_id}/reject",
    operation_id="rejectProposal",
    summary="Rejeter une proposition",
    response_model=Proposal,
    responses=error_responses(ERR_400, ERR_401, ERR_403, ERR_404, ERR_409),
)
def reject_proposal(
    user: CurrentUser, proposal_id: ProposalIdPath, body: RejectBody
) -> Proposal:
    raise not_implemented("rejectProposal")
