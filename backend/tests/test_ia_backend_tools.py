"""The IA adapter dispatches to backend handlers instead of fixtures."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import DEMO_USERS
from app.main import app
from app.routers import assistant as assistant_router
from app.security import create_token
from ia.backend_tools import call_backend


client = TestClient(app)


def test_cascade_question_uses_backend_decision_function():
    context = call_backend(
        "J'ai besoin de 40 pièces 0001-00207 à MAG_01, lance la cascade.",
        DEMO_USERS["demo_central"],
    )

    assert context["route"] == "/api/v1/cascade"
    assert context["backend_function"] == "app.routers.cascade.run_cascade"
    assert context["result"]["status"] == "backend_data"
    assert context["result"]["data"]["request"] == {
        "store_id": "MAG_01",
        "part_id": "0001-00207",
        "quantity": 40,
    }
    assert context["result"]["calculations"]


def test_part_question_uses_real_part_search():
    context = call_backend(
        "Recherche la pièce 0001-00207.",
        DEMO_USERS["demo_central"],
    )

    assert context["route"] == "/api/v1/parts/search"
    assert context["result"]["status"] == "backend_data"
    assert any(
        item["part_id"] == "0001-00207"
        for item in context["result"]["data"]["items"]
    )


def test_alert_question_uses_real_alert_list():
    context = call_backend("Quelles sont les alertes critiques ?", DEMO_USERS["demo_central"])

    assert context["route"] == "/api/v1/alerts"
    assert context["backend_function"] == "app.routers.dashboard.list_alerts"
    assert context["result"]["status"] == "backend_data"
    assert context["parameters"]["criticality"] == "CRITICAL"
    assert all(
        item["criticality"] == "CRITICAL" for item in context["result"]["data"]["items"]
    )


@pytest.mark.parametrize(
    ("question", "route"),
    [
        ("Donne-moi le tableau de bord du parc moto", "/api/v1/dashboard/summary"),
        ("Quels stocks dormants depuis 24 mois à MAG_01 ?", "/api/v1/dormant-stock"),
        ("Quelle est la prévision à 3 mois pour MAG_02 ?", "/api/v1/forecasts"),
        ("Prévision de la pièce 0001-00207 à 6 mois", "/api/v1/parts/0001-00207/forecast"),
        ("Où trouver la pièce 0001-00207 ?", "/api/v1/parts/0001-00207/stocks"),
        ("Stock de 0001-00207 à MAG_01", "/api/v1/parts/0001-00207"),
        ("Quel fournisseur est le moins cher pour 0001-00207 ?", "/api/v1/parts/0001-00207/suppliers"),
        ("Historique des sorties de 0001-00207", "/api/v1/parts/0001-00207/movements"),
        ("Quels équivalents pour 0001-00207 ?", "/api/v1/parts/0001-00207/equivalents"),
        ("Quels sont les délais de transfert entre magasins ?", "/api/v1/stores"),
        ("Comment est calculé le stock de sécurité ?", "/api/v1/config/rules"),
        ("Les données sont-elles à jour ?", "/api/v1/meta/freshness"),
        ("Pièces compatibles VEH_MOTO_01", "/api/v1/parts/search"),
    ],
)
def test_questions_reach_a_real_backend_route(question, route):
    context = call_backend(question, DEMO_USERS["demo_central"])

    assert context["route"] == route
    assert context["result"]["status"] == "backend_data"
    assert context["backend_function"]


def test_store_manager_cannot_read_another_store_alerts_through_assistant():
    context = call_backend("Quelles sont les alertes à MAG_02 ?", DEMO_USERS["demo_manager"])

    assert context["result"]["status"] == "backend_error"
    assert context["result"]["error"]["code"] == "forbidden_scope"


def test_cascade_asks_for_missing_parameters_without_running_backend():
    context = call_backend("Lance une cascade pour la pièce 0001-00207.", DEMO_USERS["demo_central"])

    assert context["result"]["status"] == "needs_parameters"
    assert context["result"]["data"]["missing_parameters"] == ["store_id", "quantity"]


def test_part_manager_cannot_use_assistant_to_access_another_store():
    context = call_backend(
        "J'ai besoin de 4 pièces 0001-00207 à MAG_02, lance la cascade.",
        DEMO_USERS["demo_manager"],
    )

    assert context["result"]["status"] == "backend_error"
    assert context["result"]["error"]["code"] == "forbidden_scope"


def test_chat_requires_backend_bearer_token():
    response = client.post(
        "/api/v1/assistant/chat",
        json={"question": "Bonjour"},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_chat_calls_backend_using_authenticated_user(monkeypatch):
    async def oreus_reply(method, path, *, json_body=None, user_authorization=None):
        assert method == "POST"
        assert path == "/chat/completions"
        assert json_body["messages"][0]["content"].find("Résultat réel du backend") >= 0
        assert user_authorization is None
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "La cascade a été calculée."}}]},
        )

    monkeypatch.setattr(assistant_router, "OREUS_API_KEY", "test-key")
    monkeypatch.setattr(assistant_router, "OREUS_AGENT_ID", "test-agent")
    monkeypatch.setattr(assistant_router, "oreus_request", oreus_reply)

    token, _ = create_token("demo_central")
    response = client.post(
        "/api/v1/assistant/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "question": "J'ai besoin de 40 pièces 0001-00207 à MAG_01, lance la cascade."
        },
    )

    assert response.status_code == 200
    assert response.headers["X-Backend-Service-Route"] == "/api/v1/cascade"
    assert response.headers["X-Data-Mode"] == "backend"
    assert response.json()["status"] == "answered"
    assert response.json()["calculations"]
    calls = response.json()["backend_calls"]
    assert calls == [
        {
            "route": "/api/v1/cascade",
            "function": "app.routers.cascade.run_cascade",
            "parameters": {
                "part_id": "0001-00207",
                "store_id": "MAG_01",
                "quantity": 40,
                "search_text": "0001-00207",
            },
            "status": "backend_data",
            "error_code": None,
        }
    ]


def test_assistant_refuses_to_answer_when_no_data_is_loaded(monkeypatch):
    from app.persistence import db_store

    # Base injoignable : le backend ne retombe pas sur les CSV, il signale la panne.
    monkeypatch.setenv("DATABASE_URL", "postgresql://stockia:stockia@127.0.0.1:1/stockia")
    db_store.clear_cache()
    try:
        context = call_backend("Donne-moi le tableau de bord de MAG_01", DEMO_USERS["demo_central"])
    finally:
        monkeypatch.undo()
        db_store.clear_cache()

    assert context["result"]["status"] == "backend_error"
    assert context["result"]["error"]["code"] == "data_not_loaded"
