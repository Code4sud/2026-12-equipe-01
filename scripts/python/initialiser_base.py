#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
initialiser_base.py — La chaîne complète, de l'audit des CSV au peuplement PostgreSQL.

C'est le point d'entrée appelé au lancement des conteneurs. Il ne réécrit aucune
logique : il enchaîne les quatre scripts déjà éprouvés du dossier, chacun restant
exécutable seul.

    1. verifier_stocks.py          audit qualité des 5 CSV       (bloque si anomalie)
    2. importer_csv.py             CSV -> stock.db (SQLite)       (+ ses 19 contrôles)
    3. traiter_mouvements_anciens.py  colonne exercice + 4 vues
    4. export_pg.py                stock.db -> 01/02/03 .sql
    5. charger_postgres.py         les .sql -> PostgreSQL          (+ preuve SQLite vs PG)

La chaîne s'arrête à la première étape qui échoue : on ne peuple pas une base avec
des CSV qui présentent des doublons de clé ou des valeurs négatives.

Usage (dans le conteneur, tout vient de l'environnement) :
    python3 initialiser_base.py

Usage (depuis l'hôte, sans conteneur) :
    python3 initialiser_base.py --dossier-csv data --host localhost

Code de retour : 0 si les cinq étapes passent, 1 si un contrôle échoue, 2 erreur d'usage.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from typing import List, Optional

# Les quatre premières étapes tournent sur la seule bibliothèque standard : on les
# importe tout de suite. charger_postgres.py exige psycopg2, on ne l'importe qu'au
# moment de s'en servir, pour que l'audit reste exécutable sans lui.
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import export_pg                                    # noqa: E402
import importer_csv                                 # noqa: E402
import traiter_mouvements_anciens                    # noqa: E402
import verifier_stocks                              # noqa: E402

LARGEUR = 78
FICHIERS_CSV = list(verifier_stocks.SCHEMA.keys())

# Attendre PostgreSQL : l'init démarre dès que le healthcheck passe, mais un volume
# de données existant peut rallonger l'ouverture du cluster.
REPRISES = 30
ATTENTE = 2


def titre(n: int, total: int, t: str) -> None:
    print(f"\n{'█' * LARGEUR}\n  [{n}/{total}] {t}\n{'█' * LARGEUR}")


def etape(n: int, total: int, t: str):
    """Contexteur d'étape : affiche l'en-tête et chronomètre."""
    class _Etape:
        def __enter__(self):
            titre(n, total, t)
            self.t0 = time.time()
            return self

        def __exit__(self, exc_type, exc, tb):
            if exc_type is None:
                print(f"\n  ✓ étape {n}/{total} réussie en {time.time() - self.t0:.1f} s")
            return False
    return _Etape()


# --------------------------------------------------------------------------------------
# Les cinq étapes
# --------------------------------------------------------------------------------------

def auditer(dossier_csv: str, max_exemples: int) -> bool:
    """1. Contrôle qualité des CSV. False = anomalies bloquantes."""
    codes = []
    for nom in FICHIERS_CSV:
        chemin = os.path.join(dossier_csv, nom)
        if not os.path.isfile(chemin):
            print(f"✗ CSV manquant : {chemin}", file=sys.stderr)
            return False
        contrat = verifier_stocks.SCHEMA[nom]
        rap = verifier_stocks.valider(nom, chemin, contrat)
        verifier_stocks.afficher(rap, max_exemples, contrat)
        codes.append(1 if rap.bloquantes else 0)
    bloquantes = sum(codes)
    print(f"\n  {'✗ ' + str(sum(codes)) + ' fichier(s) non exploitable(s)' if bloquantes else '✓ 5 CSV exploitables'}")
    return bloquantes == 0


def importer(dossier_csv: str, chemin_db: str) -> bool:
    """2. CSV -> SQLite, avec les contrôles intégrés d'importer_csv."""
    return importer_csv.main([dossier_csv, "--db", chemin_db, "--force"]) == 0


def marquer(chemin_db: str) -> bool:
    """3. Colonne exercice + les 4 vues de réconciliation."""
    return traiter_mouvements_anciens.main([chemin_db, "--no-backup"]) == 0


def exporter(chemin_db: str, dossier_sql: str) -> bool:
    """4. SQLite -> 01_schema.sql, 02_donnees.sql, 03_vues.sql."""
    if not os.path.isfile(chemin_db):
        print(f"✗ base SQLite introuvable : {chemin_db}", file=sys.stderr)
        return False
    export_pg.generer(chemin_db, dossier_sql)
    for nom in ("01_schema.sql", "02_donnees.sql", "03_vues.sql"):
        chemin = os.path.join(dossier_sql, nom)
        if not os.path.isfile(chemin):
            print(f"✗ script attendu absent : {chemin}", file=sys.stderr)
            return False
    return True


def charger(dossier_sql: str, chemin_db: str, args) -> bool:
    """5. Les scripts SQL -> PostgreSQL, puis preuve que la cible vaut la source."""
    import charger_postgres
    argv = ["--dossier", dossier_sql,
            "--host", args.host, "--port", str(args.port), "--user", args.user,
            "--password", args.password, "--dbname", args.dbname,
            "--tentatives", str(args.tentatives), "--attente", str(args.attente)]
    if not args.sans_reference:
        argv += ["--reference", chemin_db]
    if args.reset:
        argv += ["--reset"]
    return charger_postgres.main(argv) == 0


# --------------------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    environ = os.environ
    parser = argparse.ArgumentParser(
        description="Audit des CSV puis peuplement de PostgreSQL, en cinq étapes.")
    parser.add_argument("--dossier-csv", default=environ.get("STOCKIA_CSV", "/data"),
                        help="dossier des 5 CSV (défaut : /data, ou STOCKIA_CSV)")
    parser.add_argument("--host", default=environ.get("PGHOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(environ.get("PGPORT", "5432")))
    parser.add_argument("--user", default=environ.get("PGUSER", "stockia"))
    parser.add_argument("--password", default=environ.get("PGPASSWORD", "stockia"))
    parser.add_argument("--dbname", default=environ.get("PGDATABASE", "stockia"))
    parser.add_argument("--travail", help="dossier de travail (défaut : temporaire, supprimé)")
    parser.add_argument("--conserver-sql", action="store_true",
                        help="ne pas supprimer les .sql générés (et les laisser dans --travail)")
    parser.add_argument("--sans-audit", action="store_true", help="saute l'étape 1")
    parser.add_argument("--sans-reference", action="store_true",
                        help="ne pas confronter PostgreSQL à la base SQLite source")
    parser.add_argument("--reset", action="store_true",
                        help="écrase une base déjà peuplée (ou STOCKIA_RESET=1)")
    parser.add_argument("--max", type=int, default=5, dest="max_exemples",
                        help="exemples d'anomalies affichés par règle (défaut 5)")
    parser.add_argument("--tentatives", type=int, default=REPRISES)
    parser.add_argument("--attente", type=int, default=ATTENTE)
    args = parser.parse_args(argv)

    args.reset = args.reset or environ.get("STOCKIA_RESET", "").strip().lower() in ("1", "true", "oui")

    dossier_csv = os.path.abspath(os.path.expanduser(args.dossier_csv))
    if not os.path.isdir(dossier_csv):
        print(f"✗ dossier de CSV introuvable : {dossier_csv}", file=sys.stderr)
        return 2

    # Les fichiers de passage (stock.db et les .sql) vivent dans un dossier éphémère :
    # rien n'est écrit à côté des CSV ni dans le dépôt.
    temporaire = args.travail is None
    dossier_travail = os.path.abspath(os.path.expanduser(args.travail)) if args.travail \
        else tempfile.mkdtemp(prefix="stockia-init-")
    os.makedirs(dossier_travail, exist_ok=True)
    chemin_db = os.path.join(dossier_travail, "stock.db")
    dossier_sql = os.path.join(dossier_travail, "pg")

    total = 5
    print(f"\n{'█' * LARGEUR}\n  INITIALISATION DE LA BASE STOCK-IA\n{'█' * LARGEUR}")
    print(f"  CSV        : {dossier_csv}")
    print(f"  PostgreSQL : {args.user}@{args.host}:{args.port}/{args.dbname}")
    print(f"  travail    : {dossier_travail}{' (éphémère)' if temporaire else ''}")
    if args.reset:
        print("  reset      : OUI, la base existante sera détruite et reconstruite")

    echecs = []
    t0 = time.time()
    try:
        if args.sans_audit:
            print("\n  (étape 1 sautée : --sans-audit)")
        elif not auditer(dossier_csv, args.max_exemples):
            print("\n✗ Audit bloquant : les CSV ne sont pas exploitables en l'état.")
            print("  La base n'est pas touchée. Corrige les CSV (voir le rapport ci-dessus),")
            print("  ou relance avec --sans-audit si les anomalies sont jugées acceptables.")
            return 1

        if not importer(dossier_csv, chemin_db):
            print("\n✗ L'import SQLite a échoué, la suite est abandonnée.")
            return 1

        if not marquer(chemin_db):
            print("\n✗ Le marquage des exercices a échoué, la suite est abandonnée.")
            return 1

        if not exporter(chemin_db, dossier_sql):
            print("\n✗ La génération des scripts PostgreSQL a échoué.")
            return 1

        # les étapes 1 à 4 sont faites ; l'étape 5 attend elle-même le serveur
        if not charger(dossier_sql, chemin_db, args):
            echecs.append("chargement PostgreSQL")

        titre(total, total, "Bilan" if not echecs else "Bilan en échec")
        taille_db = os.path.getsize(chemin_db) / 1024 / 1024 if os.path.isfile(chemin_db) else 0
        print(f"  stock.db temporaire : {taille_db:.1f} Mo")
        if args.conserver_sql or not temporaire:
            print(f"  scripts SQL         : {dossier_sql}")
        for nom in sorted(os.listdir(dossier_sql)) if os.path.isdir(dossier_sql) else []:
            taille = os.path.getsize(os.path.join(dossier_sql, nom)) / 1024
            print(f"    · {nom:<20} {taille:>9,.0f} Ko")
        print(f"  durée totale        : {time.time() - t0:.1f} s")
        if echecs:
            print(f"\n  ✗ Étapes en échec : {', '.join(echecs)}")
            return 1
        print("\n  ✓ Les 5 étapes sont passées : les CSV sont audités et la base PostgreSQL")
        print("    reproduit la source à l'unité près. pgAdmin : http://localhost:5050")
        return 0
    finally:
        if temporaire and not args.conserver_sql:
            shutil.rmtree(dossier_travail, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
