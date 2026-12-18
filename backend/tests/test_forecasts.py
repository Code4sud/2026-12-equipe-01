"""Forecast engine: anchored on the real dataset (PostgreSQL) and on the spec's reference values."""
from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.config import RULES_VERSION
from app.main import app
from app.persistence import db_store as store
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
    assert meta["rules_version"] == "1.2"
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


# ---------- Spec § 11: Calculation properties ----------
@pytest.mark.parametrize(
    "query",
    [
        "/api/v1/forecasts",
        "/api/v1/forecasts?store_id=MAG_01",
        "/api/v1/forecasts?store_id=MAG_02",
        "/api/v1/forecasts?store_id=MAG_03",
        "/api/v1/parts/0799-00057/forecast?store_id=MAG_01",
        "/api/v1/parts/0001-03098/forecast?store_id=MAG_02",
        "/api/v1/parts/1620-00428/forecast?store_id=MAG_02",
    ],
)
def test_forecast_is_linear_in_horizon_and_non_negative(query):
    r = client.get(query, headers=_headers(CENTRAL))
    assert r.status_code == 200
    items = r.json()["items"]
    assert [item["horizon_months"] for item in items] == [1, 3, 6]
    f1 = _by_horizon(items, 1)["forecasted_quantity"]
    for h in (1, 3, 6):
        item = _by_horizon(items, h)
        assert item["forecasted_quantity"] == pytest.approx(f1 * h, abs=1e-5)
        assert item["forecasted_quantity"] >= 0.0
        last = item["series"][-1]
        assert 0.0 <= last["low"] <= last["forecasted"] <= last["high"]


def test_capping_limits_the_1923_spike_to_10_units():
    """MAG_02 / 1340-00393 has a 1,923 u outbound on 2026-05-29; capped at 10 u -> mu = 10/24."""
    r = client.get(
        "/api/v1/parts/1340-00393/forecast?store_id=MAG_02",
        headers=_headers(CENTRAL),
    )
    assert r.status_code == 200
    items = r.json()["items"]
    assert _by_horizon(items, 1)["forecasted_quantity"] == pytest.approx(10.0 / 24.0, abs=1e-6)
    assert _by_horizon(items, 6)["forecasted_quantity"] == pytest.approx(10.0 / 4.0, abs=1e-6)
    assert "écrêté" in _by_horizon(items, 1)["reliability_reason"]

    # Exact capped window sums (483, 922, 320, 1725) vs uncapped (MAG_02 would be 2513/24 = 104.708).
    assert forecast(["MAG_02"], None, None, 1, store.data_date()).forecasted_quantity == pytest.approx(
        483.0 / 24.0, abs=1e-6
    )
    assert forecast(["MAG_01"], None, None, 1, store.data_date()).forecasted_quantity == pytest.approx(
        922.0 / 24.0, abs=1e-6
    )
    assert forecast(["MAG_03"], None, None, 1, store.data_date()).forecasted_quantity == pytest.approx(
        320.0 / 24.0, abs=1e-6
    )
    assert forecast([], None, None, 1, store.data_date()).forecasted_quantity == pytest.approx(
        1725.0 / 24.0, abs=1e-6
    )


def test_current_month_movements_do_not_enter_the_window(monkeypatch):
    """A synthetic SORTIE dated December 2026 (current incomplete month) must not move mu."""
    baseline = forecast(["MAG_01"], "0799-00057", None, 1, store.data_date())
    original = store.load_movements()
    synthetic = store.MovementRow(
        movement_id="SYNTH-DEC-2026",
        store_id="MAG_01",
        part_id="0799-00057",
        movement_type="SORTIE",
        quantity=8.0,
        movement_date=date(2026, 12, 5),
    )
    monkeypatch.setattr(store, "load_movements", lambda: original + (synthetic,))
    after = forecast(["MAG_01"], "0799-00057", None, 1, store.data_date())
    assert after.forecasted_quantity == baseline.forecasted_quantity
    assert after.series == baseline.series


