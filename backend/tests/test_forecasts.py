"""Forecast engine: anchored on the real CSVs and on the spec's reference values."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.persistence import csv_store as store
from app.services import forecasts as forecast_service
from app.services.forecasts import forecast

client = TestClient(app)

CENTRAL = {"username": "demo_central", "password": "motdepasse_demo"}
MANAGER = {"username": "demo_manager", "password": "motdepasse_demo"}


def _headers(creds: dict) -> dict:
    token = client.post("/api/v1/auth/login", json=creds).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _items(creds: dict, query: str = "") -> list[dict]:
    r = client.get(f"/api/v1/forecasts{query}", headers=_headers(creds))
    assert r.status_code == 200, r.text
    return r.json()["items"]


def _by_horizon(items: list[dict], horizon: int) -> dict:
    return next(item for item in items if item["horizon_months"] == horizon)


# ---------- Reference values (spec § 10) ----------
def test_cap_is_p95_of_outbound_quantities():
    assert store.outbound_cap(0.95) == 10.0


def test_data_date_is_the_stock_extraction_date():
    assert store.data_date().isoformat() == "2026-12-09"


@pytest.mark.parametrize(
    "store_id, expected",
    [
        ("MAG_01", {1: 38.416667, 3: 115.25, 6: 230.5}),
        ("MAG_02", {1: 20.125, 3: 60.375, 6: 120.75}),
        ("MAG_03", {1: 13.333333, 3: 40.0, 6: 80.0}),
    ],
)
def test_store_forecasts_match_the_spec_table(store_id, expected):
    items = _items(CENTRAL, f"?store_id={store_id}")
    assert sorted(item["horizon_months"] for item in items) == [1, 3, 6]
    for horizon, value in expected.items():
        item = _by_horizon(items, horizon)
        assert item["scope"] == {"store_id": store_id, "part_id": None, "category": None}
        assert item["forecasted_quantity"] == pytest.approx(value, abs=1e-6)
        assert item["reliability"] == "HIGH"


def test_consolidated_forecast_sums_the_three_stores():
    items = _items(CENTRAL)
    assert {item["scope"]["store_id"] for item in items} == {None}
    assert _by_horizon(items, 1)["forecasted_quantity"] == pytest.approx(71.875)
    assert _by_horizon(items, 3)["forecasted_quantity"] == pytest.approx(215.625)
    assert _by_horizon(items, 6)["forecasted_quantity"] == pytest.approx(431.25)


def test_part_forecast_uses_only_that_part():
    r = client.get("/api/v1/parts/0799-00057/forecast", headers=_headers(CENTRAL))
    assert r.status_code == 200
    items = r.json()["items"]
    assert _by_horizon(items, 1)["forecasted_quantity"] == pytest.approx(4.5)
    assert _by_horizon(items, 3)["forecasted_quantity"] == pytest.approx(13.5)
    assert _by_horizon(items, 6)["forecasted_quantity"] == pytest.approx(27.0)
    assert all(item["scope"]["part_id"] == "0799-00057" for item in items)


def test_part_forecast_in_one_store():
    r = client.get(
        "/api/v1/parts/0799-00057-EQ1/forecast?store_id=MAG_03",
        headers=_headers(CENTRAL),
    )
    assert r.status_code == 200
    items = r.json()["items"]
    assert _by_horizon(items, 1)["forecasted_quantity"] == pytest.approx(0.5)
    assert _by_horizon(items, 3)["forecasted_quantity"] == pytest.approx(1.5)
    assert _by_horizon(items, 6)["forecasted_quantity"] == pytest.approx(3.0)
    assert items[0]["scope"]["store_id"] == "MAG_03"


# ---------- Reliability ----------
def test_density_downgrade_turns_low_past_two_active_months():
    r = client.get(
        "/api/v1/parts/1620-00428/forecast?store_id=MAG_02",
        headers=_headers(CENTRAL),
    )
    assert r.status_code == 200
    items = r.json()["items"]
    h1, h3, h6 = (_by_horizon(items, h) for h in (1, 3, 6))
    assert h1["reliability"] == "MEDIUM"
    assert h3["reliability"] == "LOW"
    assert h6["reliability"] == "LOW"
    assert "déclassé LOW" in h3["reliability_reason"]
    assert "2 mois non nuls" in h3["reliability_reason"]


def test_reason_states_the_counters_in_numbers():
    item = _by_horizon(_items(CENTRAL, "?store_id=MAG_01"), 1)
    reason = item["reliability_reason"]
    assert "profondeur 269 mois" in reason
    assert "24 mois non nuls sur 24" in reason
    assert "366 événements" in reason
    assert "écrêté" in reason


def test_zero_forecast_is_never_presented_as_confident():
    """A scope with no outbound movement answers 0, reliability LOW."""
    r = client.get(
        "/api/v1/parts/0001-03098/forecast?store_id=MAG_01",
        headers=_headers(CENTRAL),
    )
    assert r.status_code == 200
    item = r.json()["items"][0]
    assert item["forecasted_quantity"] == 0.0
    assert item["reliability"] == "LOW"
    assert "aucune sortie" in item["reliability_reason"]
    assert item["series"][-1]["low"] == 0.0
    assert item["series"][-1]["high"] == 0.0


# ---------- Category filter ----------
def test_category_filter_excludes_unresolved_pairs_and_says_so():
    items = _items(CENTRAL, "?store_id=MAG_01&category=AUTO")
    assert {item["scope"]["category"] for item in items} == {"AUTO"}
    item = _by_horizon(items, 1)
    assert item["forecasted_quantity"] == pytest.approx(2.291667, abs=1e-6)
    assert "filtre catégorie AUTO" in item["reliability_reason"]
    assert "exclues" in item["reliability_reason"]


def test_category_scope_without_any_resolvable_series_is_omitted():
    """A scope that resolves no stock line of the category answers no item, not a zero."""
    assert forecast_service._has_category_series(["MAG_02"], None, "MOTO") is True
    assert forecast_service._has_category_series(["MAG_02"], "1620-00428", "MOTO") is False
    assert _items(CENTRAL, "?store_id=MAG_INCONNU&category=MOTO") == []


# ---------- Interval and series ----------
def test_interval_is_ordered_and_never_below_zero():
    item = _by_horizon(_items(CENTRAL, "?store_id=MAG_01"), 3)
    last = item["series"][-1]
    assert 0.0 <= last["low"] < last["forecasted"] < last["high"]
    # Three projected months after the last closed one (2026-11): 12, 01, 02.
    assert item["series"][-3]["period"] == "2026-12"
    assert item["series"][-1]["period"] == "2027-02"
    # A wide spread never pushes a lower bound under zero: MAG_03 at h=1 clamps to 0.
    wide = _by_horizon(_items(CENTRAL, "?store_id=MAG_03"), 1)
    assert wide["series"][-1]["low"] == 0.0
    assert wide["series"][-1]["high"] == pytest.approx(26.6767, abs=1e-4)


def test_series_never_carries_both_actual_and_forecasted():
    for item in _items(CENTRAL, "?store_id=MAG_01&horizon=3"):
        for point in item["series"]:
            assert (point["actual"] is None) != (point["forecasted"] is None)
    item = _items(CENTRAL, "?store_id=MAG_01&horizon=3")[0]
    assert len(item["series"]) == 12 + 3
    assert item["series"][0]["period"] == "2025-12"
    assert item["series"][11]["period"] == "2026-11"  # last CLOSED month


def test_history_values_are_capped_and_reproducible():
    first = _items(CENTRAL, "?store_id=MAG_01&horizon=1")[0]
    second = _items(CENTRAL, "?store_id=MAG_01&horizon=1")[0]
    assert first == second
    assert all(point["actual"] is not None for point in first["series"][:12])


# ---------- Meta and traceability ----------
def test_meta_carries_date_sources_and_rules():
    r = client.get("/api/v1/forecasts?store_id=MAG_01&horizon=1", headers=_headers(CENTRAL))
    meta = r.json()["meta"]
    assert meta["data_date"] == "2026-12-09"
    assert meta["rules_version"] == "1.1"
    assert "mouvements_stocks.csv" in meta["sources"]
    assert "stocks_magasins.csv" not in meta["sources"]  # not read without a category filter


def test_meta_lists_the_stock_file_when_category_filter_reads_it():
    r = client.get(
        "/api/v1/forecasts?store_id=MAG_01&category=AUTO&horizon=1",
        headers=_headers(CENTRAL),
    )
    assert "stocks_magasins.csv" in r.json()["meta"]["sources"]


def test_method_is_declared_on_every_forecast():
    for item in _items(CENTRAL, "?store_id=MAG_01"):
        assert item["method"] == "moyenne_mobile_24_mois_ecretee"


def test_rules_endpoint_publishes_the_forecast_formulas():
    r = client.get("/api/v1/config/rules", headers=_headers(CENTRAL))
    assert r.status_code == 200
    expressions = {f["name"]: f["expression"] for f in r.json()["formulas"]}
    assert "forecast_mu" in expressions
    assert "24 mois" in expressions["forecast_mu"]
    assert expressions["forecast_value"] == "forecast_mu * horizon_months"
    assert "MAD" in expressions["forecast_interval"]


# ---------- Errors and scope ----------
def test_horizon_outside_the_enum_is_rejected():
    r = client.get("/api/v1/forecasts?horizon=2", headers=_headers(CENTRAL))
    assert r.status_code == 422
    assert r.json()["code"] == "invalid_horizon"


def test_unknown_part_answers_404():
    r = client.get("/api/v1/parts/REF-INEXISTANTE/forecast", headers=_headers(CENTRAL))
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_store_manager_is_scoped_to_his_own_store():
    items = _items(MANAGER)
    assert {item["scope"]["store_id"] for item in items} == {"MAG_01"}
    r = client.get("/api/v1/forecasts?store_id=MAG_02", headers=_headers(MANAGER))
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden_scope"


def test_route_requires_authentication():
    assert client.get("/api/v1/forecasts").status_code == 401


# ---------- Engine usable outside HTTP (Oreus agent) ----------
def test_pure_entry_point_runs_without_http():
    result = forecast(["MAG_01"], None, None, 3, store.data_date())
    assert result.horizon_months == 3
    assert result.forecasted_quantity == pytest.approx(115.25)
    assert result.forecasted_quantity == pytest.approx(
        _by_horizon(_items(CENTRAL, "?store_id=MAG_01"), 3)["forecasted_quantity"]
    )


def test_pure_entry_point_consolidated_scope_has_no_store_id():
    result = forecast([], None, None, 1, store.data_date())
    assert result.scope.store_id is None
    assert result.forecasted_quantity == pytest.approx(71.875)


def test_forbidden_horizon_raises_from_the_pure_engine():
    from app.errors import ApiError

    with pytest.raises(ApiError) as error:
        forecast(["MAG_01"], None, None, 12, store.data_date())
    assert error.value.status_code == 422
