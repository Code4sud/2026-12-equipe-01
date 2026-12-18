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


# ---------- Dormant stock (spec Jay/documents/stocks-dormants-spec, § 11-12) ----------

import re
from datetime import date

from app.persistence import db_store as store
from app.services import analytics


def _all_dormant(threshold=12, login="demo_central", **params):
    """Toute la population, page par page : les lignes de bord sont en queue de tri."""
    headers = _headers(login)
    items, page = [], 1
    while True:
        r = client.get(
            f"/api/v1/dormant-stock?threshold_months={threshold}&page_size=200&page={page}"
            + "".join(f"&{k}={v}" for k, v in params.items()),
            headers=headers,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        items.extend(body["items"])
        if not body["items"] or page * 200 >= body["pagination"]["total"]:
            return items, body
        page += 1


def _months_between(past: date, later: date) -> int:
    months = (later.year - past.year) * 12 + later.month - past.month
    if later.day < past.day:
        months -= 1
    return max(0, months)


def test_dormant_stock_respects_threshold():
    r = client.get("/api/v1/dormant-stock?threshold_months=24", headers=_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["threshold_months"] == 24
    assert all(item["months_without_outbound"] >= 24 for item in body["items"])
    values = [item["tied_up_value_excl_tax"] for item in body["items"]]
    assert values == sorted(values, reverse=True)


def test_dormant_conservation_and_composition():
    """§ 11.2 : aucune ligne comptée deux fois ni oubliée."""
    population, body = _all_dormant()
    positive = [row for row in store.load_stocks() if row.physical_stock > 0]
    assert len(positive) == 650
    assert 7 + len(population) == 650
    stock_value = sum(row.physical_stock * row.weighted_avg_cost_eur for row in positive)
    assert round(stock_value, 2) == 434976.99
    assert abs(13733.88 + body["total_value_excl_tax"] - 434976.99) <= 0.02

    bounded = [i for i in population if i["last_outbound_date"] is None]
    measured = [i for i in population if i["last_outbound_date"] is not None]
    assert len(measured) == 89
    assert len(bounded) == 554
    assert len(measured) + len(bounded) == body["pagination"]["total"]
    measured_value = sum(i["tied_up_value_excl_tax"] for i in measured)
    bounded_value = sum(i["tied_up_value_excl_tax"] for i in bounded)
    assert abs(measured_value - 45286.93) <= 0.02
    assert abs(bounded_value - 375956.18) <= 0.02
    assert abs(measured_value + bounded_value - body["total_value_excl_tax"]) <= 0.02


def test_dormant_threshold_totals():
    """§ 11.2 : les trois seuils, et le recoupement par magasin."""
    expected = {
        6: (646, 433658.40, {"MAG_01": (301, 186927.19), "MAG_02": (188, 87096.12), "MAG_03": (157, 159635.09)}),
        12: (643, 421243.11, {"MAG_01": (301, 186927.19), "MAG_02": (187, 84495.12), "MAG_03": (155, 149820.80)}),
        24: (638, 418727.00, {"MAG_01": (298, 184947.34), "MAG_02": (186, 84032.97), "MAG_03": (154, 149746.69)}),
    }
    for threshold, (total, value, by_store) in expected.items():
        body = client.get(
            f"/api/v1/dormant-stock?threshold_months={threshold}&page_size=1", headers=_headers()
        ).json()
        assert body["pagination"]["total"] == total, threshold
        assert abs(body["total_value_excl_tax"] - value) <= 0.02, threshold
        assert body["threshold_months"] == threshold
        for store_id, (count, store_value) in by_store.items():
            scoped = client.get(
                f"/api/v1/dormant-stock?threshold_months={threshold}&store_id={store_id}&page_size=1",
                headers=_headers(),
            ).json()
            assert scoped["pagination"]["total"] == count, (threshold, store_id)
            assert abs(scoped["total_value_excl_tax"] - store_value) <= 0.02, (threshold, store_id)


def test_dormant_threshold_boundaries_and_gaps():
    """§ 11.3-11.4 : égalité incluse, un mois près exclu, écarts de 3 et 5."""
    totals = {
        t: client.get(f"/api/v1/dormant-stock?threshold_months={t}&page_size=1", headers=_headers()).json()["pagination"]["total"]
        for t in (6, 12, 24)
    }
    assert totals[6] - totals[12] == 3
    assert totals[12] - totals[24] == 5

    twelve = {(i["store_id"], i["part_id"]) for i in _all_dormant(12)[0]}
    six = {(i["store_id"], i["part_id"]) for i in _all_dormant(6)[0]}
    assert ("MAG_01", "1240-00510") in twelve  # 12 mois révolus : inclus à l'égalité
    assert ("MAG_03", "0001-00397") not in twelve and ("MAG_03", "0001-00397") in six
    assert ("MAG_02", "1230-00209") not in twelve and ("MAG_02", "1230-00209") in six
    assert ("MAG_03", "0170-01224") not in twelve and ("MAG_03", "0170-01224") in six


def test_dormant_value_equals_quantity_times_cost():
    population, _ = _all_dormant()
    for item in population:
        assert item["tied_up_value_excl_tax"] == round(
            item["quantity"] * item["weighted_avg_cost_eur"], 2
        ), (item["store_id"], item["part_id"])


def test_dormant_top_rows_and_tie_order():
    """§ 11.3 : le quinté, et le 7e rang qui est la première mesure réelle."""
    population, _ = _all_dormant()
    top = population[:5]
    assert [(i["store_id"], i["part_id"]) for i in top] == [
        ("MAG_03", "0001-00408"),
        ("MAG_01", "0001-00408"),
        ("MAG_01", "0001-02095"),
        ("MAG_03", "0110-01115"),
        ("MAG_02", "0640-00123"),
    ]
    assert [i["tied_up_value_excl_tax"] for i in top] == [56026.74, 45215.61, 11885.25, 4309.93, 4125.96]
    assert abs(sum(i["tied_up_value_excl_tax"] for i in top) - 121563.49) <= 0.02
    assert all(i["last_outbound_date"] is None for i in top)
    assert all(i["months_without_outbound"] == 268 for i in top)

    seventh = population[6]
    assert (seventh["store_id"], seventh["part_id"]) == ("MAG_03", "0510-00242")
    assert seventh["category"] == "MOTO"
    assert seventh["last_outbound_date"] == "2012-05-15"
    assert seventh["months_without_outbound"] == 174
    assert seventh["tied_up_value_excl_tax"] == 3942.60


def test_dormant_floor_is_pinned():
    """§ 12.7 : le plancher = premier mouvement du pipeline, pas la date du jour."""
    population, _ = _all_dormant()
    first = min(mv.movement_date for mv in store.load_movements() if mv.movement_date)
    assert first == date(2004, 7, 13)
    reference = store.data_date()
    assert _months_between(first, reference) == 268
    bounded = [i for i in population if i["last_outbound_date"] is None]
    assert len(bounded) == 554
    assert all(i["months_without_outbound"] == 268 for i in bounded)
    assert len([i for i in population if i["months_without_outbound"] != 268]) == 89


def test_dormant_category_filter_and_no_missing_category():
    moto = client.get("/api/v1/dormant-stock?category=MOTO&page_size=1", headers=_headers()).json()
    auto = client.get("/api/v1/dormant-stock?category=AUTO&page_size=1", headers=_headers()).json()
    assert moto["pagination"]["total"] == 71
    assert abs(moto["total_value_excl_tax"] - 32168.59) <= 0.02
    assert auto["pagination"]["total"] == 572
    assert abs(auto["total_value_excl_tax"] - 389074.52) <= 0.02
    population, _ = _all_dormant()
    assert all(i["category"] in ("AUTO", "MOTO") for i in population)
    assert sum(1 for i in population if i["category"] is None) == 0


def test_dormant_redistribution_set():
    """§ 11.5 : six suggestions, 11 unités, 383,33 € d'achat évité, jamais vers soi."""
    population, _ = _all_dormant()
    suggestions = [i for i in population if i["redistribution"]]
    assert len(suggestions) == 6
    assert len([i for i in population if i["redistribution"] is not None]) == 6

    table = {
        ("MAG_03", "0001-00207"): ("MAG_02", 2),
        ("MAG_01", "0001-00207"): ("MAG_02", 2),
        ("MAG_01", "0499-00733"): ("MAG_02", 2),
        ("MAG_03", "0110-00005"): ("MAG_02", 2),
        ("MAG_01", "0001-03399"): ("MAG_03", 1),
        ("MAG_02", "0140-00142"): ("MAG_03", 2),
    }
    quantities, avoided = 0, 0.0
    for item in suggestions:
        key = (item["store_id"], item["part_id"])
        assert key in table, key
        target, proposed = table[key]
        assert item["redistribution"]["target_store_id"] == target
        assert item["redistribution"]["target_store_id"] != item["store_id"]
        match = re.search(r"cession possible de (\d+) unit", item["redistribution"]["reason"])
        assert match, item["redistribution"]["reason"]
        assert int(match.group(1)) == proposed
        quantities += proposed
        avoided += proposed * item["weighted_avg_cost_eur"]
    assert quantities == 11
    assert abs(avoided - 383.33) <= 0.02

    reasons = {item["redistribution"]["reason"] for item in suggestions}
    assert all("1 sorties" not in reason for reason in reasons)
    assert any(reason.startswith("5 sorties sur les 365 derniers jours à MAG_02") for reason in reasons)
    assert any(reason.startswith("1 sortie sur les 365 derniers jours à MAG_03") for reason in reasons)


def test_dormant_redistribution_respects_cessibility():
    """§ 12.12 : le cédant peut céder, chiffres annoncés vérifiables ligne à ligne."""
    population, _ = _all_dormant()
    suggestions = [i for i in population if i["redistribution"]]
    assert suggestions
    for item in suggestions:
        reason = item["redistribution"]["reason"]
        match = re.search(
            r"cessible (\d+), disponible (\d+), seuil (\d+)", reason
        )
        assert match, reason
        cessible, available, threshold = (int(g) for g in match.groups())
        assert cessible > 0
        assert cessible == available - threshold, reason
        assert item["quantity"] >= cessible


def test_dormant_redistribution_receiver_in_tension():
    """§ 12.13 : le receveur est sous max(stock de sécurité, seuil minimum)."""
    population, _ = _all_dormant()
    suggestions = [i for i in population if i["redistribution"]]
    assert suggestions
    reference = store.data_date()
    idx = analytics._index(reference)
    stocks = store.stock_pairs()
    shortest = store.shortest_delivery_days()
    for item in suggestions:
        target = item["redistribution"]["target_store_id"]
        group = idx.group_of.get(item["part_id"], [item["part_id"]])
        in_tension = False
        for part in group:
            row = stocks.get((target, part))
            available = row.available_stock if row else 0.0
            lead = shortest.get(part, 0.0)
            floor = max(
                analytics._safety_stock(idx, lead, target, part),
                row.min_threshold if row else 0.0,
            )
            if available < floor:
                in_tension = True
        assert in_tension, (item["store_id"], item["part_id"], target)


def test_dormant_redistribution_agrees_with_cascade():
    """§ 12.14 : la cascade ne rejette pas le cédant proposé pour capacité nulle."""
    population, _ = _all_dormant()
    suggestions = [i for i in population if i["redistribution"]]
    assert suggestions
    headers = _headers()
    for item in suggestions:
        target = item["redistribution"]["target_store_id"]
        trace = client.post(
            "/api/v1/cascade",
            headers=headers,
            json={"store_id": target, "part_id": item["part_id"], "quantity": 1},
        ).json()
        level2 = next(level for level in trace["levels"] if level["level"] == 2)
        assert level2["status"] != "no_candidate", (item["store_id"], item["part_id"], target)
        donor = next(
            (c for c in level2["candidates"] if c["store_id"] == item["store_id"]), None
        )
        if donor is not None:
            assert donor["transferable_quantity"] > 0, (item["store_id"], item["part_id"])


def test_dormant_physical_value_even_when_fully_reserved(monkeypatch):
    """§ 12.6 : une ligne tout réservée reste rendue, avec sa valeur physique."""
    original = store.load_stocks
    synthetic = store.StockRow(
        store_id="MAG_01",
        part_id="TST-00001",
        description="piece synthetique",
        category="AUTO",
        physical_stock=10.0,
        reserved_stock=10.0,
        min_threshold=2.0,
        weighted_avg_cost_eur=50.0,
        extraction_date=store.data_date(),
    )
    monkeypatch.setattr(store, "load_stocks", lambda: list(original()) + [synthetic])
    analytics._build_index.cache_clear()
    try:
        items = analytics.dormant(12, None, None, store.data_date())
        hit = [i for i in items if i.part_id == "TST-00001"]
        assert len(hit) == 1
        assert hit[0].tied_up_value_excl_tax == 500.0
        assert hit[0].redistribution is None
    finally:
        analytics._build_index.cache_clear()


def test_dormant_contract_and_security():
    """§ 12.16-20 : enum, jeton, périmètre, sources, pagination, champs requis."""
    for bad in (3, 9999, 0, -6):
        r = client.get(f"/api/v1/dormant-stock?threshold_months={bad}", headers=_headers())
        assert r.status_code == 400, bad
        assert r.json()["code"] == "invalid_threshold", bad
    bad_type = client.get("/api/v1/dormant-stock?threshold_months=abc", headers=_headers())
    assert bad_type.status_code == 422
    assert bad_type.json()["code"] == "validation_error"
    for good in (6, 12, 24):
        ok = client.get(f"/api/v1/dormant-stock?threshold_months={good}", headers=_headers())
        assert ok.status_code == 200
        assert ok.json()["threshold_months"] == good

    assert client.get("/api/v1/dormant-stock").status_code == 401
    forbidden = client.get("/api/v1/dormant-stock?store_id=MAG_02", headers=_headers("demo_manager"))
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "forbidden_scope"
    own = client.get("/api/v1/dormant-stock?page_size=200", headers=_headers("demo_manager")).json()
    assert own["pagination"]["total"] == 301
    assert abs(own["total_value_excl_tax"] - 186927.19) <= 0.02
    assert {i["store_id"] for i in own["items"]} == {"MAG_01"}

    too_big = client.get("/api/v1/dormant-stock?page_size=500", headers=_headers())
    assert too_big.status_code == 422
    assert too_big.json()["code"] == "validation_error"
    far = client.get("/api/v1/dormant-stock?page=99", headers=_headers()).json()
    assert far["items"] == []
    assert far["pagination"]["total"] == 643

    default = client.get("/api/v1/dormant-stock", headers=_headers()).json()
    assert default["threshold_months"] == 12
    assert default["pagination"]["total"] == 643
    assert abs(default["total_value_excl_tax"] - 421243.11) <= 0.02
    assert default["meta"]["data_date"] == "2026-12-09"
    assert default["meta"]["rules_version"] == "1.2"
    assert set(default["meta"]["sources"]) <= {
        "stocks_magasins.csv",
        "mouvements_stocks.csv",
        "referentiel_equivalences.csv",
        "catalogue_fournisseurs.csv",
    }
    assert "referentiel_magasins.csv" not in default["meta"]["sources"]

    # Un périmètre sans redistribution n'a pas consulté le catalogue.
    quiet = client.get(
        "/api/v1/dormant-stock?store_id=MAG_03&category=MOTO&page_size=200", headers=_headers()
    ).json()
    assert all(i["redistribution"] is None for i in quiet["items"])
    assert "catalogue_fournisseurs.csv" not in quiet["meta"]["sources"]

    required = {
        "store_id",
        "part_id",
        "description",
        "last_outbound_date",
        "months_without_outbound",
        "quantity",
        "weighted_avg_cost_eur",
        "tied_up_value_excl_tax",
    }
    population, body = _all_dormant()
    assert required <= set(default["items"][0])
    assert body["pagination"]["total"] == len(population) == 643


def test_dormant_sort_is_global_and_stable():
    """§ 12.21-22 : tri sur toutes les pages, puis déterminisme."""
    population, _ = _all_dormant()
    values = [i["tied_up_value_excl_tax"] for i in population]
    assert values == sorted(values, reverse=True)
    keys = [(i["store_id"], i["part_id"]) for i in population]
    for a, b in zip(population, population[1:]):
        if a["tied_up_value_excl_tax"] == b["tied_up_value_excl_tax"]:
            assert (a["store_id"], a["part_id"]) <= (b["store_id"], b["part_id"])
    assert len(set(keys)) == len(keys)

    first = client.get("/api/v1/dormant-stock?page_size=50&page=2", headers=_headers()).json()
    second = client.get("/api/v1/dormant-stock?page_size=50&page=2", headers=_headers()).json()
    assert first == second


def test_dashboard_kpi_matches_dormant_page():
    """§ 12.23 : le KPI et la page ne peuvent pas diverger."""
    summary = client.get("/api/v1/dashboard/summary", headers=_headers()).json()
    page = client.get("/api/v1/dormant-stock?threshold_months=12&page_size=1", headers=_headers()).json()
    counters = summary["dormant_stock"]
    assert counters["threshold_months"] == 12
    assert counters["reference_count"] == page["pagination"]["total"] == 643
    assert abs(counters["tied_up_value_excl_tax"] - page["total_value_excl_tax"]) <= 0.02
    assert abs(summary["potential_savings_excl_tax"] - 218.99) <= 0.02
    assert summary["meta"]["rules_version"] == "1.2"


def test_rules_publish_dormant_formulas():
    rules = client.get("/api/v1/config/rules", headers=_headers()).json()
    assert rules["version"] == "1.2"
    assert rules["dormant_thresholds_months"] == [6, 12, 24]
    names = {rule["name"] for rule in rules["formulas"]}
    assert {
        "dormant_age",
        "dormant_tied_up_value",
        "dormant_redistribution",
        "dormant_demand_window",
    } <= names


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
