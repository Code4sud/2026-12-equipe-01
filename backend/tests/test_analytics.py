"""Dashboard and part analytics routes, read from the real CSV files."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.security import create_token

client = TestClient(app)


def _headers(login: str = "demo_central") -> dict[str, str]:
    token, _ = create_token(login)
    return {"Authorization": f"Bearer {token}"}


def test_alerts_are_sorted_and_filterable():
    r = client.get("/api/v1/alerts", headers=_headers())
    assert r.status_code == 200
    items = r.json()["items"]
    assert items
    order = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2}
    ranks = [order[item["criticality"]] for item in items]
    assert ranks == sorted(ranks)

    critical = client.get("/api/v1/alerts?criticality=CRITICAL", headers=_headers()).json()
    assert all(item["criticality"] == "CRITICAL" for item in critical["items"])


def test_alert_detail_carries_its_calculation():
    first = client.get("/api/v1/alerts?page_size=1", headers=_headers()).json()["items"][0]
    r = client.get(f"/api/v1/alerts/{first['alert_id']}", headers=_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["calculation"]["result"] == first["coverage_days"]
    assert body["recent_trend"] in ("rising", "stable", "falling")

    assert client.get("/api/v1/alerts/AL_INCONNUE", headers=_headers()).status_code == 404


def test_store_manager_only_sees_own_alerts():
    r = client.get("/api/v1/alerts", headers=_headers("demo_manager"))
    assert r.status_code == 200
    assert {item["store_id"] for item in r.json()["items"]} <= {"MAG_01"}


def test_dashboard_summary_matches_alert_counts():
    summary = client.get("/api/v1/dashboard/summary?store_id=MAG_01", headers=_headers()).json()
    alerts = client.get("/api/v1/alerts?store_id=MAG_01", headers=_headers()).json()
    counters = summary["alerts"]
    assert counters["critical"] + counters["high"] + counters["moderate"] == alerts[
        "pagination"
    ]["total"]
    assert summary["stock_value_excl_tax"] > 0
    assert summary["scope"] == {"store_id": "MAG_01", "category": None}


def test_dormant_stock_respects_threshold():
    r = client.get("/api/v1/dormant-stock?threshold_months=24", headers=_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["threshold_months"] == 24
    assert all(item["months_without_outbound"] >= 24 for item in body["items"])
    values = [item["tied_up_value_excl_tax"] for item in body["items"]]
    assert values == sorted(values, reverse=True)


def test_forecasts_cover_requested_horizons():
    r = client.get("/api/v1/forecasts?store_id=MAG_02", headers=_headers())
    assert r.status_code == 200
    assert [item["horizon_months"] for item in r.json()["items"]] == [1, 3, 6]

    one = client.get("/api/v1/parts/0001-00207/forecast?horizon=3", headers=_headers()).json()
    assert len(one["items"]) == 1
    forecast = one["items"][0]
    assert forecast["scope"]["part_id"] == "0001-00207"
    assert sum(1 for p in forecast["series"] if p["forecasted"] is not None) == 3

    bad = client.get("/api/v1/forecasts?horizon=2", headers=_headers())
    assert bad.status_code == 422
    assert bad.json()["code"] == "invalid_horizon"


def test_part_stocks_suppliers_and_movements():
    stocks = client.get("/api/v1/parts/0001-00207/stocks", headers=_headers()).json()
    assert stocks["total_available_stock"] == sum(i["available_stock"] for i in stocks["items"])

    own = client.get("/api/v1/parts/0001-00207/stocks", headers=_headers("demo_manager")).json()
    assert {i["store_id"] for i in own["items"]} == {"MAG_01"}

    suppliers = client.get(
        "/api/v1/parts/0001-00207/suppliers?include_equivalents=true", headers=_headers()
    ).json()
    prices = [o["unit_price_excl_tax"] for o in suppliers["items"]]
    assert prices and prices == sorted(prices)

    movements = client.get("/api/v1/parts/0001-00207/movements", headers=_headers()).json()
    assert movements["total_outbound"] == sum(m["outbound"] for m in movements["monthly"])

    assert client.get("/api/v1/parts/9999-99999/stocks", headers=_headers()).status_code == 404


def test_suggestions_are_listed():
    r = client.get("/api/v1/assistant/suggestions", headers=_headers("demo_manager"))
    assert r.status_code == 200
    assert any("MAG_01" in q for q in r.json()["suggestions"])
