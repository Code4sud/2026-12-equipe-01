"""Page 2 · Decision cascade: run it and read a trace back."""
from __future__ import annotations

from fastapi import APIRouter

from ..deps import ERR_400, ERR_401, ERR_403, ERR_404, ERR_422, CurrentUser, error_responses
from ..errors import not_implemented
from ..schemas.models import CascadeRequest, DecisionTrace

router = APIRouter(tags=["Page 2 · Cascade de décision"])


@router.post(
    "/cascade",
    operation_id="runCascade",
    summary="Lancer la cascade de décision",
    status_code=201,
    response_model=DecisionTrace,
    responses=error_responses(ERR_400, ERR_401, ERR_403, ERR_404, ERR_422),
)
def run_cascade(user: CurrentUser, body: CascadeRequest) -> DecisionTrace:
    raise not_implemented("runCascade")


@router.get(
    "/cascade/{trace_id}",
    operation_id="getCascadeTrace",
    summary="Relire une trace de décision",
    response_model=DecisionTrace,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_cascade_trace(user: CurrentUser, trace_id: str) -> DecisionTrace:
    raise not_implemented("getCascadeTrace")
