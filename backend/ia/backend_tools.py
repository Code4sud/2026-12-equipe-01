"""Dispatch assistant questions to the STOCK-IA API handlers."""
from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.deps import PageParams
from app.errors import ApiError
from app.routers import cascade as cascade_router
from app.routers import dashboard as dashboard_router
from app.routers import parts as parts_router
from app.routers import proposals as proposals_router
from app.routers import transverse as transverse_router
from app.schemas.models import CascadeRequest, Category, Criticality, User
from app.services import parts as parts_service


_PART_ID_PATTERN = r"(?<![\w-])\d{4}-\d{5}(?:-EQ\d+)?(?![\w-])"
_STOP_WORDS = {
    "avec", "avoir", "besoin", "combien", "commande", "commander", "compatible",
    "donne", "donner", "est", "et", "faire", "il", "la", "le", "les", "magasin",
    "moi", "mon", "montre", "pour", "piece", "pieces", "quel", "quelle", "quelles",
    "quels", "recherche", "rechercher", "stock", "sur", "trouve", "une", "des",
    "dans", "de", "du", "a", "lance", "cascade", "alerte", "alertes", "rupture",
    "dormant", "dormants", "prevision", "previsions", "forecast", "tableau", "bord",
    "synthese", "valeur", "total", "detail", "details", "fiche", "equivalent",
    "equivalents", "horizon", "mois", "liste", "lister", "affiche", "afficher",
    "toutes", "tous", "qui", "que", "quoi", "sont", "references", "reference",
    "vehicule", "vehicules", "auto", "moto", "compatibles", "trouver", "veh",
}
_CRITICALITY_WORDS = (
    ("critique", Criticality.CRITICAL),
    ("critical", Criticality.CRITICAL),
    ("haute", Criticality.HIGH),
    ("elevee", Criticality.HIGH),
    ("high", Criticality.HIGH),
    ("moder", Criticality.MODERATE),
)


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _has(text: str, *words: str) -> bool:
    return any(word in text for word in words)


def _extract_parameters(question: str) -> dict[str, Any]:
    normalized = _normalize(question)
    upper = question.upper()
    part_match = re.search(_PART_ID_PATTERN, upper)
    store_match = re.search(r"\bMAG_\d+\b", upper)
    vehicle_match = re.search(r"\bVEH_(?:AUTO|MOTO)_\d+\b", upper)
    alert_match = re.search(r"\bAL_MAG_\d+_\d{4}-\d{5}(?:-EQ\d+)?\b", upper)
    trace_match = re.search(r"\btr_[0-9a-f]+\b", question, re.IGNORECASE)
    proposal_match = re.search(r"\bpr_[0-9a-f]+\b", question, re.IGNORECASE)
    quantity_match = re.search(
        r"\b(?:quantite|besoin|commander|commande|pour)\s*(?:de\s*)?(\d+)\b(?!\s*mois)"
        r"|\b(\d+)\s*(?:pieces?|unites?)\b",
        normalized,
    )
    horizon_match = re.search(r"\b([136])\s*(?:mois|month)", normalized)
    months_match = re.search(r"\b(\d{1,3})\s*mois\b", normalized)
    category_match = re.search(r"\b(auto|moto)s?\b", normalized)
    criticality = next(
        (level for word, level in _CRITICALITY_WORDS if word in normalized), None
    )
    tokens = [
        token
        for token in re.findall(r"[a-z0-9]+", normalized)
        if len(token) > 2 and token not in _STOP_WORDS
    ]
    if part_match:
        search_text = part_match.group(0)
    elif vehicle_match:
        search_text = None
    else:
        search_text = max(tokens, key=len, default=None)
    return {
        "part_id": part_match.group(0) if part_match else None,
        "store_id": store_match.group(0) if store_match else None,
        "quantity": (
            int(quantity_match.group(1) or quantity_match.group(2))
            if quantity_match
            else None
        ),
        "search_text": search_text,
        "vehicle_id": vehicle_match.group(0) if vehicle_match else None,
        "horizon": int(horizon_match.group(1)) if horizon_match else None,
        "category": category_match.group(1).upper() if category_match else None,
        "criticality": criticality.value if criticality else None,
        "threshold_months": int(months_match.group(1)) if months_match else None,
        "alert_id": alert_match.group(0) if alert_match else None,
        "trace_id": trace_match.group(0) if trace_match else None,
        "proposal_id": proposal_match.group(0) if proposal_match else None,
        "include_equivalents": _has(normalized, "equival"),
    }


