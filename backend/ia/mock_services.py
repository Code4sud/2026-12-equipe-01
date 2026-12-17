import re
import unicodedata
from typing import Any, Dict, Optional


MOCK_META = {
    "data_date": None,
    "sources": ["mock_services.py"],
    "rules_version": "simulation-v1",
    "simulation": True,
}

DEMO_PARTS = [
    {
        "id_piece": "P000123",
        "id_magasin": "MAG_01",
        "stock_disponible": 0,
    },
    {
        "id_piece": "P000456",
        "id_magasin": "MAG_03",
        "stock_disponible": 9,
        "stock_securite": 5,
    },
]


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _extract_parameters(question: str) -> Dict[str, Any]:
    normalized = question.upper()
    part_match = re.search(r"\bP\d{6}\b", normalized)
    store_match = re.search(r"\bMAG_\d+\b", normalized)
    quantity_match = re.search(
        r"\b(?:quantite|besoin|pour|commander)\s*(?:de\s*)?(\d+)\b"
        r"|\b(\d+)\s*(?:pieces?|unites?)\b",
        _normalize(question),
    )
    quantity = None
    if quantity_match:
        quantity = int(quantity_match.group(1) or quantity_match.group(2))
    return {
        "id_piece": part_match.group(0) if part_match else None,
        "id_magasin": store_match.group(0) if store_match else None,
        "quantite": quantity,
    }


def _select_service(question: str) -> Optional[str]:
    text = _normalize(question)
    if any(
        word in text
        for word in (
            "cascade",
            "transfert",
            "reapprovision",
            "commande",
            "besoin",
            "quantite",
        )
    ):
        return "/cascade"
    if any(word in text for word in ("alerte", "rupture", "stock bas")):
        return "/alerts"
    if any(word in text for word in ("dormant", "sans sortie", "sans mouvement")):
        return "/dormants"
    if any(word in text for word in ("prevision", "prevoir", "forecast")):
        return "/forecasts"
    if any(word in text for word in ("piece", "reference", "compatible")) or re.search(
        r"\bP\d{6}\b", question.upper()
    ):
        return "/parts/search"
    return None


def _empty_result(message: str) -> Dict[str, Any]:
    return {"status": "no_demo_data", "data": {"message": message}, "calculs": []}


def _parts_result(parameters: Dict[str, Any]) -> Dict[str, Any]:
    items = [
        item
        for item in DEMO_PARTS
        if (not parameters["id_piece"] or item["id_piece"] == parameters["id_piece"])
        and (not parameters["id_magasin"] or item["id_magasin"] == parameters["id_magasin"])
    ]
    if not items:
        return _empty_result("Aucune pièce correspondante dans les exemples simulés.")
    return {
        "status": "fixture_available",
        "data": {"items": items},
        "calculs": [
            {
                "outil": "/parts/search",
                "formule": "stock_disponible = stock_physique - stock_reserve",
                "entrees": {"stock_physique": 0, "stock_reserve": 0},
                "resultat": 0,
            },
            {
                "outil": "/parts/search",
                "formule": "données de démonstration",
                "entrees": {},
                "resultat": {"stock_disponible": 9, "stock_securite": 5},
            },
        ],
    }


def _alerts_result(parameters: Dict[str, Any]) -> Dict[str, Any]:
    alert = {
        "id_alerte": "ALERTE_DEMO_001",
        "id_magasin": "MAG_01",
        "id_piece": "P000123",
        "criticite": "CRITIQUE",
        "stock_disponible": 0,
        "couverture_jours": 0,
        "delai_appro_jours": 5,
        "action_suggeree": "Lancer une cascade de réapprovisionnement.",
    }
    if parameters["id_piece"] and parameters["id_piece"] != alert["id_piece"]:
        return _empty_result("Aucune alerte correspondante dans les exemples simulés.")
    if parameters["id_magasin"] and parameters["id_magasin"] != alert["id_magasin"]:
        return _empty_result("Aucune alerte correspondante dans les exemples simulés.")
    return {
        "status": "fixture_available",
        "data": {"items": [alert]},
        "calculs": [
            {
                "outil": "/alerts",
                "formule": "stock_disponible < seuil_reapprovisionnement",
                "entrees": {"stock_disponible": 0, "couverture_jours": 0, "delai_appro_jours": 5},
                "resultat": {
                    "criticite": "CRITIQUE",
                    "couverture_jours": 0,
                    "delai_appro_jours": 5,
                },
            }
        ],
    }


def _dormants_result(parameters: Dict[str, Any]) -> Dict[str, Any]:
    dormant = {
        "id_magasin": "MAG_03",
        "id_piece": "P000456",
        "mois_sans_sortie": 12,
        "stock_disponible": 9,
        "pmp_euro": 10.0,
        "valeur_immobilisee_ht": 90.0,
    }
    if parameters["id_piece"] and parameters["id_piece"] != dormant["id_piece"]:
        return _empty_result("Aucun stock dormant correspondant dans les exemples simulés.")
    if parameters["id_magasin"] and parameters["id_magasin"] != dormant["id_magasin"]:
        return _empty_result("Aucun stock dormant correspondant dans les exemples simulés.")
    return {
        "status": "fixture_available",
        "data": {"items": [dormant]},
        "calculs": [
            {
                "outil": "/dormants",
                "formule": "valeur_immobilisee_ht = stock_disponible * pmp_euro",
                "entrees": {"stock_disponible": 9, "pmp_euro": 10.0},
                "resultat": {"mois_sans_sortie": 12, "valeur_immobilisee_ht": 90.0},
            }
        ],
    }


