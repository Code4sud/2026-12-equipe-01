"""Page 3 · Plain-French assistant, read-only, every figure checked."""
from __future__ import annotations

import json
import os
import re
import uuid
from typing import Annotated, Any, Literal, Optional, Set

import httpx
from fastapi import APIRouter, Header, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..deps import ERR_400, ERR_401, ERR_403, ERR_404, CurrentUser, error_responses
from ..errors import ApiError, not_implemented
from ..schemas.models import (
    BackendCall,
    Conversation,
    ConversationDetail,
    Error,
    Meta,
    MessageRequest,
    MessageResponse,
    MessageStatus,
    Suggestions,
    TargetPage,
    ToolCalculation,
    UiLink,
)
from ia.backend_tools import call_backend

router = APIRouter(tags=["Page 3 · Assistant"])

OREUS_BASE_URL = os.getenv("OREUS_BASE_URL", "https://app.oreus.ai").rstrip("/")
OREUS_API_KEY = os.getenv("API_KEY")
OREUS_AGENT_ID = os.getenv("OREUS_AGENT_ID")
INFERENCE_PATH = "/api/v1/external/inference"


class AssistantChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class AssistantChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)
    history: list[AssistantChatTurn] = Field(default_factory=list, max_length=20)


ANSWER_STYLE = (
    "Style de réponse : parle comme un collègue gestionnaire de stock qui explique la "
    "situation à voix haute, en phrases simples et naturelles, en vouvoyant l'utilisateur et sans "
    "jargon technique. N'utilise jamais de tableau, de titres, d'emojis ni de liste qui "
    "recopie les lignes des données. Commence par la réponse directe en une phrase (combien, "
    "où, quoi faire), puis donne l'essentiel en deux ou trois phrases : ce qui ressort, les "
    "cas les plus importants (trois au maximum, cités par leur référence et leur magasin), et "
    "ce qu'il est conseillé de faire. Regroupe plutôt que d'énumérer (par exemple « la plupart "
    "sont à MAG_03 »). Ne cite pas les noms de champs techniques (supplier_preorder, "
    "coverage_days...) : traduis-les en mots courants (« commander chez un fournisseur », "
    "« il ne reste plus rien en stock »). Quand tu cites un chiffre, recopie-le exactement "
    "tel qu'il figure dans les données, sans l'arrondir ni le recalculer ; si un chiffre "
    "n'apporte rien, n'en parle pas. Ne mentionne pas les sources, la version des règles ni "
    "la date des données sauf si on te le demande. Termine, si c'est utile, par une courte "
    "proposition de suite (une seule). Ce style vaut pour toutes tes réponses, y compris "
    "les erreurs, les refus et les questions générales : n'affiche jamais de code d'erreur, "
    "de statut technique, de nom de route ou de fonction (forbidden_scope, backend_error, "
    "needs_parameters, /api/v1/...). Explique simplement ce qui se passe et ce que la "
    "personne peut faire, comme le ferait un collègue. Par exemple, pour un accès refusé : "
    "« Vous n'avez accès qu'aux données de votre magasin, je ne peux donc pas regarder "
    "MAG_03. » Pour une information manquante : « Pour lancer la recherche, il me faut "
    "encore le magasin et la quantité. »"
)


SUGGESTED_QUESTIONS = (
    "Donne-moi le tableau de bord de {store}.",
    "Quelles sont les alertes critiques à {store} ?",
    "Quels stocks dormants depuis 24 mois à {store} ?",
    "Quelle est la prévision à 3 mois pour {store} ?",
    "Où trouver la pièce 0001-00207 ?",
    "Quel fournisseur est le moins cher pour 0001-00207 et ses équivalents ?",
    "Historique des sorties de 0001-00207 à {store}.",
    "Quels équivalents pour 0001-00207 ?",
    "J'ai besoin de 10 pièces 0001-00207 à {store}, lance la cascade.",
    "Quelles pièces sont compatibles avec VEH_MOTO_01 ?",
    "Comment est calculé le stock de sécurité ?",
    "Les données sont-elles à jour ?",
)


ConversationIdPath = Annotated[
    str, Path(alias="conversation_id", description="Identifiant de la conversation.")
]


def _require_api_key() -> str:
    if not OREUS_API_KEY:
        raise ApiError(
            503,
            "oreus_not_configured",
            "L'agent IA Oreus n'est pas configuré. Renseignez API_KEY dans backend/.env.",
        )
    return OREUS_API_KEY


