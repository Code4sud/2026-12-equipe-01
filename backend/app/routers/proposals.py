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
from ..schemas.models import DecisionBody, Proposal, ProposalCreate, RejectBody
from ..services import proposals as proposals_service

router = APIRouter(tags=["Page 2 · Human validation"])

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
    return proposals_service.create_proposal(user, body)


@router.get(
    "/proposals/{proposal_id}",
    operation_id="getProposal",
    summary="Détail et historique d'une proposition",
    response_model=Proposal,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_proposal(user: CurrentUser, proposal_id: ProposalIdPath) -> Proposal:
    return proposals_service.get_proposal(user, proposal_id)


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
    return proposals_service.validate_proposal(user, proposal_id, body)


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
    return proposals_service.reject_proposal(user, proposal_id, body)
