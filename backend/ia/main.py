import os
import json
import re
import uuid
from typing import Annotated, Any, Dict, List, Literal, Optional, Set

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, StringConstraints

from .mock_services import simulate_backend_request


load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

OREUS_BASE_URL = os.getenv("OREUS_BASE_URL", "https://app.oreus.ai").rstrip("/")
OREUS_API_KEY = os.getenv("API_KEY")
OREUS_AGENT_ID = os.getenv("OREUS_AGENT_ID")
INFERENCE_PATH = "/api/v1/external/inference"

app = FastAPI(title="Oreus Agent Service", version="1.0.0")

QuestionText = Annotated[str, StringConstraints(min_length=1, max_length=8000)]
HistoryText = Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"] = Field(
        description="Rôle du message dans l'historique.",
    )
    content: HistoryText = Field(
        description="Contenu du message précédent.",
        examples=["Bonjour !"],
    )


class AssistantRequest(BaseModel):
    question: QuestionText = Field(
        ...,
        description="Message à envoyer à l'agent Oreus.",
        examples=["J'ai besoin de 4 pièces P000123 à MAG_01, lance la cascade."],
    )
    history: List[ChatTurn] = Field(
        default_factory=list,
        max_items=20,
        description="Jusqu'à 20 messages précédents de la conversation.",
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "question": "J'ai besoin de 4 pièces P000123 à MAG_01, lance la cascade.",
                    "history": [],
                }
            ]
        }
    }


class AssistantResponse(BaseModel):
    id_message: str
    statut: Literal["repondu", "donnees_indisponibles", "besoin_precision"]
    reponse: str
    meta: Dict[str, Any]
    calculs: List[Dict[str, Any]]
    chiffres_verifies: bool
    liens: List[Dict[str, str]]


def _require_api_key() -> str:
    if not OREUS_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Oreus inference is not configured. Set API_KEY in backend/.env.",
        )
    return OREUS_API_KEY


async def oreus_request(
    method: str,
    path: str,
    *,
    json_body: Optional[dict] = None,
    user_authorization: Optional[str] = None,
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {_require_api_key()}"}
    if user_authorization:
        headers["x-oreus-user-authorization"] = user_authorization
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0)) as client:
            return await client.request(
                method,
                f"{OREUS_BASE_URL}{INFERENCE_PATH}{path}",
                json=json_body,
                headers=headers,
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Oreus inference request timed out.") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="Could not reach Oreus inference API.") from exc


def _upstream_response(upstream: httpx.Response) -> Response:
    headers = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower()
        not in {"content-length", "content-type", "transfer-encoding", "connection"}
    }
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "").split(";", 1)[0] or None,
        headers=headers,
    )


def _numeric_values(value: Any) -> Set[str]:
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {format(float(value), ".15g")}
    if isinstance(value, dict):
        return set().union(*(_numeric_values(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_numeric_values(item) for item in value))
    return set()


def _answer_numbers(answer: str) -> Set[str]:
    without_identifiers = re.sub(
        r"\b(?:P\d+|MAG_\d+|FOUR_\d+|ALERTE_DEMO_\d+|TRACE_DEMO_\d+)\b",
        "",
        answer,
        flags=re.IGNORECASE,
    )
    numbers = re.findall(r"(?<![\w])[-+]?\d+(?:[.,]\d+)?(?![\w])", without_identifiers)
    return {format(float(number.replace(",", ".")), ".15g") for number in numbers}


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "oreus_configured": bool(OREUS_API_KEY)}


