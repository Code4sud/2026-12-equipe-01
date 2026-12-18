#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_pg.py — Convertit stock.db (SQLite) en scripts SQL pour PostgreSQL.

Produit trois fichiers dans <sortie>/ :
    01_schema.sql   tables, contraintes, index, types adaptés à PostgreSQL
    02_donnees.sql  les 23 853 lignes en COPY (format texte, échappement strict)
    03_vues.sql     les 4 vues de suivi, traduites

Choix de conversion :
    - TEXT -> UUID pour les identifiants qui sont réellement des UUID
      (magasin.id, pieces.id, mouvement_stock.id_mouvement, et les clés
      étrangères correspondantes) ;
    - TEXT -> DATE pour date_extraction et date_mvt ;
    - REAL -> NUMERIC(10,2) pour les montants (2 décimales dans les données) ;
    - REAL/INTEGER -> INTEGER pour les quantités et les seuils ;
    - le nom de table « user » est un mot réservé PostgreSQL : il est entre
      guillemets doubles ;
    - l'unicité de user.email était insensible à la casse (COLLATE NOCASE) :
      rendue par un index unique sur lower(email) ;
    - les 3 désignations contenant tabulation ou saut de ligne sont échappées
      en \\t et \\n, comme l'exige le format texte de COPY.

Usage :
    python3 export_pg.py <chemin stock.db> <dossier de sortie>
"""

from __future__ import annotations

import csv
import os
import sqlite3
import sys

SCHEMA_SQL = r"""
SET client_min_messages = warning;

-- =====================================================================
-- STOCK-IA : schéma PostgreSQL, dérivé de stock.db (SQLite)
-- =====================================================================

CREATE TABLE magasin (
    id                            UUID PRIMARY KEY,
    code                          TEXT NOT NULL UNIQUE,
    zone_anon                     TEXT NOT NULL,
    delai_transfert_interne_jours INTEGER NOT NULL DEFAULT 0 CHECK (delai_transfert_interne_jours >= 0),
    cout_expedition_estime        NUMERIC(10,2) NOT NULL DEFAULT 0 CHECK (cout_expedition_estime >= 0)
);
ALTER TABLE magasin OWNER TO stockia;

CREATE TABLE pieces (
    id                UUID PRIMARY KEY,
    code              TEXT NOT NULL UNIQUE,
    id_equivalence    TEXT,
    fabricant_anon    TEXT,
    type_fabricant    TEXT CHECK (type_fabricant IN ('OEM', 'EQUIPEMENTIER')),
    ids_vehicule_comp TEXT
);
ALTER TABLE pieces OWNER TO stockia;

CREATE TABLE stock_mag (
    id_mag          UUID NOT NULL REFERENCES magasin(id) ON DELETE CASCADE,
    id_piece        UUID NOT NULL REFERENCES pieces(id)  ON DELETE CASCADE,
    designation     TEXT NOT NULL,
    designation_normalisee TEXT,
    nature_libelle  TEXT CHECK (nature_libelle IN ('REEL', 'GENERIQUE', 'RENVOI', 'EQUIVALENT')),
    date_extraction DATE NOT NULL DEFAULT CURRENT_DATE,
    categorie       TEXT CHECK (categorie IN ('AUTO', 'MOTO')),
    stock_physique  INTEGER NOT NULL DEFAULT 0 CHECK (stock_physique >= 0),
    stock_reserve   INTEGER NOT NULL DEFAULT 0 CHECK (stock_reserve >= 0),
    seuil_min       INTEGER NOT NULL DEFAULT 0 CHECK (seuil_min >= 0),
    pmp_euro        NUMERIC(10,2) NOT NULL DEFAULT 0 CHECK (pmp_euro >= 0),
    PRIMARY KEY (id_mag, id_piece),
    CHECK (stock_reserve <= stock_physique)
);
ALTER TABLE stock_mag OWNER TO stockia;

CREATE TABLE mouvement_stock (
    id_mouvement   UUID PRIMARY KEY,
    code_source    TEXT UNIQUE,
    id_mag         UUID NOT NULL REFERENCES magasin(id) ON DELETE CASCADE,
    id_piece       UUID NOT NULL REFERENCES pieces(id)  ON DELETE CASCADE,
    mouvement_type TEXT NOT NULL CHECK (mouvement_type IN ('Entrée', 'Sortie')),
    quantite       INTEGER NOT NULL CHECK (quantite > 0),
    date_mvt       DATE NOT NULL,
    exercice       INTEGER NOT NULL DEFAULT 0
);
ALTER TABLE mouvement_stock OWNER TO stockia;

