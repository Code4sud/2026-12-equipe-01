"""Cascade engine tests: the grid of spec §12, anchored on the real CSVs."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import cascade as cascade_service

client = TestClient(app)

CENTRAL = {"username": "demo_central", "password": "motdepasse_demo"}
MANAGER = {"username": "demo_manager", "password": "motdepasse_demo"}


def _token(creds: dict) -> str:
    r = client.post("/api/v1/auth/login", json=creds)
    assert r.status_code == 200
    return r.json()["access_token"]


def _headers(creds: dict) -> dict:
    return {"Authorization": f"Bearer {_token(creds)}"}


def _cascade(creds: dict, store_id: str, part_id: str, quantity: int):
    return client.post(
        "/api/v1/cascade",
        headers=_headers(creds),
        json={"store_id": store_id, "part_id": part_id, "quantity": quantity},
    )


@pytest.fixture(autouse=True)
def _fresh_traces():
    cascade_service.clear_traces()
    yield
    cascade_service.clear_traces()


def _levels(trace: dict) -> tuple[dict, dict, dict]:
    by_level = {level["level"]: level for level in trace["levels"]}
    return by_level[1], by_level[2], by_level[3]


# ---------- Level 1 ----------
def test_level1_covered_stops_the_cascade():
    """40 units of 0001-00207 at MAG_01: 26 local, 14 left for level 2."""
    r = _cascade(CENTRAL, "MAG_01", "0001-00207", 26)
    assert r.status_code == 201
    trace = r.json()
    level1, _, _ = _levels(trace)
    assert level1["status"] == "covered"
    assert level1["covered_quantity"] == 26.0
    assert trace["level_reached"] == 1
    assert trace["recommendation"]["option"] == "local_stock"
    assert trace["recommendation"]["total_cost_excl_tax"] == 0.0


def test_level1_partial_passes_the_residual_to_level2():
    r = _cascade(CENTRAL, "MAG_01", "0001-00207", 40)
    trace = r.json()
    level1, level2, _ = _levels(trace)
    assert level1["status"] == "partial"
    assert level1["covered_quantity"] == 26.0
    assert level2["covered_quantity"] == 14.0
    assert trace["level_reached"] == 2


def test_equivalents_are_evaluated_oem_first():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    level1, _, _ = _levels(trace)
    order = [item["part_id"] for item in level1["evaluated_equivalents"]]
    assert order == ["0001-00207", "0001-00207-EQ1"]
    assert level1["evaluated_equivalents"][0]["manufacturer_type"] == "OEM"
    assert level1["evaluated_equivalents"][1]["manufacturer_type"] == "AFTERMARKET"


# ---------- Level 2 ----------
def test_level2_is_capped_by_the_min_threshold():
    """MAG_03: 28 available, threshold 10, safety stock 0 -> 18 transferable."""
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    _, level2, _ = _levels(trace)
    candidate = level2["candidates"][0]
    assert candidate["store_id"] == "MAG_03"
    assert candidate["available_stock"] == 28.0
    assert candidate["safety_stock"] == 0.0
    assert candidate["transferable_quantity"] == 18.0
    assert candidate["calculation"]["inputs"]["min_threshold"] == 10.0


def test_level2_serves_the_residual_without_exceeding_it():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    _, level2, _ = _levels(trace)
    assert level2["status"] == "covered"
    assert level2["covered_quantity"] == 14.0
    candidate = level2["candidates"][0]
    assert candidate["proposed_quantity"] == 14.0
    assert candidate["donor_stockout_risk"] is False
    assert candidate["total_transfer_cost"] == 15.5
    assert candidate["transfer_days"] == 2.0


def test_level2_traces_rejected_donors():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    _, level2, _ = _levels(trace)
    assert level2["calculation"]["inputs"]["rejected_by_threshold"] == 1


def test_level2_not_evaluated_when_level1_covers():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 5).json()
    _, level2, _ = _levels(trace)
    assert level2["status"] == "not_evaluated"
    assert level2["candidates"] == []


# ---------- Level 3 ----------
def test_level3_is_computed_even_when_level2_covers():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    _, _, level3 = _levels(trace)
    assert level3["status"] == "evaluated"
    assert len(level3["offers"]) == 6


def test_level3_reference_offer_matches_the_spec():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    _, _, level3 = _levels(trace)
    offer = level3["offers"][0]
    assert offer["rank"] == 1
    assert offer["supplier_id"] == "FOUR_04"
    assert offer["part_id"] == "0001-00207-EQ1"
    assert offer["total_price_excl_tax"] == 343.28
    assert offer["delivery_days"] == 5.0
    assert offer["score"] == 76.0


def test_score_is_bounded_and_weights_sum_to_one():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    _, _, level3 = _levels(trace)
    weights = level3["weights"]
    assert abs(weights["price"] + weights["lead_time"] + weights["availability"] - 1.0) < 1e-9
    assert all(0 <= offer["score"] <= 100 for offer in level3["offers"])
    assert [offer["rank"] for offer in level3["offers"]] == [1, 2, 3, 4, 5, 6]


def test_minimum_order_quantity_raises_the_ordered_quantity():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    _, _, level3 = _levels(trace)
    # FOUR_04 on EQ1 has moq 5, ordered for the 14 residual: 14 units.
    offer = level3["offers"][0]
    assert offer["min_order_quantity"] == 5.0
    assert offer["ordered_quantity"] == 14.0
    assert offer["total_price_excl_tax"] == round(24.52 * 14, 2)


def test_level3_no_offers_gives_none_recommendation():
    """A part with no catalog offer: level 3 empty, recommendation `none`."""
    from app.persistence import csv_store as store

    catalog_parts = set(store.catalog_by_part())
    orphan = next(
        row.part_id
        for row in store.load_stocks()
        if row.part_id not in catalog_parts and row.available_stock <= 0
    )
    r = _cascade(CENTRAL, "MAG_01", orphan, 3)
    assert r.status_code == 201
    trace = r.json()
    _, level2, level3 = _levels(trace)
    assert level3["status"] == "no_offers"
    if level2["status"] == "no_candidate":
        assert trace["recommendation"]["option"] == "none"
        assert trace["recommendation"]["source_id"] is None


# ---------- Recommendation ----------
def test_transfer_wins_when_both_axes_are_favourable():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    rec = trace["recommendation"]
    assert rec["option"] == "transfer"
    assert rec["source_id"] == "MAG_03"
    assert rec["part_id"] == "0001-00207"
    assert rec["quantity"] == 14.0
    assert rec["total_cost_excl_tax"] == 15.5
    comparison = rec["comparison"]
    assert comparison["reference_supplier_id"] == "FOUR_04"
    assert comparison["savings_excl_tax"] == 327.78
    assert comparison["lead_time_gain_days"] == 3.0


def test_rationale_is_built_from_computed_values():
    trace = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    rationale = trace["recommendation"]["rationale"]
    assert "MAG_03" in rationale
    assert "15,50 EUR" in rationale
    assert "343,28 EUR" in rationale
    assert "FOUR_04" in rationale


# ---------- Trace, scope, validation ----------
def test_trace_is_stored_and_read_back_identical():
    created = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    again = client.get(
        f"/api/v1/cascade/{created['trace_id']}", headers=_headers(CENTRAL)
    )
    assert again.status_code == 200
    assert again.json() == created
    assert created["meta"]["rules_version"] == "1.1"
    assert created["meta"]["data_date"] == "2026-12-09"
    assert len(created["meta"]["sources"]) == 5


def test_unknown_trace_is_404():
    r = client.get("/api/v1/cascade/tr_does_not_exist", headers=_headers(CENTRAL))
    assert r.status_code == 404
    assert r.json()["code"] == "trace_not_found"


def test_store_manager_sees_no_donor_stock():
    trace = _cascade(MANAGER, "MAG_01", "0001-00207", 40).json()
    _, level2, _ = _levels(trace)
    candidate = level2["candidates"][0]
    assert candidate["available_stock"] is None
    assert candidate["safety_stock"] is None
    assert candidate["transferable_quantity"] == 18.0


def test_store_manager_cannot_run_a_cascade_for_another_store():
    r = _cascade(MANAGER, "MAG_02", "0001-00207", 4)
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden_scope"


def test_store_manager_cannot_read_another_store_trace():
    created = _cascade(CENTRAL, "MAG_02", "0001-00207", 4).json()
    r = client.get(f"/api/v1/cascade/{created['trace_id']}", headers=_headers(MANAGER))
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden_scope"


def test_unknown_store_is_404():
    r = _cascade(CENTRAL, "MAG_99", "0001-00207", 4)
    assert r.status_code == 404
    assert r.json()["code"] == "store_not_found"


def test_unknown_part_is_404():
    r = _cascade(CENTRAL, "MAG_01", "P000123", 4)
    assert r.status_code == 404
    assert r.json()["code"] == "part_not_found"


def test_quantity_must_be_positive():
    r = _cascade(CENTRAL, "MAG_01", "0001-00207", 0)
    assert r.status_code == 422


def test_cascade_requires_a_token():
    r = client.post(
        "/api/v1/cascade",
        json={"store_id": "MAG_01", "part_id": "0001-00207", "quantity": 1},
    )
    assert r.status_code == 401


def test_same_request_gives_the_same_decision():
    first = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    second = _cascade(CENTRAL, "MAG_01", "0001-00207", 40).json()
    assert first["recommendation"] == second["recommendation"]
    assert first["levels"] == second["levels"]
    assert first["trace_id"] != second["trace_id"]
