"""Harmonisation des libellés : règles, copie conforme, recherche."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.libelles import (
    EQUIVALENT,
    GENERIQUE,
    REEL,
    RENVOI,
    correspond,
    harmoniser,
)

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "python" / "harmoniser_libelles.py"
COPIE = Path(__file__).resolve().parents[1] / "app" / "services" / "libelles.py"


@pytest.mark.skipif(not SCRIPT.exists(), reason="dossier scripts/ absent (image Docker du backend)")
def test_backend_copy_is_identical_to_the_import_script():
    # L'import (conteneur init) et la recherche (backend) doivent harmoniser pareil.
    assert COPIE.read_bytes() == SCRIPT.read_bytes()


def test_the_brief_example_gives_one_label():
    assert harmoniser("Plaq. AV").normalise == "PLAQUETTE FREIN AVANT"
    assert harmoniser("Jeu plaquettes frein avant").normalise == "PLAQUETTE FREIN AVANT"


@pytest.mark.parametrize(
    "brut, attendu",
    [
        ("PLAQUETTE DE FREIN ARRIERE 307 HDI", "PLAQUETTE FREIN ARRIERE 307 HDI"),
        ("PLAQUETTE FREIN AR 306 XSARA-206", "PLAQUETTE FREIN ARRIERE 306 XSARA-206"),
        ("JOINT SPY ETRIER AV PETIT PISTON", "JOINT SPI ETRIER AVANT PETIT PISTON"),
        ("NECES FIX ECHAP EXPERT HDI", "NECESSAIRE FIXATION ECHAPPEMENT EXPERT HDI"),
        ("FILTRE A HUILE YAMAHA - FILT", "FILTRE A HUILE YAMAHA"),
        ("BÉQUILLE CAPOT KANGOO", "BEQUILLE CAPOT KANGOO"),
        ("COLLIER 64,5", "COLLIER 64.5"),
        ("POMPE EAU TRANSIT", "POMPE A EAU TRANSIT"),
        ("CAPTEUR ABS ARG TRAFIC II DCI", "CAPTEUR ABS ARRIERE GAUCHE TRAFIC II DCI"),
        # garde-fous : ce qui ne doit PAS changer de sens
        ("TRAPPE ACCÈS CROCHET REMORQUAGE 308", "TRAPPE ACCES CROCHET REMORQUAGE 308"),
        ("COURROIE ACCES 206 306", "COURROIE ACCESSOIRE 206 306"),
        ("VIS D 10X28 PAS100", "VIS D 10X28 PAS100"),
        ("RAIL DE LA PORTE LATERALE", "RAIL DE LA PORTE LATERALE"),
        ("JEU DE 2 COURROIES ALTERNATEUR M230", "JEU DE 2 COURROIES ALTERNATEUR M230"),
    ],
)
def test_rules(brut, attendu):
    assert harmoniser(brut).normalise == attendu


def test_line_breaks_and_separators_are_cleaned():
    brut = "COLLIER ECHAP  307 - BERLINGO PARTNER\nMOTEUR 1,6 HDI 208 308 C4"
    assert harmoniser(brut).normalise == (
        "COLLIER ECHAPPEMENT 307 BERLINGO PARTNER MOTEUR 1.6 HDI 208 308 C4"
    )


def test_natures():
    assert harmoniser("Pièce Moteur - Réf. 0001-00002").nature == GENERIQUE
    assert harmoniser("PLAQUETTE FREIN AV JUMPER").nature == REEL
    renvoi = harmoniser("RPL PAR 0110-00005")
    assert (renvoi.nature, renvoi.renvoi) == (RENVOI, "0110-00005")
    assert harmoniser("PROTECTEUR RPL PAR 1210-06718").renvoi == "1210-06718"
    equivalent = harmoniser("EQUIVALENT EQUIPEMENTIER — AXE TIGE MAÎTRE CYLINDRE FREIN AR")
    assert equivalent.nature == EQUIVALENT
    assert equivalent.normalise == "AXE TIGE MAITRE CYLINDRE FREIN ARRIERE"


def test_key_ignores_stop_words_and_plurals_but_not_model_names():
    assert harmoniser("AMORTISSEURS AVANT").cle == harmoniser("AMORTISSEUR AV").cle
    assert "FOCUS" in harmoniser("AMORTISSEUR AVG FOCUS II").cle


def test_match():
    cle = harmoniser("PLAQUETTE DE FREIN AVANT TRANSIT II").cle
    assert correspond("plaq av", cle)
    assert correspond("plaquette frein avant", cle)
    assert correspond("plaquettes de frein av", cle)
    assert not correspond("plaquette arriere", cle)


def test_search_finds_abbreviated_labels_with_the_full_words():
    client = TestClient(app)
    token = client.post(
        "/api/v1/auth/login", json={"username": "demo_central", "password": "motdepasse_demo"}
    ).json()["access_token"]
    r = client.get(
        "/api/v1/parts/search?q=plaquette%20frein%20avant&page_size=50",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200
    descriptions = [item["description"] for item in r.json()["items"]]
    # Le CSV écrit « AV » : sans harmonisation, cette recherche ne trouvait rien.
    assert any(" AV " in f" {d} " for d in descriptions)
    assert all("PLAQUETTE" in d.upper() for d in descriptions)