def test_entree_movements_in_window_do_not_change_any_forecast(monkeypatch):
    """An extra ENTREE movement inside the 24-month window must be ignored."""
    baseline_store = forecast(["MAG_01"], None, None, 3, store.data_date())
    baseline_part = forecast(["MAG_01"], "0799-00057", None, 3, store.data_date())
    original = store.load_movements()
    synthetic = store.MovementRow(
        movement_id="SYNTH-ENTREE",
        store_id="MAG_01",
        part_id="0799-00057",
        movement_type="ENTREE",
        quantity=500.0,
        movement_date=date(2026, 10, 15),
    )
    monkeypatch.setattr(store, "load_movements", lambda: original + (synthetic,))
    assert forecast(["MAG_01"], None, None, 3, store.data_date()) == baseline_store
    assert forecast(["MAG_01"], "0799-00057", None, 3, store.data_date()) == baseline_part


# ---------- Spec § 10 & § 11: Intervals & MAD floor ----------
@pytest.mark.parametrize(
    "horizon, expected_low, expected_high",
    [
        (1, 22.8, 54.0),
        (3, 82.9, 147.6),
        (6, 179.7, 281.3),
    ],
)
def test_mag01_interval_bounds_match_spec(horizon, expected_low, expected_high):
    item = _by_horizon(_items(CENTRAL, "?store_id=MAG_01"), horizon)
    last = item["series"][-1]
    assert last["low"] == pytest.approx(expected_low, abs=0.05)
    assert last["high"] == pytest.approx(expected_high, abs=0.05)


@pytest.mark.parametrize(
    "horizon, expected_low, expected_high",
    [
        (1, 0.08, 1.58),
        (3, 0.94, 4.06),
        (6, 2.55, 7.45),
    ],
)
def test_mad_floor_produces_non_zero_interval_on_flat_series(horizon, expected_low, expected_high):
    """MAG_02 / 1620-00428 has MAD = 0; the 0.5 u floor keeps the interval non-degenerate."""
    r = client.get(
        f"/api/v1/parts/1620-00428/forecast?store_id=MAG_02&horizon={horizon}",
        headers=_headers(CENTRAL),
    )
    assert r.status_code == 200
    last = r.json()["items"][0]["series"][-1]
    assert last["low"] == pytest.approx(expected_low, abs=0.05)
    assert last["high"] == pytest.approx(expected_high, abs=0.05)


# ---------- Spec § 10.4, 10.5 & § 11: Reliability & distribution ----------
@pytest.mark.parametrize(
    "part_id, store_id, expected_h1, expected_low_h1, expected_high_h1, expected_low_h6, expected_high_h6",
    [
        ("0799-00057", "MAG_01", 4.50, 2.28, 6.72, 19.74, 34.26),
        ("0001-03098", "MAG_02", 3.708333, 1.48, 5.93, 14.99, 29.51),
        ("0799-00057-EQ1", "MAG_03", 0.50, 0.00, 1.61, 0.00, 6.63),
    ],
)
def test_three_high_reliability_part_series_match_spec(
    part_id,
    store_id,
    expected_h1,
    expected_low_h1,
    expected_high_h1,
    expected_low_h6,
    expected_high_h6,
):
    r = client.get(
        f"/api/v1/parts/{part_id}/forecast?store_id={store_id}",
        headers=_headers(CENTRAL),
    )
    assert r.status_code == 200
    items = r.json()["items"]
    for h in (1, 3, 6):
        assert _by_horizon(items, h)["reliability"] == "HIGH"
    h1 = _by_horizon(items, 1)
    h6 = _by_horizon(items, 6)
    assert h1["forecasted_quantity"] == pytest.approx(expected_h1, abs=1e-6)
    assert h1["series"][-1]["low"] == pytest.approx(expected_low_h1, abs=0.05)
    assert h1["series"][-1]["high"] == pytest.approx(expected_high_h1, abs=0.05)
    assert h6["series"][-1]["low"] == pytest.approx(expected_low_h6, abs=0.05)
    assert h6["series"][-1]["high"] == pytest.approx(expected_high_h6, abs=0.05)


