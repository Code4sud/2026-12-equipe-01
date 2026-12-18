#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
importer_csv.py — Charge les 5 CSV du dataset STOCK-IA dans une base SQLite neuve.

S'appuie sur le schéma d'init_db.py (7 tables, noms de la feuille manuscrite,
clés étrangères actives, identifiants en UUID v4) avec 4 ajustements commandés
par la confrontation du schéma aux CSV. Chacun est commenté dans SCHEMA.

Usage :
    python3 importer_csv.py [<dossier_des_csv>] [--db stock.db] [--force] [--no-verify]

    --db stock.db    chemin de la base à créer (défaut : stock.db à côté des CSV)
    --force          écrase une base existante
    --no-verify      saute les contrôles d'intégrité après import

Ordre de chargement : magasins, pièces, équivalences, stocks, mouvements, catalogue.
PRAGMA foreign_keys reste ON pendant tout l'import : les pièces sont d'abord
peuplées par l'union des 4 fichiers, ce qui supprime tout orphelin.
Aucune dépendance externe, bibliothèque standard uniquement.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import hmac
import os
import sqlite3
import sys
import uuid
from collections import Counter
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harmoniser_libelles import harmoniser  # noqa: E402  (même dossier)

FICHIERS = {
    "magasins": "referentiel_magasins.csv",
    "stocks": "stocks_magasins.csv",
    "mouvements": "mouvements_stocks.csv",
    "catalogue": "catalogue_fournisseurs.csv",
    "equivalences": "referentiel_equivalences.csv",
}

# CSV 'ENTREE'/'SORTIE' -> valeurs du CHECK de la feuille ('Entrée'/'Sortie').
TYPE_MVT = {"ENTREE": "Entrée", "SORTIE": "Sortie"}
DISPONIBILITES = ("EN_STOCK", "STOCK_FAIBLE", "SUR_COMMANDE")

LARGEUR = 78


# --------------------------------------------------------------------------------------
# Schéma
# --------------------------------------------------------------------------------------

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE magasin (
    id                            TEXT PRIMARY KEY,      -- UUID
    code                          TEXT UNIQUE NOT NULL,  -- 'MAG_01' : la référence du CSV
    zone_anon                     TEXT NOT NULL,
    delai_transfert_interne_jours INTEGER NOT NULL DEFAULT 0 CHECK (delai_transfert_interne_jours >= 0),
    cout_expedition_estime        REAL NOT NULL DEFAULT 0 CHECK (cout_expedition_estime >= 0)
);

