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


def test_all_25_contract_operations_are_exposed():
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
        json={"identifiant": "demo_responsable", "mot_de_passe": "motdepasse_demo"},
    )
    assert r.status_code == 200
    token = r.json()["access_token"]
    profile = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
    assert profile.json()["id_magasin"] == "MAG_01"


def test_wrong_password_is_rejected():
    r = client.post(
        "/api/v1/auth/login",
        json={"identifiant": "demo_responsable", "mot_de_passe": "faux"},
    )
    assert r.status_code == 401


def test_protected_route_without_token():
    assert client.get("/api/v1/alerts").status_code == 401


def test_store_scope_isolation():
    token = client.post(
        "/api/v1/auth/login",
        json={"identifiant": "demo_responsable", "mot_de_passe": "motdepasse_demo"},
    ).json()["access_token"]
    r = client.get("/api/v1/alerts?id_magasin=MAG_02", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden_scope"


def test_stub_returns_501_with_error_shape():
    token = client.post(
        "/api/v1/auth/login",
        json={"identifiant": "demo_central", "mot_de_passe": "motdepasse_demo"},
    ).json()["access_token"]
    r = client.post(
        "/api/v1/cascade",
        headers={"Authorization": f"Bearer {token}"},
        json={"id_magasin": "MAG_01", "id_piece": "P000123", "quantite": 4},
    )
    assert r.status_code == 501
    assert r.json()["code"] == "not_implemented"