async def oreus_request(
    method: str,
    path: str,
    *,
    json_body: Optional[dict[str, Any]] = None,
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
        raise ApiError(504, "oreus_timeout", "La requête vers Oreus a expiré.") from exc
    except httpx.RequestError as exc:
        raise ApiError(502, "oreus_unreachable", "Impossible de joindre l'API Oreus.") from exc


def _numeric_values(value: Any) -> Set[str]:
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {format(float(value), ".15g")}
    if isinstance(value, dict):
        return set().union(*(_numeric_values(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_numeric_values(item) for item in value))
    if isinstance(value, str):
        # Dates (2026-12-09), periods (2026-11) and labels carry figures too.
        return {
            format(float(number), ".15g")
            for number in re.findall(r"\d+(?:\.\d+)?", value)
        }
    return set()


def _answer_numbers(answer: str) -> Set[str]:
    without_identifiers = re.sub(
        r"\b(?:P\d+|\d{4}-\d{5}(?:-EQ\d+)?|MAG_\d+|VEH_(?:AUTO|MOTO)_\d+|"
        r"FOUR_\d+|AL_[A-Z0-9_-]+|tr_[A-Z0-9]+)\b",
        "",
        answer,
        flags=re.IGNORECASE,
    )
    # French formatting groups thousands with a space, a no-break space or a
    # narrow no-break space ("149 746,69 €"): read the group as one number.
    numbers = re.findall(
        r"(?<![\w])[-+]?(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d+)?(?![\w])",
        without_identifiers,
    )
    return {
        format(float(re.sub(r"[ \u00a0\u202f]", "", number).replace(",", ".")), ".15g")
        for number in numbers
    }


async def _completion(
    question: str,
    history: list[AssistantChatTurn],
    service_context: dict[str, Any],
    user_authorization: Optional[str],
) -> str:
    system_message = (
        "Tu es l'assistant du projet STOCK-IA. Réponds en français. Pour une question métier, "
        "utilise exclusivement le résultat de la fonction backend appelée ci-dessous et "
        "n'invente aucun chiffre. Si le statut est backend_not_implemented, explique que "
        "cette fonction backend n'est pas encore implémentée. Si le statut est backend_error "
        "ou no_data, indique clairement l'erreur ou l'absence de résultat. Si le statut est "
        "needs_parameters, demande uniquement les paramètres manquants. Pour une question "
        "générale, réponds sans prétendre avoir consulté les stocks.\n\n"
        f"{ANSWER_STYLE}\n\n"
        f"Résultat réel du backend : {json.dumps(service_context, ensure_ascii=False)}"
    )
    messages = [{"role": "system", "content": system_message}]
    messages.extend(turn.model_dump() for turn in history)
    messages.append({"role": "user", "content": question})

    agent_id = OREUS_AGENT_ID
    if not agent_id:
        agents_response = await oreus_request(
            "GET",
            "/models",
            user_authorization=user_authorization,
        )
        if agents_response.is_error:
            raise ApiError(
                502,
                "oreus_agent_lookup_failed",
                "Impossible de récupérer un agent Oreus.",
                {"status_code": agents_response.status_code},
            )
        try:
            available_agents = agents_response.json().get("data", [])
            agent_id = next(
                item["id"]
                for item in available_agents
                if isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and item["id"]
            )
        except (AttributeError, KeyError, StopIteration, TypeError, ValueError) as exc:
            raise ApiError(
                502,
                "oreus_agent_unavailable",
                "Aucun agent Oreus n'est disponible. Renseignez OREUS_AGENT_ID.",
            ) from exc

    upstream = await oreus_request(
        "POST",
        "/chat/completions",
        json_body={"model": agent_id, "messages": messages},
        user_authorization=user_authorization,
    )
    if upstream.is_error:
        raise ApiError(
            502,
            "oreus_completion_failed",
            "La plateforme Oreus n'a pas pu générer de réponse.",
            {"status_code": upstream.status_code},
        )
    try:
        answer = upstream.json()["choices"][0]["message"]["content"]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        raise ApiError(502, "oreus_invalid_response", "Oreus a renvoyé une réponse invalide.") from exc
    if not isinstance(answer, str):
        raise ApiError(502, "oreus_invalid_response", "Oreus a renvoyé une réponse non textuelle.")
    return answer


@router.post(
    "/assistant/chat",
    operation_id="chatWithAgent",
    summary="Interroger l'agent IA",
    response_model=MessageResponse,
    responses={
        **error_responses(ERR_400, ERR_401, ERR_403),
        502: {"model": Error, "description": "L'agent Oreus est indisponible."},
        503: {"model": Error, "description": "L'agent Oreus n'est pas configuré."},
        504: {"model": Error, "description": "La requête vers Oreus a expiré."},
    },
)
async def chat_with_agent(
    user: CurrentUser,
    body: AssistantChatRequest,
    x_oreus_user_authorization: Optional[str] = Header(
        default=None,
        alias="x-oreus-user-authorization",
    ),
) -> JSONResponse:
    service_context = call_backend(body.question, user)
    answer = await _completion(
        body.question,
        body.history,
        service_context,
        x_oreus_user_authorization,
    )
    result_data = service_context["result"]["data"]
    verified_numbers = _numeric_values(result_data)
    answer_numbers = _answer_numbers(answer)
    data_status = service_context["result"]["status"]
    if answer_numbers and not answer_numbers.issubset(verified_numbers):
        answer = (
            "Je préfère ne pas vous donner ces chiffres : je n'arrive pas à les retrouver "
            "tels quels dans les données. Pouvez-vous reformuler ou préciser votre question ?"
        )
        data_status = "no_data"

    if data_status == "general_question":
        status = MessageStatus.OUT_OF_SCOPE
    elif data_status == "backend_data":
        status = MessageStatus.ANSWERED
    else:
        status = MessageStatus.INSUFFICIENT_DATA

    trace_id = result_data.get("trace_id") if isinstance(result_data, dict) else None
    links = [UiLink(page=TargetPage.PART_CASCADE, trace_id=trace_id)] if trace_id else []
    message = MessageResponse(
        message_id=str(uuid.uuid4()),
        status=status,
        answer=answer,
        meta=Meta.model_validate(service_context["meta"]),
        calculations=[
            ToolCalculation.model_validate(calculation)
            for calculation in service_context["result"]["calculations"]
        ],
        figures_verified=(
            data_status == "backend_data" and answer_numbers.issubset(verified_numbers)
        ),
        links=links,
        backend_calls=[
            BackendCall(
                route=service_context["route"],
                function=service_context["backend_function"],
                parameters={
                    key: value
                    for key, value in service_context["parameters"].items()
                    if value not in (None, False)
                },
                status=service_context["result"]["status"],
                error_code=(service_context["result"]["error"] or {}).get("code"),
            )
        ],
    )
    return JSONResponse(
        content=message.model_dump(mode="json"),
        headers={
            "X-Backend-Service-Route": service_context["route"] or "general",
            "X-Data-Mode": (
                "backend"
                if service_context["backend_function"]
                else "not_called"
                if service_context["route"]
                else "general"
            ),
        },
    )


@router.post(
    "/assistant/conversations",
    operation_id="createConversation",
    summary="Ouvrir une conversation",
    status_code=201,
    response_model=Conversation,
    responses=error_responses(ERR_401),
)
def create_conversation(user: CurrentUser) -> Conversation:
    raise not_implemented("createConversation")


@router.post(
    "/assistant/conversations/{conversation_id}/messages",
    operation_id="postMessage",
    summary="Poser une question à l'assistant",
    response_model=MessageResponse,
    responses=error_responses(ERR_400, ERR_401, ERR_404),
)
def post_message(
    user: CurrentUser, conversation_id: ConversationIdPath, body: MessageRequest
) -> MessageResponse:
    raise not_implemented("postMessage")


@router.get(
    "/assistant/conversations/{conversation_id}",
    operation_id="getConversation",
    summary="Historique d'une conversation",
    response_model=ConversationDetail,
    responses=error_responses(ERR_401, ERR_404),
)
def get_conversation(user: CurrentUser, conversation_id: ConversationIdPath) -> ConversationDetail:
    raise not_implemented("getConversation")


@router.get(
    "/assistant/suggestions",
    operation_id="listSuggestions",
    summary="Exemples de questions cliquables",
    response_model=Suggestions,
    responses=error_responses(ERR_401),
)
def list_suggestions(user: CurrentUser) -> Suggestions:
    store = user.store_id or "MAG_01"
    return Suggestions(suggestions=[q.format(store=store) for q in SUGGESTED_QUESTIONS])
