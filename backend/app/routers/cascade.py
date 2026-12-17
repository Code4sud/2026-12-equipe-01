"""Page 2 · Decision cascade: run it and read a trace back."""
from __future__ import annotations

from fastapi import APIRouter

from ..deps import (
    ERR_400,
    ERR_401,
    ERR_403,
    ERR_404,
    ERR_422,
    CurrentUser,
    enforce_store_scope,
    error_responses,
)
from ..errors import ApiError
from ..schemas.models import CascadeRequest, DecisionTrace
from ..services import cascade as cascade_service

router = APIRouter(tags=["Page 2 · Decision cascade"])


@router.post(
    "/cascade",
    operation_id="runCascade",
    summary="Lancer la cascade de décision",
    status_code=201,
    response_model=DecisionTrace,
    responses=error_responses(ERR_400, ERR_401, ERR_403, ERR_404, ERR_422),
)
def run_cascade(user: CurrentUser, body: CascadeRequest) -> DecisionTrace:
    return cascade_service.run_cascade(user, body)


@router.get(
    "/cascade/{trace_id}",
    operation_id="getCascadeTrace",
    summary="Relire une trace de décision",
    response_model=DecisionTrace,
    responses=error_responses(ERR_401, ERR_403, ERR_404),
)
def get_cascade_trace(user: CurrentUser, trace_id: str) -> DecisionTrace:
    trace = cascade_service.load_trace(trace_id)
    if trace is None:
        raise ApiError(404, "trace_not_found", "Trace de décision introuvable.", {"trace_id": trace_id})
    enforce_store_scope(user, trace.request.store_id)
    return trace