CREATE TABLE fournisseur (
    id_fournisseur TEXT PRIMARY KEY,
    nom            TEXT
);
ALTER TABLE fournisseur OWNER TO stockia;

CREATE TABLE catalogue (
    id_fournisseur        TEXT NOT NULL REFERENCES fournisseur(id_fournisseur) ON DELETE CASCADE,
    id_piece              UUID NOT NULL REFERENCES pieces(id) ON DELETE CASCADE,
    prix_unitaire_ht      NUMERIC(10,2) NOT NULL CHECK (prix_unitaire_ht >= 0),
    delai_livraison_jours INTEGER NOT NULL DEFAULT 0 CHECK (delai_livraison_jours >= 0),
    quantite_min_commande INTEGER NOT NULL DEFAULT 1 CHECK (quantite_min_commande > 0),
    disponibilite         TEXT NOT NULL DEFAULT 'EN_STOCK'
                          CHECK (disponibilite IN ('EN_STOCK', 'STOCK_FAIBLE', 'SUR_COMMANDE')),
    PRIMARY KEY (id_fournisseur, id_piece)
);
ALTER TABLE catalogue OWNER TO stockia;

-- « user » est un mot réservé en PostgreSQL : le nom reste entre guillemets.
CREATE TABLE "user" (
    id            UUID PRIMARY KEY,
    role          TEXT NOT NULL CHECK (role IN ('RESP', 'GEST_MAG')),
    firstname     TEXT NOT NULL,
    lastname      TEXT NOT NULL,
    email         TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    id_magasin    UUID REFERENCES magasin(id) ON DELETE SET NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE "user" OWNER TO stockia;
CREATE UNIQUE INDEX idx_user_email ON "user" (lower(email));
CREATE INDEX idx_user_magasin ON "user" (id_magasin);

-- Index utiles aux requêtes métier
CREATE INDEX idx_pieces_equivalence ON pieces (id_equivalence);
CREATE INDEX idx_stock_piece        ON stock_mag (id_piece);
CREATE INDEX idx_mvt_piece_date     ON mouvement_stock (id_piece, date_mvt);
CREATE INDEX idx_mvt_date           ON mouvement_stock (date_mvt);
CREATE INDEX idx_mvt_exercice       ON mouvement_stock (exercice);
CREATE INDEX idx_catalogue_piece    ON catalogue (id_piece);
"""

VUES_SQL = r"""
-- =====================================================================
-- Les 4 vues de suivi, traduites à l'identique depuis SQLite
-- =====================================================================

CREATE VIEW v_mouvement_exercice_courant AS
    SELECT * FROM mouvement_stock WHERE exercice = 2026;

CREATE VIEW v_mouvement_historique AS
    SELECT * FROM mouvement_stock WHERE exercice < 2026;

CREATE VIEW v_reconciliation_exercice AS
    SELECT exercice,
           COUNT(*)                                                                AS nb_mouvements,
           SUM(CASE WHEN mouvement_type = 'Entrée' THEN 1 ELSE 0 END)              AS nb_entrees,
           SUM(CASE WHEN mouvement_type = 'Sortie' THEN 1 ELSE 0 END)              AS nb_sorties,
           COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée' THEN quantite ELSE 0 END), 0)
                                                                                   AS qte_entrees,
           COALESCE(SUM(CASE WHEN mouvement_type = 'Sortie' THEN quantite ELSE 0 END), 0)
                                                                                   AS qte_sorties,
           COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée' THEN quantite ELSE -quantite END), 0)
                                                                                   AS solde,
           CASE WHEN COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée'
                                       THEN quantite ELSE -quantite END), 0) < 0
                THEN 'NON RECONCILIE' ELSE 'ok' END                                AS verdict
    FROM mouvement_stock
    GROUP BY exercice
    ORDER BY exercice;

CREATE VIEW v_reconciliation_stock AS
    SELECT s.id_mag, s.id_piece, m.code AS magasin, p.code AS piece,
           s.stock_physique,
           COALESCE(v.solde, 0)                    AS solde_mouvements,
           s.stock_physique - COALESCE(v.solde, 0) AS ecart,
           COALESCE(v.nb, 0)                       AS nb_mouvements,
           CASE WHEN COALESCE(v.solde, 0) < 0 THEN 1 ELSE 0 END AS solde_negatif
    FROM stock_mag s
    JOIN magasin m ON m.id = s.id_mag
    JOIN pieces  p ON p.id = s.id_piece
    LEFT JOIN (
        SELECT id_mag, id_piece, COUNT(*) AS nb,
               SUM(CASE WHEN mouvement_type = 'Entrée' THEN quantite ELSE -quantite END) AS solde
        FROM mouvement_stock
        GROUP BY id_mag, id_piece
    ) v ON v.id_mag = s.id_mag AND v.id_piece = s.id_piece;

