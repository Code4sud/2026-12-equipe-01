"""Contract tests: stubs match openapi.yaml, and security behaves as specified."""
from __future__ import annotations

import yaml
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _ops(spec: dict) -> dict:
    out = {}
    for path, item in spec.get("paths", {}).items():
        for method, op in item.items():
            if method in ("get", "post", "put", "patch", "delete"):
                out[(method.upper(), path.removeprefix("/api/v1"))] = op
    return out


def test_contract_operations_are_exposed():
    with open("../openapi.yaml", encoding="utf-8") as fh:
        contract = _ops(yaml.safe_load(fh))
    served = _ops(app.openapi())
    assert set(contract) == set(served)
    assert {k: v.get("operationId") for k, v in contract.items()} == {
        k: v.get("operationId") for k, v in served.items()
    }


def test_health_is_public_and_honest():
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "degraded"  # database not wired yet at this stage


def test_login_and_profile():
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "demo_mag01", "password": "motdepasse_demo"},
    )
    assert r.status_code == 200
    token = r.json()["access_token"]
    profile = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
    assert profile.json()["store_id"] == "MAG_01"


def test_one_manager_account_per_store():
    for store_id, other in (("MAG_01", "MAG_02"), ("MAG_02", "MAG_03"), ("MAG_03", "MAG_01")):
        login = "demo_" + store_id.lower().replace("_", "")
        r = client.post("/api/v1/auth/login", json={"username": login, "password": "motdepasse_demo"})
        assert r.status_code == 200
        user = r.json()["user"]
        assert user["role"] == "store_manager" and user["store_id"] == store_id
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert client.get(f"/api/v1/alerts?store_id={other}", headers=headers).status_code == 403


def test_wrong_password_is_rejected():
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "demo_mag01", "password": "faux"},
    )
    assert r.status_code == 401


def test_protected_route_without_token():
    assert client.get("/api/v1/alerts").status_code == 401


def test_store_scope_isolation():
    token = client.post(
        "/api/v1/auth/login",
        json={"username": "demo_mag01", "password": "motdepasse_demo"},
    ).json()["access_token"]
    r = client.get("/api/v1/alerts?store_id=MAG_02", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden_scope"


def test_stub_returns_501_with_error_shape():
    """Routes not implemented yet keep the contract error shape."""
    token = client.post(
        "/api/v1/auth/login",
        json={"username": "demo_central", "password": "motdepasse_demo"},
    ).json()["access_token"]
    r = client.post(
        "/api/v1/assistant/conversations",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 501
    assert r.json()["code"] == "not_implemented"