def _select_route(question: str, parameters: dict[str, Any]) -> str | None:
    text = _normalize(question)
    part_id = parameters["part_id"]

    if parameters["trace_id"]:
        return f"/api/v1/cascade/{parameters['trace_id']}"
    if parameters["proposal_id"]:
        return f"/api/v1/proposals/{parameters['proposal_id']}"
    if _has(text, "regle", "formule", "coefficient", "ponderation", "comment est calcule",
            "comment calcule", "methode de calcul", "score fournisseur"):
        return "/api/v1/config/rules"
    if _has(text, "fraicheur", "date des donnees", "donnees a jour", "derniere extraction",
            "date d'extraction", "date de mise a jour", "a jour", "recentes", "fraiches"):
        return "/api/v1/meta/freshness"
    if not part_id and _has(text, "delai de transfert", "delais de transfert", "frais d'expedition",
                            "cout d'expedition", "couts d'expedition", "liste des magasins",
                            "quels magasins", "quels sont les magasins", "combien de magasins"):
        return "/api/v1/stores"
    if _has(text, "cascade", "transfert", "reapprovisionnement", "reapprovisionner"):
        return "/api/v1/cascade"
    if _has(text, "prevision", "prevoir", "forecast", "prevu", "anticip"):
        if part_id:
            return f"/api/v1/parts/{part_id}/forecast"
        return "/api/v1/forecasts"
    if _has(text, "dormant", "sans sortie", "sans mouvement", "immobilis", "ne bouge", "inutilis"):
        return "/api/v1/dormant-stock"
    if parameters["alert_id"]:
        return f"/api/v1/alerts/{parameters['alert_id']}"
    if _has(text, "alerte", "rupture", "stock bas", "urgent", "critique", "manque"):
        return "/api/v1/alerts"
    if _has(text, "tableau de bord", "dashboard", "synthese", "valeur totale", "valeur du stock",
            "kpi", "indicateur", "economie", "resume", "vue d'ensemble"):
        return "/api/v1/dashboard/summary"
    if part_id:
        if _has(text, "fournisseur", "prix", "acheter", "achat", "moins cher", "catalogue",
                "offre", "tarif", "livraison"):
            return f"/api/v1/parts/{part_id}/suppliers"
        if _has(text, "equivalent", "compatible", "remplac", "substitu"):
            return f"/api/v1/parts/{part_id}/equivalents"
        if _has(text, "mouvement", "historique", "sortie", "entree", "consomm", "vendu",
                "utilise"):
            return f"/api/v1/parts/{part_id}/movements"
        if _has(text, "tous les magasins", "chaque magasin", "quel magasin", "quels magasins",
                "autres magasins", "repartition", "disponible", "trouver") or re.search(
                    r"\bou\b", text):
            return f"/api/v1/parts/{part_id}/stocks"
        if _has(text, "fiche", "detail", "vehicule"):
            return f"/api/v1/parts/{part_id}"
        if _has(text, "stock", "combien"):
            if parameters["store_id"]:
                return f"/api/v1/parts/{part_id}"
            return f"/api/v1/parts/{part_id}/stocks"
        return "/api/v1/parts/search"
    if parameters["vehicle_id"] or _has(text, "piece", "pieces", "reference", "compatible"):
        return "/api/v1/parts/search"
    if _has(text, "magasin"):
        return "/api/v1/stores"
    return None