def _forecast_result(parameters: Dict[str, Any]) -> Dict[str, Any]:
    if parameters["id_piece"] and parameters["id_piece"] != "P000456":
        return _empty_result("Aucune prévision correspondante dans les exemples simulés.")
    if parameters["id_magasin"] and parameters["id_magasin"] != "MAG_03":
        return _empty_result("Aucune prévision correspondante dans les exemples simulés.")
    forecast = {
        "id_piece": "P000456",
        "id_magasin": parameters["id_magasin"] or "MAG_03",
        "consommation_moyenne_mensuelle": 2,
        "previsions": [
            {"horizon_mois": 1, "quantite_prevue": 2, "fiabilite": "FAIBLE"},
            {"horizon_mois": 3, "quantite_prevue": 6, "fiabilite": "FAIBLE"},
            {"horizon_mois": 6, "quantite_prevue": 12, "fiabilite": "FAIBLE"},
        ],
    }
    return {
        "status": "fixture_available",
        "data": forecast,
        "calculs": [
            {
                "outil": "/forecasts",
                "formule": "quantite_prevue = consommation_moyenne_mensuelle * horizon_mois",
                "entrees": {"consommation_moyenne_mensuelle": 2, "horizons_mois": [1, 3, 6]},
                "resultat": {"horizons_mois": [1, 3, 6], "quantites_prevues": [2, 6, 12]},
            }
        ],
    }


def _cascade_result(parameters: Dict[str, Any]) -> Dict[str, Any]:
    missing = [key for key, value in parameters.items() if value is None]
    if missing:
        return {
            "status": "needs_parameters",
            "data": {"missing_parameters": missing},
            "calculs": [],
        }
    if parameters != {
        "id_piece": "P000123",
        "id_magasin": "MAG_01",
        "quantite": 4,
    }:
        return _empty_result(
            "Aucune cascade correspondante dans les exemples simulés; "
            "ne pas extrapoler les chiffres de démonstration."
        )
    return {
        "status": "fixture_available",
        "data": {
            "trace_id": "TRACE_DEMO_001",
            "demande": {"id_magasin": "MAG_01", "id_piece": "P000123", "quantite": 4},
            "niveau_atteint": 2,
            "niveau_1": {"statut": "insuffisant", "stock_disponible_exact": 0},
            "niveau_2": {
                "statut": "couvert",
                "candidat": {
                    "id_magasin": "MAG_03",
                    "id_piece": "P000456",
                    "stock_disponible": 9,
                    "stock_securite": 5,
                    "qte_cessible": 4,
                    "delai_transfert_jours": 2,
                    "cout_total_transfert": 8.0,
                },
            },
            "niveau_3": {
                "offre_reference": {
                    "id_fournisseur": "FOUR_01",
                    "prix_unitaire_ht": 12.5,
                    "quantite_commandee": 4,
                    "prix_total_ht": 50.0,
                    "delai_livraison_jours": 5,
                }
            },
            "recommandation": {
                "option": "transfert",
                "id_source": "MAG_03",
                "id_piece": "P000456",
                "quantite": 4,
                "cout_total_ht": 8.0,
                "economie_ht": 42.0,
                "gain_delai_jours": 3,
            },
        },
        "calculs": [
            {
                "outil": "/cascade",
                "formule": "stock_disponible = stock_physique - stock_reserve",
                "entrees": {"stock_physique": 0, "stock_reserve": 0},
                "resultat": 0,
            },
            {
                "outil": "/cascade",
                "formule": "qte_cessible = max(0, stock_disponible - stock_securite)",
                "entrees": {"stock_disponible": 9, "stock_securite": 5},
                "resultat": {
                    "niveau_atteint": 2,
                    "stock_disponible": 9,
                    "stock_securite": 5,
                    "quantite_couverte": 4,
                    "cout_transfert_ht": 8.0,
                    "delai_transfert_jours": 2,
                },
            },
            {
                "outil": "/cascade",
                "formule": "economie_ht = cout_achat_ht - cout_transfert_ht",
                "entrees": {"cout_achat_ht": 50.0, "cout_transfert_ht": 8.0},
                "resultat": {
                    "cout_achat_ht": 50.0,
                    "cout_transfert_ht": 8.0,
                    "economie_ht": 42.0,
                    "prix_unitaire_ht": 12.5,
                    "delai_achat_jours": 5,
                },
            },
            {
                "outil": "/cascade",
                "formule": "gain_delai_jours = delai_achat_jours - delai_transfert_jours",
                "entrees": {"delai_achat_jours": 5, "delai_transfert_jours": 2},
                "resultat": {"delai_achat_jours": 5, "delai_transfert_jours": 2, "gain_delai_jours": 3},
            },
        ],
    }


def simulate_backend_request(question: str) -> Dict[str, Any]:
    route = _select_service(question)
    parameters = _extract_parameters(question)
    if route == "/parts/search":
        result = _parts_result(parameters)
    elif route == "/alerts":
        result = _alerts_result(parameters)
    elif route == "/cascade":
        result = _cascade_result(parameters)
    elif route == "/dormants":
        result = _dormants_result(parameters)
    elif route == "/forecasts":
        result = _forecast_result(parameters)
    else:
        result = {
            "status": "general_question",
            "data": None,
            "calculs": [],
        }
    return {
        "route": route,
        "parameters": parameters,
        "result": result,
        "meta": MOCK_META,
    }
