#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
traiter_mouvements_anciens.py — Traitement des mouvements de stock antérieurs à 2026.

CE QUE LE DIAGNOSTIC A MONTRÉ (à lire avant de juger le traitement)
--------------------------------------------------------------------
Le document de passation demandait de « valider avec le métier » la présence de
mouvements remontant à 2004. La vérification montre que la date n'est pas le
problème : les mouvements ne se réconcilient avec le stock sur AUCUNE période.

    solde cumulé des mouvements : -27 227 unités
    stock physique en base      :   5 589 unités
    couples (magasin, pièce) dont le solde est positif : 0 sur 5 877
    couples en solde négatif    : 3 939
    ratio                      : 9,6 sorties pour 1 entrée
    entrées avant 2010          : 0 (pour 907 sorties)

Autrement dit : les mouvements ont été générés indépendamment du stock, comme
il est fréquent dans un jeu de données de hackathon. Décaler des dates ne
corrige rien, et supprimer les lignes anciennes non plus (les 372 mouvements
de 2026 sont eux aussi en solde négatif, -4 506 unités).

TRAITEMENT APPLIQUÉ (non destructif, réversible)
------------------------------------------------
1. une colonne `exercice` (année de `date_mvt`), pour segmenter sans juger ;
2. quatre vues : l'exercice 2026, l'historique, la réconciliation par exercice
   et la réconciliation par couple (magasin, pièce) ;
3. AUCUNE ligne supprimée, aucune date modifiée, aucune valeur inventée.

Usage :
    python3 traiter_mouvements_anciens.py [<chemin stock.db>] [--no-backup]

Le script est idempotent : le relancer ne casse rien.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import sqlite3
import sys

LARGEUR = 78

# La photographie de stock est datée du 2026-12-09 : c'est la frontière retenue.
ANNEE_EXTRACTION = 2026

COLONNE = "exercice"

VUES = {
    # --- l'exercice en cours, celui qui parle du stock actuel -------------------------
    "v_mouvement_exercice_courant": f"""
        SELECT * FROM mouvement_stock WHERE {COLONNE} = {ANNEE_EXTRACTION}
    """,
    # --- tout le reste : conservé, mais hors du périmètre de l'exercice ---------------
    "v_mouvement_historique": f"""
        SELECT * FROM mouvement_stock WHERE {COLONNE} < {ANNEE_EXTRACTION}
    """,
    # --- la réconciliation, exercice par exercice -------------------------------------
    "v_reconciliation_exercice": """
        SELECT exercice,
               COUNT(*)                                                          AS nb_mouvements,
               SUM(CASE WHEN mouvement_type = 'Entrée' THEN 1 ELSE 0 END)        AS nb_entrees,
               SUM(CASE WHEN mouvement_type = 'Sortie' THEN 1 ELSE 0 END)        AS nb_sorties,
               COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée' THEN quantite ELSE 0 END), 0)
                                                                                 AS qte_entrees,
               COALESCE(SUM(CASE WHEN mouvement_type = 'Sortie' THEN quantite ELSE 0 END), 0)
                                                                                 AS qte_sorties,
               COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée'
                                 THEN quantite ELSE -quantite END), 0)            AS solde,
               CASE WHEN COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée'
                                 THEN quantite ELSE -quantite END), 0) < 0
                    THEN 'NON RECONCILIE' ELSE 'ok' END                          AS verdict
        FROM mouvement_stock
        GROUP BY exercice
        ORDER BY exercice
    """,
    # --- la réconciliation, couple par couple, face au stock réel ---------------------
    "v_reconciliation_stock": """
        SELECT s.id_mag, s.id_piece, m.code AS magasin, p.code AS piece,
               s.stock_physique,
               COALESCE(v.solde, 0)                  AS solde_mouvements,
               s.stock_physique - COALESCE(v.solde, 0) AS ecart,
               COALESCE(v.nb, 0)                     AS nb_mouvements,
               CASE WHEN COALESCE(v.solde, 0) < 0 THEN 1 ELSE 0 END AS solde_negatif
        FROM stock_mag s
        JOIN magasin m ON m.id = s.id_mag
        JOIN pieces  p ON p.id = s.id_piece
        LEFT JOIN (
            SELECT id_mag, id_piece, COUNT(*) AS nb,
                   SUM(CASE WHEN mouvement_type = 'Entrée'
                            THEN quantite ELSE -quantite END) AS solde
            FROM mouvement_stock
            GROUP BY id_mag, id_piece
        ) v ON v.id_mag = s.id_mag AND v.id_piece = s.id_piece
    """,
}


def colonne_existe(conn: sqlite3.Connection, table: str, colonne: str) -> bool:
    return any(r[1] == colonne for r in conn.execute(f"PRAGMA table_info({table})"))


def traiter(chemin_db: str, backup: bool = True) -> None:
    conn = sqlite3.connect(chemin_db)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    if backup:
        horodatage = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        copie = f"{chemin_db}.bak-{horodatage}"
        conn.close()
        shutil.copy2(chemin_db, copie)
        print(f"  sauvegarde : {copie} ({os.path.getsize(copie) / 1024 / 1024:.1f} Mo)")
        conn = sqlite3.connect(chemin_db)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")

    deja = colonne_existe(conn, "mouvement_stock", COLONNE)
    if not deja:
        conn.execute(
            f"ALTER TABLE mouvement_stock ADD COLUMN {COLONNE} INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            f"UPDATE mouvement_stock SET {COLONNE} = "
            "CAST(strftime('%Y', date_mvt) AS INTEGER)")
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_mvt_exercice ON mouvement_stock({COLONNE})")
        print("  colonne `exercice` ajoutée et renseignée depuis date_mvt.")
    else:
        print("  colonne `exercice` déjà présente : rien à migrer.")

    for nom, sql in VUES.items():
        conn.execute(f"CREATE VIEW IF NOT EXISTS {nom} AS {sql}")
    print(f"  vues créées ou vérifiées : {len(VUES)}")

    conn.commit()
    conn.close()