def _serialize(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value


def _calculations(value: Any, route: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def visit(item: Any) -> None:
        if isinstance(item, dict):
            if {"formula", "inputs", "result"}.issubset(item):
                found.append(
                    {
                        "tool": route,
                        "parameters": item["inputs"],
                        "formula": item["formula"],
                        "result": item["result"],
                    }
                )
                return
            for child in item.values():
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return found


def _result_status(data: Any) -> str:
    if isinstance(data, dict) and data.get("items") == []:
        return "no_data"
    return "backend_data"


def _route_key(route: str) -> str:
    """Route template, e.g. /api/v1/parts/{part_id}/stocks."""
    patterns = (
        (r"^/api/v1/parts/search$", "/api/v1/parts/search"),
        (r"^/api/v1/parts/[^/]+/(equivalents|forecast|stocks|suppliers|movements)$",
         r"/api/v1/parts/{part_id}/\1"),
        (r"^/api/v1/parts/[^/]+$", "/api/v1/parts/{part_id}"),
        (r"^/api/v1/alerts/[^/]+$", "/api/v1/alerts/{alert_id}"),
        (r"^/api/v1/cascade/[^/]+$", "/api/v1/cascade/{trace_id}"),
        (r"^/api/v1/proposals/[^/]+$", "/api/v1/proposals/{proposal_id}"),
    )
    for pattern, template in patterns:
        if re.match(pattern, route):
            return re.sub(pattern, template, route)
    return route


_FUNCTIONS = {
    "/api/v1/cascade": "app.routers.cascade.run_cascade",
    "/api/v1/cascade/{trace_id}": "app.routers.cascade.get_cascade_trace",
    "/api/v1/proposals/{proposal_id}": "app.routers.proposals.get_proposal",
    "/api/v1/parts/search": "app.routers.parts.search_parts",
    "/api/v1/parts/{part_id}": "app.routers.parts.get_part",
    "/api/v1/parts/{part_id}/equivalents": "app.routers.parts.get_part_equivalents",
    "/api/v1/parts/{part_id}/forecast": "app.routers.parts.get_part_forecast",
    "/api/v1/parts/{part_id}/stocks": "app.routers.parts.get_part_stocks",
    "/api/v1/parts/{part_id}/suppliers": "app.routers.parts.get_part_suppliers",
    "/api/v1/parts/{part_id}/movements": "app.routers.parts.get_part_movements",
    "/api/v1/dashboard/summary": "app.routers.dashboard.get_dashboard_summary",
    "/api/v1/alerts": "app.routers.dashboard.list_alerts",
    "/api/v1/alerts/{alert_id}": "app.routers.dashboard.get_alert",
    "/api/v1/dormant-stock": "app.routers.dashboard.list_dormant_stock",
    "/api/v1/forecasts": "app.routers.dashboard.list_forecasts",
    "/api/v1/stores": "app.routers.transverse.list_stores",
    "/api/v1/meta/freshness": "app.routers.transverse.get_freshness",
    "/api/v1/config/rules": "app.routers.transverse.get_rules",
}


def _function_name(route: str) -> str:
    try:
        return _FUNCTIONS[_route_key(route)]
    except KeyError as exc:
        raise ValueError(f"Unsupported backend route: {route}") from exc


def _invoke(route: str, parameters: dict[str, Any], user: User) -> Any:
    pagination = PageParams(page=1, page_size=10)
    store_id = parameters["store_id"]
    category = Category(parameters["category"]) if parameters["category"] else None
    criticality = Criticality(parameters["criticality"]) if parameters["criticality"] else None
    part_id = parameters["part_id"]
    key = _route_key(route)
    last_segment = route.rsplit("/", 1)[-1]

    if key == "/api/v1/cascade":
        return cascade_router.run_cascade(
            user,
            CascadeRequest(
                store_id=store_id or "",
                part_id=part_id or "",
                quantity=parameters["quantity"] or 0,
            ),
        )
    if key == "/api/v1/cascade/{trace_id}":
        return cascade_router.get_cascade_trace(user, last_segment)
    if key == "/api/v1/proposals/{proposal_id}":
        return proposals_router.get_proposal(user, last_segment)
    if key == "/api/v1/parts/search":
        return parts_router.search_parts(
            user,
            text=parameters["search_text"],
            category=category,
            vehicle_id=parameters["vehicle_id"],
            manufacturer=None,
            store_id=store_id,
            pagination=pagination,
        )
    if key == "/api/v1/parts/{part_id}/equivalents":
        return parts_router.get_part_equivalents(user, part_id)
    if key == "/api/v1/parts/{part_id}/forecast":
        return parts_router.get_part_forecast(
            user, part_id, store_id=store_id, horizon=parameters["horizon"]
        )
    if key == "/api/v1/parts/{part_id}/stocks":
        return parts_router.get_part_stocks(user, part_id, store_id=store_id)
    if key == "/api/v1/parts/{part_id}/suppliers":
        return parts_router.get_part_suppliers(
            user, part_id, include_equivalents=parameters["include_equivalents"]
        )
    if key == "/api/v1/parts/{part_id}/movements":
        return parts_router.get_part_movements(
            user, part_id, store_id=store_id, pagination=pagination
        )
    if key == "/api/v1/parts/{part_id}":
        return parts_router.get_part(user, part_id, store_id=store_id)
    if key == "/api/v1/dashboard/summary":
        return dashboard_router.get_dashboard_summary(user, store_id=store_id, category=category)
    if key == "/api/v1/alerts":
        return dashboard_router.list_alerts(
            user,
            store_id=store_id,
            category=category,
            criticality=criticality,
            pagination=pagination,
        )
    if key == "/api/v1/alerts/{alert_id}":
        return dashboard_router.get_alert(user, last_segment)
    if key == "/api/v1/dormant-stock":
        return dashboard_router.list_dormant_stock(
            user,
            threshold_months=parameters["threshold_months"] or 12,
            store_id=store_id,
            category=category,
            pagination=pagination,
        )
    if key == "/api/v1/forecasts":
        return dashboard_router.list_forecasts(
            user, store_id=store_id, category=category, horizon=parameters["horizon"]
        )
    if key == "/api/v1/stores":
        return transverse_router.list_stores(user)
    if key == "/api/v1/meta/freshness":
        return transverse_router.get_freshness(user)
    if key == "/api/v1/config/rules":
        return transverse_router.get_rules(user)
    raise ValueError(f"Unsupported backend route: {route}")


def call_backend(question: str, user: User) -> dict[str, Any]:
    parameters = _extract_parameters(question)
    route = _select_route(question, parameters)
    try:
        meta = _serialize(parts_service.meta())
    except ApiError as exc:
        meta = {"data_date": None, "sources": [], "rules_version": None, "error": exc.code}
    if route is None:
        return {
            "route": None,
            "backend_function": None,
            "parameters": parameters,
            "result": {"status": "general_question", "data": None, "error": None, "calculations": []},
            "meta": meta,
        }

    if not meta.get("sources"):
        return {
            "route": route,
            "backend_function": None,
            "parameters": parameters,
            "result": {
                "status": "backend_error",
                "data": None,
                "error": {
                    "code": "data_not_loaded",
                    "message": (
                        "Aucune donnée n'est chargée côté backend : "
                        "vérifiez DATABASE_URL et l'état de la base PostgreSQL."
                    ),
                    "details": {"sources": []},
                },
                "calculations": [],
            },
            "meta": meta,
        }

    missing = []
    if route == "/api/v1/cascade":
        missing = [key for key in ("store_id", "part_id", "quantity") if parameters[key] is None]
    elif route == "/api/v1/parts/search":
        if not any(parameters[key] for key in ("search_text", "vehicle_id")):
            missing = ["q", "vehicle_id"]
    if route == "/api/v1/cascade" and parameters["quantity"] is not None:
        if parameters["quantity"] < 1:
            return {
                "route": route,
                "backend_function": None,
                "parameters": parameters,
                "result": {
                    "status": "backend_error",
                    "data": None,
                    "error": {
                        "code": "validation_error",
                        "message": "La quantité doit être supérieure ou égale à 1.",
                        "details": {"quantity": parameters["quantity"]},
                    },
                    "calculations": [],
                },
                "meta": meta,
            }
    if missing:
        return {
            "route": route,
            "backend_function": None,
            "parameters": parameters,
            "result": {
                "status": "needs_parameters",
                "data": {"missing_parameters": missing},
                "error": None,
                "calculations": [],
            },
            "meta": meta,
        }

    try:
        response = _serialize(_invoke(route, parameters, user))
    except ApiError as exc:
        return {
            "route": route,
            "backend_function": _function_name(route),
            "parameters": parameters,
            "result": {
                "status": "backend_not_implemented" if exc.status_code == 501 else "backend_error",
                "data": None,
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                },
                "calculations": [],
            },
            "meta": meta,
        }

    response_meta = response.get("meta", meta) if isinstance(response, dict) else meta
    return {
        "route": route,
        "backend_function": _function_name(route),
        "parameters": parameters,
        "result": {
            "status": _result_status(response),
            "data": response,
            "error": None,
            "calculations": _calculations(response, route),
        },
        "meta": response_meta,
    }