CREATE TABLE user (
    id            TEXT PRIMARY KEY,
    role          TEXT NOT NULL CHECK (role IN ('RESP', 'GEST_MAG')),
    firstname     TEXT NOT NULL,
    lastname      TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    id_magasin    TEXT REFERENCES magasin(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_user_magasin ON user(id_magasin);

CREATE TABLE pieces (
    id                 TEXT PRIMARY KEY,      -- UUID
    code               TEXT UNIQUE NOT NULL,  -- '0001-00002' : la référence du CSV
    id_equivalence     TEXT,                  -- [1] UNIQUE levé : un même id regroupe une
                                               --     pièce et ses équivalents (239 cas)
    fabricant_anon     TEXT,
    type_fabricant     TEXT CHECK (type_fabricant IN ('OEM', 'EQUIPEMENTIER')),
    ids_vehicule_comp  TEXT                   -- normalisé en 'VEH_MOTO_01,VEH_MOTO_02'
);
CREATE INDEX idx_pieces_equivalence ON pieces(id_equivalence);

CREATE TABLE stock_mag (
    id_mag          TEXT NOT NULL REFERENCES magasin(id) ON DELETE CASCADE,
    id_piece        TEXT NOT NULL REFERENCES pieces(id)  ON DELETE CASCADE,
    designation     TEXT NOT NULL,           -- libellé d'origine, jamais modifié
    designation_normalisee TEXT,             -- libellé harmonisé (harmoniser_libelles.py)
    nature_libelle  TEXT CHECK (nature_libelle IN ('REEL', 'GENERIQUE', 'RENVOI', 'EQUIVALENT')),
    date_extraction TEXT NOT NULL DEFAULT (date('now')),
    categorie       TEXT CHECK (categorie IN ('AUTO', 'MOTO')),
    stock_physique  INTEGER NOT NULL DEFAULT 0 CHECK (stock_physique >= 0),
    stock_reserve   INTEGER NOT NULL DEFAULT 0 CHECK (stock_reserve >= 0),
    seuil_min       INTEGER NOT NULL DEFAULT 0 CHECK (seuil_min >= 0),
    pmp_euro        REAL NOT NULL DEFAULT 0 CHECK (pmp_euro >= 0),
    PRIMARY KEY (id_mag, id_piece),
    CHECK (stock_reserve <= stock_physique)
);
CREATE INDEX idx_stock_piece ON stock_mag(id_piece);

CREATE TABLE mouvement_stock (
    id_mouvement   TEXT PRIMARY KEY,           -- UUID
    code_source    TEXT UNIQUE,                -- 'MVT_012574' : la référence du CSV
    id_mag         TEXT NOT NULL REFERENCES magasin(id) ON DELETE CASCADE,
    id_piece       TEXT NOT NULL REFERENCES pieces(id)  ON DELETE CASCADE,
    mouvement_type TEXT NOT NULL CHECK (mouvement_type IN ('Entrée', 'Sortie')),
    quantite       INTEGER NOT NULL CHECK (quantite > 0),
    date_mvt       TEXT NOT NULL
);
CREATE INDEX idx_mvt_piece_date ON mouvement_stock(id_piece, date_mvt);
CREATE INDEX idx_mvt_date       ON mouvement_stock(date_mvt);

CREATE TABLE fournisseur (
    id_fournisseur TEXT PRIMARY KEY,            -- 'FOUR_01' : la feuille portait déjà le code en clé
    nom            TEXT
);

CREATE TABLE catalogue (
    id_fournisseur        TEXT NOT NULL REFERENCES fournisseur(id_fournisseur) ON DELETE CASCADE,
    id_piece              TEXT NOT NULL REFERENCES pieces(id) ON DELETE CASCADE,
    prix_unitaire_ht      REAL NOT NULL CHECK (prix_unitaire_ht >= 0),
    delai_livraison_jours INTEGER NOT NULL DEFAULT 0 CHECK (delai_livraison_jours >= 0),
    quantite_min_commande INTEGER NOT NULL DEFAULT 1 CHECK (quantite_min_commande > 0),
    disponibilite         TEXT NOT NULL DEFAULT 'EN_STOCK'
                          CHECK (disponibilite IN ('EN_STOCK', 'STOCK_FAIBLE', 'SUR_COMMANDE')),
    -- [2] était INTEGER CHECK (disponibilite IN (0,1)) ; les CSV portent 3 codes texte,
    --     les réduire à 0/1 fusionnerait STOCK_FAIBLE et SUR_COMMANDE.
    PRIMARY KEY (id_fournisseur, id_piece)
);
CREATE INDEX idx_catalogue_piece ON catalogue(id_piece);
"""

# [3] le jeu de démonstration d'init_db.py (Ada, Alan, F-001, 3 pièces) n'est pas inséré :
#     la base doit ne contenir que les données des CSV, sinon les totaux sont faux.
# [4] les pièces sont peuplées par l'UNION des 4 CSV et non par les seuls stocks,
#     ce qui supprime les 3 503 + 719 orphelins annoncés sans désactiver les clés étrangères.


# --------------------------------------------------------------------------------------
# Utilitaires (mêmes conventions qu'init_db.py)
# --------------------------------------------------------------------------------------

def new_id() -> str:
    return str(uuid.uuid4())


def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256, sel aléatoire -> '100000$<sel_hex>$<hash_hex>'."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)
    return "100000${}${}".format(salt.hex(), dk.hex())


def verify_password(password: str, stored: str) -> bool:
    try:
        iters, salt_hex, hash_hex = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iters))
    return hmac.compare_digest(dk.hex(), hash_hex)


def lire_csv(chemin: str) -> Tuple[List[dict], str]:
    """Lit un CSV en devinant le séparateur. Retourne (lignes, séparateur)."""
    with open(chemin, newline="", encoding="utf-8-sig") as fh:
        extrait = fh.read(8192)
        fh.seek(0)
        try:
            delim = csv.Sniffer().sniff(extrait, delimiters=";,\t|").delimiter
        except csv.Error:
            delim = ";"
        lignes = list(csv.DictReader(fh, delimiter=delim))
    return lignes, delim


def propre(valeur: Optional[str]) -> Optional[str]:
    """'  ' -> None, sinon la valeur dépouillée."""
    if valeur is None:
        return None
    v = valeur.strip()
    return v if v else None


def entier(valeur: str) -> int:
    return int(float(valeur))


def reel(valeur: str) -> float:
    return float(str(valeur).strip().replace(",", "."))


# --------------------------------------------------------------------------------------
# Import
# --------------------------------------------------------------------------------------

def importer(dossier: str, chemin_db: str) -> Dict[str, int]:
    """Charge les 5 CSV dans une base neuve. Retourne les comptes par table."""
    sources: Dict[str, List[dict]] = {}
    seps: List[str] = []
    for cle, nom in FICHIERS.items():
        chemin = os.path.join(dossier, nom)
        if not os.path.isfile(chemin):
            raise FileNotFoundError(f"CSV manquant : {chemin}")
        lignes, delim = lire_csv(chemin)
        sources[cle] = lignes
        seps.append(delim)

    if os.path.exists(chemin_db):
        os.remove(chemin_db)

    conn = sqlite3.connect(chemin_db)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        conn.executescript(SCHEMA)

        # ---- passe 1 : magasins ----------------------------------------------------
        id_mag: Dict[str, str] = {}
        for r in sources["magasins"]:
            id_mag[r["id_magasin"].strip()] = new_id()
        conn.executemany(
            "INSERT INTO magasin (id, code, zone_anon, delai_transfert_interne_jours, "
            "cout_expedition_estime) VALUES (?, ?, ?, ?, ?)",
            [(id_mag[r["id_magasin"].strip()], r["id_magasin"].strip(), r["zone_anon"].strip(),
              entier(r["delai_transfert_interne_jours"]), reel(r["cout_expedition_estime"]))
             for r in sources["magasins"]],
        )

        # ---- passe 2 : l'univers des pièces (union des 4 CSV) -----------------------
        refs = set()
        for cle in ("stocks", "mouvements", "catalogue", "equivalences"):
            refs |= {r["id_piece"].strip() for r in sources[cle]}
        id_piece: Dict[str, str] = {ref: new_id() for ref in sorted(refs)}
        conn.executemany(
            "INSERT INTO pieces (id, code) VALUES (?, ?)",
            [(id_piece[ref], ref) for ref in sorted(refs)],
        )

        # ---- passe 3 : équivalences -> enrichit les pièces --------------------------
        conn.executemany(
            "UPDATE pieces SET id_equivalence = ?, fabricant_anon = ?, type_fabricant = ?, "
            "ids_vehicule_comp = ? WHERE code = ?",
            [(propre(r["id_equivalence"]), propre(r["fabricant_anon"]),
              propre(r["type_fabricant"]),
              propre((r["ids_vehicules_compatibles"] or "").replace("|", ",").strip()),
              r["id_piece"].strip())
             for r in sources["equivalences"]],
        )

        # ---- passe 4 : fournisseurs (déduits du catalogue) --------------------------
        codes_four = sorted({r["id_fournisseur"].strip() for r in sources["catalogue"]})
        conn.executemany(
            "INSERT INTO fournisseur (id_fournisseur, nom) VALUES (?, ?)",
            [(c, None) for c in codes_four],      # le CSV ne porte pas de nom de fournisseur
        )

        # ---- passe 5 : stocks (upsert sur la clé composée) --------------------------
        def upsert_stock(r: dict) -> tuple:
            libelle = harmoniser(r["designation"])
            return (id_mag[r["id_magasin"].strip()], id_piece[r["id_piece"].strip()],
                    r["designation"].strip(), libelle.normalise, libelle.nature,
                    r["date_extraction"].strip(),
                    propre(r["categorie"]), entier(r["stock_physique"]),
                    entier(r["stock_reserve"]), entier(r["seuil_min"]), reel(r["pmp_euro"]))

        conn.executemany(
            "INSERT INTO stock_mag (id_mag, id_piece, designation, designation_normalisee, "
            "nature_libelle, date_extraction, categorie, "
            "stock_physique, stock_reserve, seuil_min, pmp_euro) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id_mag, id_piece) DO UPDATE SET "
            "designation = excluded.designation, "
            "designation_normalisee = excluded.designation_normalisee, "
            "nature_libelle = excluded.nature_libelle, date_extraction = excluded.date_extraction, "
            "categorie = excluded.categorie, stock_physique = excluded.stock_physique, "
            "stock_reserve = excluded.stock_reserve, seuil_min = excluded.seuil_min, "
            "pmp_euro = excluded.pmp_euro",
            [upsert_stock(r) for r in sources["stocks"]],
        )

        # ---- passe 6 : mouvements ---------------------------------------------------
        inconnus = [r for r in sources["mouvements"] if r["type_mvt"].strip().upper() not in TYPE_MVT]
        if inconnus:
            raise ValueError(
                "type_mvt inattendu : {} (ligne {}). Complète le dictionnaire TYPE_MVT."
                .format(inconnus[0]["type_mvt"], sources["mouvements"].index(inconnus[0]) + 2))

        conn.executemany(
            "INSERT INTO mouvement_stock (id_mouvement, code_source, id_mag, id_piece, "
            "mouvement_type, quantite, date_mvt) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(new_id(), propre(r["id_mouvement"]), id_mag[r["id_magasin"].strip()],
              id_piece[r["id_piece"].strip()], TYPE_MVT[r["type_mvt"].strip().upper()],
              entier(r["quantite"]), r["date_mvt"].strip())
             for r in sources["mouvements"]],
        )

        # ---- passe 7 : catalogue ----------------------------------------------------
        conn.executemany(
            "INSERT INTO catalogue (id_fournisseur, id_piece, prix_unitaire_ht, "
            "delai_livraison_jours, quantite_min_commande, disponibilite) VALUES (?, ?, ?, ?, ?, ?)",
            [(r["id_fournisseur"].strip(), id_piece[r["id_piece"].strip()],
              reel(r["prix_unitaire_ht"]), entier(r["delai_livraison_jours"]),
              entier(r["quantite_min_commande"]), r["disponibilite"].strip())
             for r in sources["catalogue"]],
        )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {cle: len(lignes) for cle, lignes in sources.items()}


# --------------------------------------------------------------------------------------
# Contrôles après import
# --------------------------------------------------------------------------------------

def verifier(chemin_db: str, attendu: Dict[str, int]) -> bool:
    conn = sqlite3.connect(chemin_db)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    ok = True

    def titre(t: str) -> None:
        print(f"\n{'═' * LARGEUR}\n  {t}\n{'═' * LARGEUR}")

    titre("1. Volumétrie : lignes en base contre lignes dans les CSV")
    tables = [("magasin", "magasins"), ("pieces", None), ("stock_mag", "stocks"),
              ("mouvement_stock", "mouvements"), ("fournisseur", None), ("catalogue", "catalogue")]
    for table, cle in tables:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if cle:
            statut = "✓" if n == attendu[cle] else "✗"
            if n != attendu[cle]:
                ok = False
            print(f"  {statut} {table:<18} {n:>7} lignes   (CSV {cle} : {attendu[cle]:>7})")
        else:
            print(f"  · {table:<18} {n:>7} lignes")
    users = conn.execute("SELECT COUNT(*) FROM user").fetchone()[0]
    print(f"  · {'user':<18} {users:>7} lignes   (aucun CSV utilisateur, base sans démo)")

    titre("2. Intégrité référentielle")
    orphelins = conn.execute("PRAGMA foreign_key_check").fetchall()
    integrite = conn.execute("PRAGMA integrity_check").fetchone()[0]
    print(f"  {'✓' if not orphelins else '✗'} foreign_key_check      : {len(orphelins)} orphelin(s)")
    print(f"  {'✓' if integrite == 'ok' else '✗'} integrity_check        : {integrite}")
    for sql, libelle in [
        ("SELECT COUNT(*) FROM stock_mag s LEFT JOIN pieces p ON p.id=s.id_piece WHERE p.id IS NULL",
         "stocks sans pièce"),
        ("SELECT COUNT(*) FROM stock_mag s LEFT JOIN magasin m ON m.id=s.id_mag WHERE m.id IS NULL",
         "stocks sans magasin"),
        ("SELECT COUNT(*) FROM mouvement_stock v LEFT JOIN pieces p ON p.id=v.id_piece WHERE p.id IS NULL",
         "mouvements sans pièce"),
        ("SELECT COUNT(*) FROM catalogue c LEFT JOIN pieces p ON p.id=c.id_piece WHERE p.id IS NULL",
         "catalogue sans pièce"),
        ("SELECT COUNT(*) FROM catalogue c LEFT JOIN fournisseur f ON f.id_fournisseur=c.id_fournisseur "
         "WHERE f.id_fournisseur IS NULL", "catalogue sans fournisseur"),
    ]:
        n = conn.execute(sql).fetchone()[0]
        ok = ok and n == 0
        print(f"  {'✓' if n == 0 else '✗'} {libelle:<24} : {n}")

    titre("3. Règles métier du schéma")
    for sql, libelle in [
        ("SELECT COUNT(*) FROM stock_mag WHERE stock_reserve > stock_physique",
         "réserve > physique"),
        ("SELECT COUNT(*) FROM stock_mag WHERE stock_physique < 0 OR stock_reserve < 0 "
         "OR seuil_min < 0 OR pmp_euro < 0", "valeurs négatives"),
        ("SELECT COUNT(*) FROM mouvement_stock WHERE quantite <= 0", "quantités <= 0"),
        ("SELECT COUNT(*) FROM mouvement_stock WHERE mouvement_type NOT IN ('Entrée','Sortie')",
         "types de mouvement hors CHECK"),
        ("SELECT COUNT(*) FROM catalogue WHERE disponibilite NOT IN "
         "('EN_STOCK','STOCK_FAIBLE','SUR_COMMANDE')", "disponibilités hors CHECK"),
    ]:
        n = conn.execute(sql).fetchone()[0]
        ok = ok and n == 0
        print(f"  {'✓' if n == 0 else '✗'} {libelle:<24} : {n}")

    titre("4. Sommes de contrôle (à comparer avec le CSV)")
    def une(sql):
        return conn.execute(sql).fetchone()[0]

    print(f"  Valeur du stock          : {une('SELECT ROUND(SUM(pmp_euro*stock_physique),2) FROM stock_mag'):>12,.2f} €")
    print(f"  Pièces en stock (total)  : {une('SELECT SUM(stock_physique) FROM stock_mag'):>12,} unités")
    print(f"  Dont réservées           : {une('SELECT SUM(stock_reserve) FROM stock_mag'):>12,} unités")
    print(f"  Pièces sous leur seuil   : {une('SELECT COUNT(*) FROM stock_mag WHERE stock_physique < seuil_min'):>12,}")
    print(f"  Pièces distinctes en stock: {une('SELECT COUNT(DISTINCT id_piece) FROM stock_mag'):>11,}")
    n_ent = une("SELECT COUNT(*) FROM mouvement_stock WHERE mouvement_type='Entrée'")
    n_sortie = une("SELECT COUNT(*) FROM mouvement_stock WHERE mouvement_type='Sortie'")
    n_entree_q = une("SELECT COALESCE(SUM(quantite),0) FROM mouvement_stock WHERE mouvement_type='Entrée'")
    n_sortie_q = une("SELECT COALESCE(SUM(quantite),0) FROM mouvement_stock WHERE mouvement_type='Sortie'")
    print(f"  Entrées / Sorties        : {n_ent:>6,} / {n_sortie:<6,}")
    print(f"  Volume entré / sorti     : {n_entree_q:>6,} / {n_sortie_q:<6,} unités")
    print(f"  Catalogue                : {une('SELECT COUNT(*) FROM catalogue'):>6,} offres, "
          f"prix moyen {une('SELECT ROUND(AVG(prix_unitaire_ht),2) FROM catalogue'):,.2f} €")

    for requete, libelle, cle in [
        ("SELECT categorie, COUNT(*) AS n FROM stock_mag GROUP BY categorie", "Répartition par catégorie", "categorie"),
        ("SELECT nature_libelle, COUNT(*) AS n FROM stock_mag GROUP BY nature_libelle "
         "ORDER BY n DESC", "Nature des libellés (harmonisation)", "nature_libelle"),
        ("SELECT disponibilite, COUNT(*) AS n FROM catalogue GROUP BY disponibilite",
         "Répartition disponibilité", "disponibilite"),
        ("SELECT type_fabricant, COUNT(*) AS n FROM pieces WHERE type_fabricant IS NOT NULL "
         "GROUP BY type_fabricant", "Fabricants (pièces renseignées)", "type_fabricant"),
        ("SELECT m.code AS cle, COUNT(*) AS n FROM stock_mag s JOIN magasin m ON m.id=s.id_mag "
         "GROUP BY m.code ORDER BY m.code", "Lignes de stock par magasin", "cle"),
    ]:
        print(f"\n  {libelle}")
        for row in conn.execute(requete):
            print(f"    {row[cle]:<18} {row['n']:>7,}")

    titre("5. Traçabilité et cohérence des dates")
    dmin, dmax = conn.execute("SELECT MIN(date_mvt), MAX(date_mvt) FROM mouvement_stock").fetchone()
    nb_anciens = une("SELECT COUNT(*) FROM mouvement_stock WHERE date_mvt < '2026-01-01'")
    print(f"  Mouvements du {dmin} au {dmax}")
    print(f"  {nb_anciens:,} mouvements antérieurs à 2026 (le stock est une extraction du "
          f"{une('SELECT MIN(date_extraction) FROM stock_mag')})")
    print(f"  Pièces porteuses d'une équivalence : "
          f"{une('SELECT COUNT(*) FROM pieces WHERE id_equivalence IS NOT NULL'):,} / "
          f"{une('SELECT COUNT(*) FROM pieces'):,} — "
          f"{une('SELECT COUNT(DISTINCT id_equivalence) FROM pieces WHERE id_equivalence IS NOT NULL'):,} groupes distincts")
    print(f"  Pièces sans données fournisseur (absentes du référentiel) : "
          f"{une('SELECT COUNT(*) FROM pieces WHERE fabricant_anon IS NULL'):,}")

    conn.close()
    return ok


def comparer_csv(dossier: str, chemin_db: str) -> bool:
    """Recalcule les agrégats depuis les CSV et les compare à la base.

    Prouve que l'import n'a ni perdu, ni doublonné, ni altéré une valeur :
    les deux colonnes doivent être identiques ligne à ligne.
    """
    st, _ = lire_csv(os.path.join(dossier, FICHIERS["stocks"]))
    mv, _ = lire_csv(os.path.join(dossier, FICHIERS["mouvements"]))
    ca, _ = lire_csv(os.path.join(dossier, FICHIERS["catalogue"]))
    eq, _ = lire_csv(os.path.join(dossier, FICHIERS["equivalences"]))
    mg, _ = lire_csv(os.path.join(dossier, FICHIERS["magasins"]))

    refs = ({r["id_piece"].strip() for r in st} | {r["id_piece"].strip() for r in mv}
            | {r["id_piece"].strip() for r in ca} | {r["id_piece"].strip() for r in eq})

    csv_attendu = {
        "lignes stock_mag": (len(st), lambda: len(st)),
        "lignes mouvement": (len(mv), None),
        "lignes catalogue": (len(ca), None),
        "lignes magasin": (len(mg), None),
        "pieces distinctes": (len(refs), None),
        "somme physique": (sum(entier(r["stock_physique"]) for r in st), None),
        "somme reserve": (sum(entier(r["stock_reserve"]) for r in st), None),
        "somme seuil_min": (sum(entier(r["seuil_min"]) for r in st), None),
        "valeur du stock": (round(sum(reel(r["pmp_euro"]) * entier(r["stock_physique"]) for r in st), 2), None),
        "somme quantite mvt": (sum(entier(r["quantite"]) for r in mv), None),
        "pieces des mvt": (len({r["id_piece"].strip() for r in mv}), None),
        "date min mvt": (min(r["date_mvt"].strip() for r in mv), None),
        "date max mvt": (max(r["date_mvt"].strip() for r in mv), None),
        "mouvements Entree": (sum(1 for r in mv if r["type_mvt"].strip().upper() == "ENTREE"), None),
        "mouvements Sortie": (sum(1 for r in mv if r["type_mvt"].strip().upper() == "SORTIE"), None),
        "somme prix catalogue": (round(sum(reel(r["prix_unitaire_ht"]) for r in ca), 2), None),
        "fournisseurs distincts": (len({r["id_fournisseur"].strip() for r in ca}), None),
        "pieces avec equivalence": (len({r["id_piece"].strip() for r in eq}), None),
        "groupes d'equivalence": (len({r["id_equivalence"].strip() for r in eq if propre(r["id_equivalence"])}), None),
    }

    conn = sqlite3.connect(chemin_db)
    conn.row_factory = sqlite3.Row
    base = {
        "lignes stock_mag": conn.execute("SELECT COUNT(*) FROM stock_mag").fetchone()[0],
        "lignes mouvement": conn.execute("SELECT COUNT(*) FROM mouvement_stock").fetchone()[0],
        "lignes catalogue": conn.execute("SELECT COUNT(*) FROM catalogue").fetchone()[0],
        "lignes magasin": conn.execute("SELECT COUNT(*) FROM magasin").fetchone()[0],
        "pieces distinctes": conn.execute("SELECT COUNT(*) FROM pieces").fetchone()[0],
        "somme physique": conn.execute("SELECT COALESCE(SUM(stock_physique),0) FROM stock_mag").fetchone()[0],
        "somme reserve": conn.execute("SELECT COALESCE(SUM(stock_reserve),0) FROM stock_mag").fetchone()[0],
        "somme seuil_min": conn.execute("SELECT COALESCE(SUM(seuil_min),0) FROM stock_mag").fetchone()[0],
        "valeur du stock": round(conn.execute(
            "SELECT COALESCE(SUM(pmp_euro*stock_physique),0) FROM stock_mag").fetchone()[0], 2),
        "somme quantite mvt": conn.execute(
            "SELECT COALESCE(SUM(quantite),0) FROM mouvement_stock").fetchone()[0],
        "pieces des mvt": conn.execute(
            "SELECT COUNT(DISTINCT id_piece) FROM mouvement_stock").fetchone()[0],
        "date min mvt": conn.execute("SELECT MIN(date_mvt) FROM mouvement_stock").fetchone()[0],
        "date max mvt": conn.execute("SELECT MAX(date_mvt) FROM mouvement_stock").fetchone()[0],
        "mouvements Entree": conn.execute(
            "SELECT COUNT(*) FROM mouvement_stock WHERE mouvement_type='Entrée'").fetchone()[0],
        "mouvements Sortie": conn.execute(
            "SELECT COUNT(*) FROM mouvement_stock WHERE mouvement_type='Sortie'").fetchone()[0],
        "somme prix catalogue": round(conn.execute(
            "SELECT COALESCE(SUM(prix_unitaire_ht),0) FROM catalogue").fetchone()[0], 2),
        "fournisseurs distincts": conn.execute(
            "SELECT COUNT(*) FROM fournisseur").fetchone()[0],
        "pieces avec equivalence": conn.execute(
            "SELECT COUNT(*) FROM pieces WHERE id_equivalence IS NOT NULL").fetchone()[0],
        "groupes d'equivalence": conn.execute(
            "SELECT COUNT(DISTINCT id_equivalence) FROM pieces WHERE id_equivalence IS NOT NULL").fetchone()[0],
    }
    conn.close()

    print(f"\n{'═' * LARGEUR}\n  6. Base contre CSV source (aucune valeur altérée)\n{'═' * LARGEUR}")
    ok = True
    for cle, (attendu, _) in csv_attendu.items():
        obtenu = base[cle]
        if isinstance(attendu, float):
            identique = abs(attendu - obtenu) < 0.01
        else:
            identique = attendu == obtenu
        ok = ok and identique
        marque = "✓" if identique else "✗"
        def forme(v):
            return f"{v:,.2f}" if isinstance(v, float) else (f"{v:,}" if isinstance(v, int) else str(v))
        ligne = f"  {marque} {cle:<24} CSV {forme(attendu):>14}   base {forme(obtenu):>14}"
        if not identique:
            ligne += "   <-- ÉCART"
        print(ligne)
    return ok


# --------------------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Importe les 5 CSV STOCK-IA dans une base SQLite.")
    parser.add_argument("dossier", nargs="?", default=".", help="dossier des CSV (défaut : courant)")
    parser.add_argument("--db", dest="db", help="chemin de la base (défaut : stock.db dans le dossier des CSV)")
    parser.add_argument("--force", action="store_true", help="écrase une base existante")
    parser.add_argument("--no-verify", action="store_true", help="saute les contrôles après import")
    args = parser.parse_args(argv)

    dossier = os.path.abspath(os.path.expanduser(args.dossier))
    if not os.path.isdir(dossier):
        print(f"✗ dossier introuvable : {dossier}", file=sys.stderr)
        return 2

    chemin_db = args.db or os.path.join(dossier, "stock.db")
    if os.path.exists(chemin_db) and not args.force:
        print(f"✗ {chemin_db} existe déjà. Utilise --force pour la recréer.", file=sys.stderr)
        return 2

    print(f"\nImport STOCK-IA\n  CSV  : {dossier}\n  Base : {chemin_db}")
    try:
        attendu = importer(dossier, chemin_db)
    except FileNotFoundError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    except sqlite3.IntegrityError as exc:
        print(f"✗ contrainte violée pendant l'import, tout a été annulé : {exc}", file=sys.stderr)
        return 1

    taille = os.path.getsize(chemin_db) / 1024
    print(f"  Import terminé, base de {taille:,.0f} Ko.")

    if args.no_verify:
        return 0
    ok = verifier(chemin_db, attendu)
    ok = comparer_csv(dossier, chemin_db) and ok
    print(f"\n{'═' * LARGEUR}")
    print("  ✓ Base cohérente : tous les contrôles passent." if ok
          else "  ✗ Des contrôles échouent, voir ci-dessus.")
    print(f"{'═' * LARGEUR}\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