def rapport(chemin_db: str) -> None:
    conn = sqlite3.connect(chemin_db)
    conn.row_factory = sqlite3.Row

    def titre(t: str) -> None:
        print(f"\n{'═' * LARGEUR}\n  {t}\n{'═' * LARGEUR}")

    titre("1. Segmentation par exercice")
    for r in conn.execute("SELECT exercice, COUNT(*) AS n FROM mouvement_stock "
                          "GROUP BY exercice ORDER BY exercice"):
        marque = "  <-- exercice de l'extraction" if r["exercice"] == ANNEE_EXTRACTION else ""
        print(f"  {r['exercice']}   {r['n']:>5} mouvements{marque}")
    n_courant = conn.execute(
        f"SELECT COUNT(*) FROM mouvement_stock WHERE {COLONNE} = {ANNEE_EXTRACTION}").fetchone()[0]
    n_hist = conn.execute(
        f"SELECT COUNT(*) FROM mouvement_stock WHERE {COLONNE} < {ANNEE_EXTRACTION}").fetchone()[0]
    print(f"\n  exercice {ANNEE_EXTRACTION} : {n_courant:>5} mouvements")
    print(f"  historique   : {n_hist:>5} mouvements (conservés, marqués, rien supprimé)")

    titre("2. Réconciliation : vue v_reconciliation_exercice")
    print(f"  {'ex.':<6}{'mvts':>6}{'entrées':>9}{'sorties':>9}{'solde':>10}   verdict")
    print("  " + "─" * 66)
    for r in conn.execute("SELECT * FROM v_reconciliation_exercice"):
        print(f"  {r['exercice']:<6}{r['nb_mouvements']:>6}{r['nb_entrees']:>9}"
              f"{r['nb_sorties']:>9}{r['solde']:>10,}   {r['verdict']}")

    titre("3. Réconciliation face au stock réel : vue v_reconciliation_stock")
    r = conn.execute("""SELECT COUNT(*) AS total,
                               SUM(solde_negatif) AS negatifs,
                               SUM(CASE WHEN nb_mouvements = 0 THEN 1 ELSE 0 END) AS sans_mvt,
                               SUM(CASE WHEN nb_mouvements = 0 AND ecart = 0 THEN 1 ELSE 0 END) AS zeros,
                               SUM(CASE WHEN nb_mouvements > 0 AND ecart = 0 THEN 1 ELSE 0 END) AS reconciled
                        FROM v_reconciliation_stock""").fetchone()
    print(f"  couples (magasin, pièce) en stock          : {r['total']:>6}")
    print(f"  couples dont le solde est négatif          : {r['negatifs']:>6}"
          f"  <-- sorties sans entrée correspondante")
    print(f"  couples sans aucun mouvement (0 = 0)       : {r['zeros']:>6}"
          f"  <-- ne prouve rien, ce n'est pas une réconciliation")
    print(f"  couples AVEC mouvements où stock = solde   : {r['reconciled']:>6}"
          f"  <-- le vrai chiffre à regarder")
    print(f"  couples sans mouvement, écart non nul      : {r['sans_mvt'] - r['zeros']:>6}")

    titre("4. Ce que la base permet encore de faire")
    une = lambda s: conn.execute(s).fetchone()[0]
    stock_total = une("SELECT COALESCE(SUM(stock_physique),0) FROM stock_mag")
    solde_couples = une("SELECT COALESCE(SUM(solde_mouvements),0) FROM v_reconciliation_stock")
    print(f"  Photographie fiable du stock : oui, stock_mag au 2026-12-09 "
          f"({une('SELECT COUNT(*) FROM stock_mag'):,} lignes, {stock_total:,} unités)")
    print(f"  Solde comptable depuis les mouvements : non")
    print(f"    stock physique total          : {stock_total:>8,} unités")
    print(f"    solde des mouvements (mêmes couples) : {solde_couples:>8,} unités")
    print(f"    écart réel                    : {stock_total - solde_couples:>8,} unités")
    print(f"  Saisonnalité des sorties : partiellement "
          f"({une('SELECT COUNT(*) FROM v_mouvement_exercice_courant')} mouvements sur l'exercice)")

    conn.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Marque et met en vue les mouvements antérieurs à 2026, sans rien supprimer.")
    parser.add_argument("db", nargs="?", default="stock.db", help="chemin de stock.db")
    parser.add_argument("--no-backup", action="store_true", help="ne pas sauvegarder la base avant")
    args = parser.parse_args(argv)

    chemin = os.path.abspath(os.path.expanduser(args.db))
    if not os.path.isfile(chemin):
        print(f"✗ base introuvable : {chemin}", file=sys.stderr)
        return 2

    print(f"\nTraitement des mouvements antérieurs à {ANNEE_EXTRACTION}\n  base : {chemin}")
    traiter(chemin, backup=not args.no_backup)
    rapport(chemin)

    print(f"\n{'═' * LARGEUR}")
    print("  ✓ Traitement appliqué : aucune ligne supprimée, aucune date modifiée.")
    print(f"{'═' * LARGEUR}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