def test_low_counterexample_mag03_0170_01224_matches_spec():
    r = client.get(
        "/api/v1/parts/0170-01224/forecast?store_id=MAG_03",
        headers=_headers(CENTRAL),
    )
    assert r.status_code == 200
    items = r.json()["items"]
    expected = {
        1: (8.0 / 24.0, 0.00, 1.08),
        3: (1.00, 0.00, 2.56),
        6: (2.00, 0.00, 4.45),
    }
    for h, (qty, lo, hi) in expected.items():
        item = _by_horizon(items, h)
        assert item["reliability"] == "LOW"
        assert item["forecasted_quantity"] == pytest.approx(qty, abs=1e-6)
        assert item["series"][-1]["low"] == pytest.approx(lo, abs=0.05)
        assert item["series"][-1]["high"] == pytest.approx(hi, abs=0.05)


def test_global_reliability_distribution_and_density_downgrade_guard():
    """Lock the 4,414-series distribution and guard that density downgrades actually fire."""
    data_dt = store.data_date()
    series_keys = sorted(store.outbound_months().keys())
    assert len(series_keys) == 4414

    counts = {1: {"HIGH": 0, "MEDIUM": 0, "LOW": 0}, 3: {"HIGH": 0, "MEDIUM": 0, "LOW": 0}, 6: {"HIGH": 0, "MEDIUM": 0, "LOW": 0}}
    downgraded = {1: 0, 3: 0, 6: 0}

    for store_id, part_id in series_keys:
        window = forecast_service._collect([store_id], part_id, None, data_dt)
        for h in (1, 3, 6):
            base, applied = forecast_service._reliability(
                window.depth_months, window.active_months, window.events, h
            )
            counts[h][applied.value] += 1
            if applied is not base:
                downgraded[h] += 1

    # Guard: density clause must downgrade at least one series (11 at h=3, 13 at h=6).
    assert downgraded[3] == 11
    assert downgraded[6] == 13

    # Global distribution locked per spec § 4.2 & § 11.10.
    assert counts[1] == {"HIGH": 3, "MEDIUM": 13, "LOW": 4398}
    assert counts[3] == {"HIGH": 3, "MEDIUM": 2, "LOW": 4409}
    assert counts[6] == {"HIGH": 3, "MEDIUM": 0, "LOW": 4411}


def test_reliability_reason_is_never_none_and_carries_counters():
    for query in (
        "/api/v1/forecasts",
        "/api/v1/forecasts?store_id=MAG_01",
        "/api/v1/parts/0799-00057/forecast?store_id=MAG_01",
        "/api/v1/parts/1620-00428/forecast?store_id=MAG_02",
        "/api/v1/parts/0170-01224/forecast?store_id=MAG_03",
    ):
        r = client.get(query, headers=_headers(CENTRAL))
        assert r.status_code == 200
        for item in r.json()["items"]:
            reason = item["reliability_reason"]
            assert isinstance(reason, str) and reason
            assert "profondeur " in reason
            assert "mois non nul" in reason
            assert "événement" in reason


# ---------- Spec § 5 & § 11: Contract, edge cases & serialization ----------
def test_part_without_stock_line_returns_200_not_404():
    """Forecast depends only on outbound movements, never on stocks_magasins.csv."""
    movement_only = sorted(store.movement_part_ids() - store.known_part_ids())
    assert movement_only, "Expected movement-only parts in the dataset"
    part_id = movement_only[0]
    r = client.get(f"/api/v1/parts/{part_id}/forecast", headers=_headers(CENTRAL))
    assert r.status_code == 200
    items = r.json()["items"]
    assert [item["horizon_months"] for item in items] == [1, 3, 6]


def test_part_with_old_history_but_zero_in_window_returns_zero_and_low():
    """Historical depth alone never lifts reliability above LOW when window has 0 sorties."""
    data_dt = store.data_date()
    closed_24 = set(forecast_service._closed_months(data_dt, 24))
    old_only_pair = next(
        (store_id, part_id)
        for (store_id, part_id), per_month in sorted(store.outbound_months().items())
        if not any(period in closed_24 for period in per_month)
    )
    store_id, part_id = old_only_pair
    r = client.get(
        f"/api/v1/parts/{part_id}/forecast?store_id={store_id}",
        headers=_headers(CENTRAL),
    )
    assert r.status_code == 200
    for item in r.json()["items"]:
        assert item["forecasted_quantity"] == 0.0
        assert item["reliability"] == "LOW"