@app.post(
    "/api/v1/assistant/chat",
    summary="Interroger l'agent IA Oreus",
    description=(
        "Choisit un service simulé selon la question, puis transmet à l'agent Oreus "
        "la question et le résultat correspondant. Les exemples de données sont "
        "explicitement simulés et ne représentent pas le stock réel."
    ),
    response_description="Réponse structurée de l'agent et du service simulé.",
    response_model=AssistantResponse,
    responses={
        200: {
            "description": "Réponse de l'agent; les en-têtes indiquent la route simulée.",
            "headers": {
                "X-Demo-Service-Route": {
                    "description": "Service simulé choisi, ou general si aucun.",
                    "schema": {"type": "string"},
                },
                "X-Data-Mode": {
                    "description": "Indique que les données sont simulées.",
                    "schema": {"type": "string"},
                },
            },
        }
    },
)
async def assistant_chat(
    body: AssistantRequest,
    x_oreus_user_authorization: Optional[str] = Header(
        default=None,
        alias="x-oreus-user-authorization",
    ),
) -> Response:
    service_context = simulate_backend_request(body.question)
    system_message = (
        "Tu es l'assistant du projet STOCK-IA. Réponds en français et utilise le résultat "
        "du service simulé fourni ci-dessous pour les questions métier. Ces données sont "
        "des exemples de démonstration, jamais des données réelles : précise-le dans ta "
        "réponse. N'invente aucun chiffre. Si le statut est no_demo_data, dis que le "
        "service réel n'est pas encore branché. Si le statut est needs_parameters, "
        "demande uniquement les paramètres manquants. Pour une question générale, "
        "réponds sans prétendre avoir consulté les stocks.\n\n"
        f"Résultat simulé du backend : {json.dumps(service_context, ensure_ascii=False)}"
    )
    messages = [{"role": "system", "content": system_message}]
    messages.extend(turn.model_dump() for turn in body.history)
    messages.append({"role": "user", "content": body.question})

    agent_id = OREUS_AGENT_ID
    if not agent_id:
        agents_response = await oreus_request(
            "GET",
            "/models",
            user_authorization=x_oreus_user_authorization,
        )
        if agents_response.is_error:
            return _upstream_response(agents_response)
        try:
            available_agents = agents_response.json().get("data", [])
            agent_id = next(
                item["id"]
                for item in available_agents
                if isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and item["id"]
            )
        except (AttributeError, KeyError, StopIteration, ValueError) as exc:
            raise HTTPException(
                status_code=502,
                detail="No Oreus agent is available for this API key; set OREUS_AGENT_ID.",
            ) from exc

    upstream = await oreus_request(
        "POST",
        "/chat/completions",
        json_body={"model": agent_id, "messages": messages},
        user_authorization=x_oreus_user_authorization,
    )
    if upstream.is_error:
        return _upstream_response(upstream)
    try:
        completion = upstream.json()
        answer = completion["choices"][0]["message"]["content"]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Oreus returned an invalid chat completion.",
        ) from exc
    if not isinstance(answer, str):
        raise HTTPException(
            status_code=502,
            detail="Oreus returned a non-text assistant message.",
        )

    calculations = service_context["result"]["calculs"]
    verified_numbers = set().union(
        *(_numeric_values(calculation.get("resultat")) for calculation in calculations)
    )
    answer_numbers = _answer_numbers(answer)
    data_status = service_context["result"]["status"]
    if answer_numbers and not answer_numbers.issubset(verified_numbers):
        answer = (
            "Je ne peux pas confirmer les chiffres de cette réponse à partir "
            "des résultats du service simulé."
        )
        data_status = "no_demo_data"

    status = {
        "needs_parameters": "besoin_precision",
        "no_demo_data": "donnees_indisponibles",
    }.get(data_status, "repondu")
    links = []
    result_data = service_context["result"]["data"]
    trace_id = result_data.get("trace_id") if isinstance(result_data, dict) else None
    if trace_id:
        links.append({"page": "recherche_cascade", "trace_id": trace_id})
    result = AssistantResponse(
        id_message=str(uuid.uuid4()),
        statut=status,
        reponse=answer,
        meta=service_context["meta"],
        calculs=calculations,
        chiffres_verifies=(
            data_status == "fixture_available" and answer_numbers.issubset(verified_numbers)
        ),
        liens=links,
    )
    return JSONResponse(
        content=result.model_dump(),
        headers={
            "X-Demo-Service-Route": service_context["route"] or "general",
            "X-Data-Mode": "simulation",
        },
    )