ALTER VIEW v_mouvement_exercice_courant OWNER TO stockia;
ALTER VIEW v_mouvement_historique       OWNER TO stockia;
ALTER VIEW v_reconciliation_exercice    OWNER TO stockia;
ALTER VIEW v_reconciliation_stock       OWNER TO stockia;
"""

# Ordre de chargement : parents avant enfants (les clés étrangères sont vérifiées)
TABLES = [
    ("magasin",         ["id", "code", "zone_anon", "delai_transfert_interne_jours", "cout_expedition_estime"]),
    ("pieces",          ["id", "code", "id_equivalence", "fabricant_anon", "type_fabricant", "ids_vehicule_comp"]),
    ("fournisseur",     ["id_fournisseur", "nom"]),
    ("stock_mag",       ["id_mag", "id_piece", "designation", "designation_normalisee",
                         "nature_libelle", "date_extraction", "categorie",
                         "stock_physique", "stock_reserve", "seuil_min", "pmp_euro"]),
    ("mouvement_stock", ["id_mouvement", "code_source", "id_mag", "id_piece",
                         "mouvement_type", "quantite", "date_mvt", "exercice"]),
    ("catalogue",       ["id_fournisseur", "id_piece", "prix_unitaire_ht",
                         "delai_livraison_jours", "quantite_min_commande", "disponibilite"]),
]

# Colonnes à 2 décimales : on les écrit telles quelles pour ne pas perdre de centime
DECIMAUX = {"pmp_euro", "prix_unitaire_ht", "cout_expedition_estime"}

# Colonnes qui contiennent déjà leurs guillemets en base
TABLES_A_CITER = {"user"}


def echapper(valeur) -> str:
    """Format texte PostgreSQL : NULL -> \\N, et \\ \\t \\n \\r échappés."""
    if valeur is None:
        return r"\N"
    s = str(valeur)
    if s == "":
        return r"\N"
    s = (s.replace("\\", "\\\\")
          .replace("\t", "\\t")
          .replace("\n", "\\n")
          .replace("\r", "\\r"))
    return s


def formater(colonne: str, valeur) -> str:
    if valeur is None:
        return r"\N"
    if colonne in DECIMAUX:
        return f"{float(valeur):.2f}"
    return echapper(valeur)


def generer(chemin_db: str, dossier_sortie: str) -> None:
    os.makedirs(dossier_sortie, exist_ok=True)
    conn = sqlite3.connect(chemin_db)
    conn.row_factory = sqlite3.Row

    # 1. schéma
    with open(os.path.join(dossier_sortie, "01_schema.sql"), "w", encoding="utf-8") as fh:
        fh.write(SCHEMA_SQL)

    # 2. données
    chemin_donnees = os.path.join(dossier_sortie, "02_donnees.sql")
    with open(chemin_donnees, "w", encoding="utf-8") as fh:
        fh.write("SET client_min_messages = warning;\nBEGIN;\n\n")
        total = 0
        for table, colonnes in TABLES:
            nom_sql = f'"{table}"' if table in TABLES_A_CITER else table
            lignes = conn.execute(f"SELECT {', '.join(colonnes)} FROM {nom_sql}").fetchall()
            fh.write(f"-- {table} : {len(lignes)} lignes\n")
            fh.write(f"COPY {nom_sql} ({', '.join(colonnes)}) FROM stdin;\n")
            for r in lignes:
                fh.write("\t".join(formater(c, r[c]) for c in colonnes) + "\n")
            fh.write("\\.\n\n")
            total += len(lignes)
        fh.write("COMMIT;\n")

    # 3. vues
    with open(os.path.join(dossier_sortie, "03_vues.sql"), "w", encoding="utf-8") as fh:
        fh.write(VUES_SQL)

    conn.close()
    print(f"  schéma  : 01_schema.sql")
    print(f"  données : 02_donnees.sql  ({total} lignes en COPY)")
    print(f"  vues    : 03_vues.sql")


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: export_pg.py <stock.db> <dossier de sortie>", file=sys.stderr)
        return 2
    chemin_db, sortie = sys.argv[1], sys.argv[2]
    if not os.path.isfile(chemin_db):
        print(f"introuvable : {chemin_db}", file=sys.stderr)
        return 2
    print("Génération des scripts PostgreSQL")
    generer(chemin_db, sortie)
    return 0


if __name__ == "__main__":
    sys.exit(main())