def test_part_route_enforces_auth_and_store_scope():
    assert client.get("/api/v1/parts/0799-00057/forecast").status_code == 401
    r = client.get(
        "/api/v1/parts/0799-00057/forecast?store_id=MAG_02",
        headers=_headers(MANAGER),
    )
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden_scope"


def test_forecast_serialization_and_meta_rules_version():
    r = client.get("/api/v1/forecasts?store_id=MAG_01", headers=_headers(CENTRAL))
    assert r.status_code == 200
    payload = r.json()
    assert payload["meta"]["rules_version"] == RULES_VERSION
    assert payload["meta"]["data_date"] == store.data_date().isoformat()

    required_fields = {
        "scope",
        "horizon_months",
        "forecasted_quantity",
        "reliability",
        "reliability_reason",
        "method",
        "series",
    }
    for item in payload["items"]:
        assert required_fields.issubset(item.keys())
        assert item["horizon_months"] in {1, 3, 6}
        assert item["reliability"] in {"HIGH", "MEDIUM", "LOW"}
        for point in item["series"]:
            assert {"period", "actual", "forecasted", "low", "high"}.issubset(point.keys())


# ---------- Spec § 11.7: Anti-regression backtest ----------
@pytest.mark.slow
def test_moving_average_beats_croston_and_exponential_smoothing_on_backtest():
    """Aggregate rolling-origin backtest at h=6: 24m moving average < ES(0.3) and Croston."""
    cap = store.outbound_cap(0.95)
    by_store: dict[str, dict[int, float]] = {}
    all_indices: set[int] = set()

    for (store_id, _part_id), per_month in store.outbound_months().items():
        store_series = by_store.setdefault(store_id, {})
        for period, quantities in per_month.items():
            idx = forecast_service._month_index(period)
            all_indices.add(idx)
            store_series[idx] = store_series.get(idx, 0.0) + sum(min(q, cap) for q in quantities)

    consolidated: dict[int, float] = {}
    for store_series in by_store.values():
        for idx, val in store_series.items():
            consolidated[idx] = consolidated.get(idx, 0.0) + val

    last_closed = forecast_service._month_index("2026-11")
    first_idx = min(all_indices)
    window = 24
    horizon = 6

    errors_ma: list[float] = []
    errors_es: list[float] = []
    errors_croston: list[float] = []

    for series in (*by_store.values(), consolidated):
        # Rolling origins where a full 24-month window and a 6-month target exist.
        for origin in range(first_idx + window - 1, last_closed - horizon + 1):
            history = [series.get(t, 0.0) for t in range(origin - window + 1, origin + 1)]
            actual_h6 = sum(series.get(origin + k, 0.0) for k in range(1, horizon + 1))

            # 1) 24-month simple moving average
            pred_ma = (sum(history) / window) * horizon

            # 2) Exponential smoothing (alpha = 0.3)
            level = history[0]
            for val in history[1:]:
                level = 0.3 * val + 0.7 * level
            pred_es = level * horizon

            # 3) Croston (alpha = 0.1)
            alpha = 0.1
            non_zero = [v for v in history if v > 0]
            if not non_zero:
                pred_croston = 0.0
            else:
                z = non_zero[0]
                p = 1.0
                q = 1
                first_seen = False
                for val in history:
                    if val > 0:
                        if not first_seen:
                            z = val
                            first_seen = True
                        else:
                            z = alpha * val + (1.0 - alpha) * z
                            p = alpha * q + (1.0 - alpha) * p
                        q = 1
                    else:
                        q += 1
                pred_croston = (z / max(p, 1.0)) * horizon

            errors_ma.append(abs(actual_h6 - pred_ma))
            errors_es.append(abs(actual_h6 - pred_es))
            errors_croston.append(abs(actual_h6 - pred_croston))

    mae_ma = sum(errors_ma) / len(errors_ma)
    mae_es = sum(errors_es) / len(errors_es)
    mae_croston = sum(errors_croston) / len(errors_croston)

    assert mae_ma < mae_es
    assert mae_ma < mae_croston

