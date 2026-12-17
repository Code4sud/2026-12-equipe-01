"""Error handling shaped like the contract `Error` schema."""
from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .schemas.models import Error


class ApiError(Exception):
    """Business error serialized as `{code, message, details}`."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    body = Error(code=exc.code, message=exc.message, details=exc.details).model_dump(
        exclude_none=True
    )
    return JSONResponse(status_code=exc.status_code, content=body)


async def validation_error_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    body = Error(
        code="validation_error",
        message="Requête invalide : un champ est manquant ou mal formé.",
        details={"errors": exc.errors()},
    ).model_dump(exclude_none=True, mode="json")
    return JSONResponse(status_code=422, content=body)


def not_implemented(operation_id: str) -> ApiError:
    """Stubbed route answer: contract fixed, implementation still to come."""
    return ApiError(
        status_code=501,
        code="not_implemented",
        message=f"Route `{operation_id}` pas encore implémentée.",
        details={"operationId": operation_id},
    )
