"""Part lookup, transverse routes and proposals: anchored on the real CSVs."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import cascade as cascade_service
from app.services import proposals as proposals_service

client = TestClient(app)

CENTRAL = {"username": "demo_central", "password": "motdepasse_demo"}
MANAGER = {"username": "demo_mag01", "password": "motdepasse_demo"}
DONOR = {"username": "demo_mag03", "password": "motdepasse_demo"}
OTHER = {"username": "demo_mag02", "password": "motdepasse_demo"}


def _headers(creds: dict) -> dict:
    token = client.post("/api/v1/auth/login", json=creds).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _clean_stores():
    # In memory: the tests never write proposals or stock moves to the database.
    proposals_service.use_memory_store()
    cascade_service.clear_traces()
    proposals_service.clear_proposals()
    yield
    cascade_service.clear_traces()
    proposals_service.clear_proposals()


def _trace(creds: dict = CENTRAL, store_id: str = "MAG_01", quantity: int = 40) -> dict:
    r = client.post(
        "/api/v1/cascade",
        headers=_headers(creds),
        json={"store_id": store_id, "part_id": "0001-00207", "quantity": quantity},
    )
    assert r.status_code == 201
    return r.json()


# ---------- Transverse ----------
def test_stores_lists_the_three_referential_stores():
    r = client.get("/api/v1/stores", headers=_headers(CENTRAL))
    assert r.status_code == 200
    body = r.json()
    assert [s["store_id"] for s in body["items"]] == ["MAG_01", "MAG_02", "MAG_03"]
    assert body["meta"]["data_date"] == "2026-12-09"
    assert body["meta"]["rules_version"] == "1.2"


def test_store_manager_only_sees_his_own_store():
    r = client.get("/api/v1/stores", headers=_headers(MANAGER))
    assert r.status_code == 200
    assert [s["store_id"] for s in r.json()["items"]] == ["MAG_01"]


def test_freshness_gives_one_date_per_csv():
    r = client.get("/api/v1/meta/freshness", headers=_headers(CENTRAL))
    assert r.status_code == 200
    files = {item["file"]: item["data_date"] for item in r.json()["files"]}
    assert len(files) == 5
    assert files["stocks_magasins.csv"] == "2026-12-09"
    assert files["mouvements_stocks.csv"] == "2026-11-23"


def test_transverse_routes_require_a_token():
    assert client.get("/api/v1/stores").status_code == 401
    assert client.get("/api/v1/meta/freshness").status_code == 401


def test_routes_answer_503_when_database_is_down(monkeypatch):
    """No silent CSV fallback: an unreachable database surfaces as a 503."""
    from app.persistence import db_store

    monkeypatch.setenv("DATABASE_URL", "postgresql://stockia:stockia@127.0.0.1:1/stockia")
    db_store.clear_cache()
    try:
        r = client.get("/api/v1/stores", headers=_headers(CENTRAL))
        assert r.status_code == 503
        assert r.json()["code"] == "database_unavailable"
    finally:
        monkeypatch.undo()
        db_store.clear_cache()


# ---------- Parts ----------
def test_search_by_text_returns_paginated_results():
    r = client.get("/api/v1/parts/search?q=plaquette&page_size=3", headers=_headers(CENTRAL))
    assert r.status_code == 200
    body = r.json()
    assert body["pagination"]["page_size"] == 3
    assert body["pagination"]["total"] >= len(body["items"]) >= 1
    assert all("plaquette" in item["description"].lower() for item in body["items"])


def test_search_by_vehicle_filters_on_compatible_vehicles():
    r = client.get(
        "/api/v1/parts/search?vehicle_id=VEH_AUTO_13&page_size=200", headers=_headers(CENTRAL)
    )
    assert r.status_code == 200
    for item in r.json()["items"]:
        detail = client.get(f"/api/v1/parts/{item['part_id']}", headers=_headers(CENTRAL)).json()
        assert "VEH_AUTO_13" in detail["compatible_vehicle_ids"]


def test_search_joins_store_stock_only_when_store_is_given():
    without = client.get("/api/v1/parts/search?q=0001-00207", headers=_headers(CENTRAL)).json()
    assert without["items"][0]["available_stock"] is None
    with_store = client.get(
        "/api/v1/parts/search?q=0001-00207&store_id=MAG_01", headers=_headers(CENTRAL)
    ).json()
    assert with_store["items"][0]["available_stock"] == 26.0


def test_search_pagination_starts_at_one_and_rejects_zero():
    assert client.get("/api/v1/parts/search?page=0", headers=_headers(CENTRAL)).status_code == 422


def test_store_manager_search_defaults_to_his_store_and_refuses_another():
    r = client.get("/api/v1/parts/search?q=0001-00207", headers=_headers(MANAGER))
    assert r.json()["items"][0]["available_stock"] == 26.0
    assert (
        client.get("/api/v1/parts/search?store_id=MAG_02", headers=_headers(MANAGER)).status_code
        == 403
    )


def test_part_sheet_exposes_stock_and_vehicles():
    r = client.get("/api/v1/parts/0001-00207?store_id=MAG_01", headers=_headers(CENTRAL))
    assert r.status_code == 200
    body = r.json()
    assert body["part_id"] == "0001-00207"
    assert body["equivalence_id"] == "EQ_0021"
    assert body["manufacturer_type"] == "OEM"
    assert body["compatible_vehicle_ids"] == ["VEH_AUTO_13", "VEH_AUTO_19"]
    assert body["stock"]["available_stock"] == 26.0
    assert body["stock"]["min_threshold"] == 13.0
    assert body["meta"]["rules_version"] == "1.2"


def test_part_sheet_without_stock_in_that_store_has_null_stock():
    r = client.get("/api/v1/parts/0001-00207?store_id=MAG_02", headers=_headers(CENTRAL))
    assert r.status_code == 200
    assert r.json()["stock"] is None or r.json()["stock"]["available_stock"] == 0.0


def test_part_sheet_unknown_is_404():
    r = client.get("/api/v1/parts/P000123", headers=_headers(CENTRAL))
    assert r.status_code == 404
    assert r.json()["code"] == "part_not_found"


def test_equivalents_lists_oem_before_aftermarket():
    r = client.get("/api/v1/parts/0001-00207/equivalents", headers=_headers(CENTRAL))
    assert r.status_code == 200
    body = r.json()
    assert body["equivalence_id"] == "EQ_0021"
    assert [p["part_id"] for p in body["parts"]] == ["0001-00207", "0001-00207-EQ1"]
    assert [p["manufacturer_type"] for p in body["parts"]] == ["OEM", "AFTERMARKET"]


def test_equivalents_unknown_part_is_404():
    r = client.get("/api/v1/parts/P000123/equivalents", headers=_headers(CENTRAL))
    assert r.status_code == 404


# ---------- Proposals ----------
def test_create_proposal_copies_quantity_and_cost_from_the_trace():
    trace = _trace()
    r = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": trace["trace_id"], "option": "transfer", "source_id": "MAG_03",
              "comment": "Besoin atelier moto"},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "pending"
    assert body["type"] == "transfer"
    assert body["requesting_store_id"] == "MAG_01"
    assert body["part_id"] == "0001-00207"
    assert body["quantity"] == 14.0
    assert body["total_cost_excl_tax"] == 15.5
    assert body["savings_vs_purchase_excl_tax"] == 327.78
    assert body["lead_time_gain_days"] == 3.0
    assert body["history"][0]["event"] == "created"
    assert body["history"][0]["comment"] == "Besoin atelier moto"


def test_create_proposal_unknown_trace_is_404():
    r = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": "tr_does_not_exist", "option": "transfer", "source_id": "MAG_03"},
    )
    assert r.status_code == 404
    assert r.json()["code"] == "trace_not_found"


def test_create_proposal_refuses_a_source_absent_from_the_trace():
    trace = _trace()
    r = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": trace["trace_id"], "option": "transfer", "source_id": "MAG_99"},
    )
    assert r.status_code == 422
    assert r.json()["code"] == "source_not_in_trace"


def test_proposal_is_readable_and_scoped_to_the_store():
    trace = _trace()
    created = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": trace["trace_id"], "option": "transfer", "source_id": "MAG_03"},
    ).json()
    url = f"/api/v1/proposals/{created['proposal_id']}"
    assert client.get(url, headers=_headers(CENTRAL)).json() == created
    assert client.get(url, headers=_headers(MANAGER)).status_code == 200
    other = _trace(CENTRAL, "MAG_02", 4)
    foreign = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": other["trace_id"], "option": "transfer", "source_id": "MAG_03"},
    )
    if foreign.status_code == 201:
        assert (
            client.get(
                f"/api/v1/proposals/{foreign.json()['proposal_id']}", headers=_headers(MANAGER)
            ).status_code
            == 403
        )


def test_validate_proposal_is_a_human_decision_and_traceable():
    trace = _trace()
    created = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": trace["trace_id"], "option": "transfer", "source_id": "MAG_03"},
    ).json()
    pid = created["proposal_id"]
    r = client.post(
        f"/api/v1/proposals/{pid}/validate",
        headers=_headers(CENTRAL),
        json={"comment": "Validé en comité"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved"
    assert body["decided_by"] == "demo_central"
    assert body["decided_at"] is not None
    assert body["decision_comment"] == "Validé en comité"
    assert [h["event"] for h in body["history"]] == ["created", "approved"]


def test_validate_proposal_accepts_no_body():
    trace = _trace()
    created = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": trace["trace_id"], "option": "transfer", "source_id": "MAG_03"},
    ).json()
    r = client.post(f"/api/v1/proposals/{created['proposal_id']}/validate", headers=_headers(CENTRAL))
    assert r.status_code == 200
    assert r.json()["status"] == "approved"
    assert r.json()["history"][-1]["comment"] is None


def test_decided_proposal_cannot_be_decided_again():
    trace = _trace()
    created = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": trace["trace_id"], "option": "transfer", "source_id": "MAG_03"},
    ).json()
    pid = created["proposal_id"]
    client.post(f"/api/v1/proposals/{pid}/validate", headers=_headers(CENTRAL))
    again = client.post(f"/api/v1/proposals/{pid}/validate", headers=_headers(CENTRAL))
    assert again.status_code == 409
    assert again.json()["code"] == "proposal_already_decided"
    rejected = client.post(
        f"/api/v1/proposals/{pid}/reject", headers=_headers(CENTRAL), json={"comment": "Trop tard"}
    )
    assert rejected.status_code == 409


def test_reject_proposal_requires_a_comment():
    trace = _trace()
    created = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": trace["trace_id"], "option": "transfer", "source_id": "MAG_03"},
    ).json()
    pid = created["proposal_id"]
    empty = client.post(f"/api/v1/proposals/{pid}/reject", headers=_headers(CENTRAL), json={"comment": ""})
    assert empty.status_code == 422
    blank = client.post(f"/api/v1/proposals/{pid}/reject", headers=_headers(CENTRAL), json={"comment": "   "})
    assert blank.status_code == 400
    assert blank.json()["code"] == "comment_required"
    ok = client.post(
        f"/api/v1/proposals/{pid}/reject",
        headers=_headers(CENTRAL),
        json={"comment": "Magasin finalement couvert par un autre canal"},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "rejected"
    assert [h["event"] for h in ok.json()["history"]] == ["created", "rejected"]


def test_unknown_proposal_is_404():
    r = client.get("/api/v1/proposals/pr_does_not_exist", headers=_headers(CENTRAL))
    assert r.status_code == 404
    assert r.json()["code"] == "proposal_not_found"


def test_supplier_order_proposal_uses_the_offer_prices():
    """A trace with no donor lands on supplier_order: the proposal takes the offer."""
    trace = _trace(CENTRAL, "MAG_01", 40)
    offer = next(level for level in trace["levels"] if level["level"] == 3)["offers"][0]
    r = client.post(
        "/api/v1/proposals",
        headers=_headers(CENTRAL),
        json={"trace_id": trace["trace_id"], "option": "supplier_order",
              "source_id": offer["supplier_id"]},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["type"] == "supplier_order"
    assert body["total_cost_excl_tax"] == offer["total_price_excl_tax"]
    assert body["quantity"] == offer["ordered_quantity"]


# ---------- Transfer requests between stores ----------
def _transfer_request(creds: dict = MANAGER) -> dict:
    trace = _trace(creds)
    r = client.post(
        "/api/v1/proposals",
        headers=_headers(creds),
        json={"trace_id": trace["trace_id"], "option": "transfer", "source_id": "MAG_03"},
    )
    assert r.status_code == 201
    return r.json()


def test_transfer_request_reaches_the_donor_store_inbox():
    created = _transfer_request()
    incoming = client.get("/api/v1/proposals?box=incoming", headers=_headers(DONOR)).json()
    assert [p["proposal_id"] for p in incoming["items"]] == [created["proposal_id"]]
    assert incoming["pending_incoming"] == 1
    outgoing = client.get("/api/v1/proposals?box=outgoing", headers=_headers(MANAGER)).json()
    assert [p["proposal_id"] for p in outgoing["items"]] == [created["proposal_id"]]
    assert outgoing["pending_incoming"] == 0
    # A store outside the transfer sees nothing of it.
    assert client.get("/api/v1/proposals", headers=_headers(OTHER)).json()["items"] == []
    url = f"/api/v1/proposals/{created['proposal_id']}"
    assert client.get(url, headers=_headers(DONOR)).status_code == 200
    assert client.get(url, headers=_headers(OTHER)).status_code == 403


def test_only_the_donor_store_decides_a_transfer_and_approval_moves_stock():
    created = _transfer_request()
    pid = created["proposal_id"]
    own = client.post(f"/api/v1/proposals/{pid}/validate", headers=_headers(MANAGER))
    assert own.status_code == 403
    assert client.post(f"/api/v1/proposals/{pid}/validate", headers=_headers(OTHER)).status_code == 403
    assert proposals_service._STORE.applied_transfers == []

    r = client.post(
        f"/api/v1/proposals/{pid}/validate", headers=_headers(DONOR), json={"comment": "OK, départ demain"}
    )
    assert r.status_code == 200
    assert r.json()["status"] == "approved"
    assert r.json()["decided_by"] == "demo_mag03"
    applied = proposals_service._STORE.applied_transfers
    assert [(p.source_id, p.requesting_store_id, p.part_id, p.quantity) for p in applied] == [
        ("MAG_03", "MAG_01", "0001-00207", 14.0)
    ]
    assert client.get("/api/v1/proposals?box=incoming", headers=_headers(DONOR)).json()[
        "pending_incoming"
    ] == 0


def test_donor_store_can_refuse_a_transfer_without_moving_stock():
    created = _transfer_request()
    r = client.post(
        f"/api/v1/proposals/{created['proposal_id']}/reject",
        headers=_headers(DONOR),
        json={"comment": "Pièces réservées pour un chantier"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"
    assert proposals_service._STORE.applied_transfers == []
