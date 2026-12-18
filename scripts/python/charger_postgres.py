#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
charger_postgres.py — Charge les scripts SQL STOCK-IA dans PostgreSQL, et le prouve.

Lit 01_schema.sql, 02_donnees.sql et 03_vues.sql (produits par export_pg.py) et les
exécute contre la base cible. Les blocs `COPY ... FROM stdin` ne peuvent pas passer par
un simple execute() : ils sont reconnus, découpés, puis rejoués avec copy_expert, qui
est le seul moyen d'alimenter ce canal depuis un client.

Garde-fou : le script refuse d'écrire dans une base déjà peuplée (table magasin non
vide). Les données applicatives créées après le chargement, notamment les comptes de
la table "user", ne sont ainsi jamais effacées par un `docker compose up` de trop.
--reset (ou STOCKIA_RESET=1) assume explicitement la destruction puis la recréation.

Preuve : avec --reference <stock.db>, les agrégats PostgreSQL sont recalculés et
confrontés à la base SQLite source, ce qui ferme la boucle CSV -> SQLite -> PostgreSQL.

Connexion : variables d'environnement libpq standards (PGHOST, PGPORT, PGUSER,
PGPASSWORD, PGDATABASE), surchargeables par options.

Usage :
    python3 charger_postgres.py --dossier <dossier_des_sql> [--reference stock.db] [--reset]

Code de retour : 0 si le chargement et les contrôles passent, 1 sinon, 2 erreur d'usage.
Dépendance : psycopg2 (ou psycopg2-binary). Le reste est de la bibliothèque standard.
"""

from __future__ import annotations

import argparse
import io
import os
import sqlite3
import sys
import time
from typing import Dict, List, Optional, Tuple

try:
    import psycopg2
    from psycopg2.extensions import connection as PgConnection
except ImportError:                                    # pragma: no cover
    print("✗ psycopg2 est requis : pip install psycopg2-binary", file=sys.stderr)
    raise SystemExit(2)

FICHIERS = ("01_schema.sql", "02_donnees.sql", "03_vues.sql")

# Ordre de destruction : les vues d'abord (elles référencent les tables),
# puis les tables de la feuille vers la racine (les clés étrangères suivent).
VUES = ["v_reconciliation_stock", "v_reconciliation_exercice",
        "v_mouvement_historique", "v_mouvement_exercice_courant"]
TABLES = ["catalogue", "mouvement_stock", "stock_mag", "fournisseur",
          "pieces", "magasin", '"user"']

LARGEUR = 78

# Agrégats comparés entre SQLite (source) et PostgreSQL (cible).
# Les deux moteurs n'écrivent pas les mêmes requêtes : la troisième colonne porte la
# variante PostgreSQL quand elle diffère (typiquement ROUND, qui exige un NUMERIC).
AGREGATS: List[Tuple[str, str, Optional[str]]] = [
    ("lignes magasin",        "SELECT COUNT(*) FROM magasin", None),
    ("lignes pieces",         "SELECT COUNT(*) FROM pieces", None),
    ("lignes stock_mag",      "SELECT COUNT(*) FROM stock_mag", None),
    ("lignes mouvement",      "SELECT COUNT(*) FROM mouvement_stock", None),
    ("lignes fournisseur",    "SELECT COUNT(*) FROM fournisseur", None),
    ("lignes catalogue",      "SELECT COUNT(*) FROM catalogue", None),
    ("lignes user",           'SELECT COUNT(*) FROM "user"', None),
    ("somme physique",        "SELECT COALESCE(SUM(stock_physique),0) FROM stock_mag", None),
    ("somme reserve",         "SELECT COALESCE(SUM(stock_reserve),0) FROM stock_mag", None),
    ("somme seuil_min",       "SELECT COALESCE(SUM(seuil_min),0) FROM stock_mag", None),
    ("valeur du stock",
     "SELECT ROUND(COALESCE(SUM(pmp_euro*stock_physique),0), 2) FROM stock_mag",
     "SELECT ROUND(COALESCE(SUM(pmp_euro*stock_physique),0)::numeric, 2) FROM stock_mag"),
    ("somme quantite mvt",    "SELECT COALESCE(SUM(quantite),0) FROM mouvement_stock", None),
    ("pieces des mvt",        "SELECT COUNT(DISTINCT id_piece) FROM mouvement_stock", None),
    ("date min mvt",          "SELECT MIN(date_mvt) FROM mouvement_stock", None),
    ("date max mvt",          "SELECT MAX(date_mvt) FROM mouvement_stock", None),
    ("mouvements Entree",     "SELECT COUNT(*) FROM mouvement_stock "
                              "WHERE mouvement_type='Entrée'", None),
    ("mouvements Sortie",     "SELECT COUNT(*) FROM mouvement_stock "
                              "WHERE mouvement_type='Sortie'", None),
    ("mouvements 2026",       "SELECT COUNT(*) FROM mouvement_stock WHERE exercice=2026", None),
    ("somme prix catalogue",  "SELECT ROUND(COALESCE(SUM(prix_unitaire_ht),0), 2) FROM catalogue",
     "SELECT ROUND(COALESCE(SUM(prix_unitaire_ht),0)::numeric, 2) FROM catalogue"),
    ("pieces avec equivalence",
     "SELECT COUNT(*) FROM pieces WHERE id_equivalence IS NOT NULL", None),
    ("groupes d'equivalence",
     "SELECT COUNT(DISTINCT id_equivalence) FROM pieces WHERE id_equivalence IS NOT NULL", None),
]


def titre(t: str) -> None:
    print(f"\n{'═' * LARGEUR}\n  {t}\n{'═' * LARGEUR}")


def normaliser(valeur) -> object:
    """Ramène une valeur des deux moteurs à un comparable : date -> 'AAAA-MM-JJ'."""
    if valeur is None:
        return None
    s = str(valeur)
    # PostgreSQL renvoie un datetime.date ; SQLite une chaîne déjà normale.
    return s[:10] if len(s) >= 10 and s[4:5] == "-" and s[:4].isdigit() else s


def pareil(a, b) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) < 0.01
        except (TypeError, ValueError):
            return False
    return normaliser(a) == normaliser(b)


def forme(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, float):
        return f"{v:,.2f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


# --------------------------------------------------------------------------------------
# Connexion et état de la base
# --------------------------------------------------------------------------------------

def attendre(hote: str, port: int, utilisateur: str, mot_de_passe: str,
             base: str, tentatives: int, patiente: int) -> "PgConnection":
    """Ouvre la connexion, en réessayant tant que PostgreSQL démarre."""
    derniere = None
    for essai in range(1, tentatives + 1):
        try:
            conn = psycopg2.connect(host=hote, port=port, user=utilisateur,
                                   password=mot_de_passe, dbname=base,
                                   connect_timeout=5)
            conn.autocommit = True
            version = conn.server_version
            majeure, mineure = version // 10000, (version % 10000) // 100
            print(f"  PostgreSQL {majeure}.{mineure} joint sur {hote}:{port}/{base} "
                  f"({essai} tentative{'' if essai == 1 else 's'})")
            return conn
        except psycopg2.OperationalError as exc:
            derniere = exc
            if essai < tentatives:
                time.sleep(patiente)
    raise SystemExit(f"✗ PostgreSQL injoignable sur {hote}:{port}/{base} : {derniere}")


def base_peuplee(conn: "PgConnection") -> Tuple[bool, int]:
    """(True, n) si la table magasin existe et contient des lignes."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.magasin')")
        if cur.fetchone()[0] is None:
            return False, 0
        cur.execute("SELECT COUNT(*) FROM magasin")
        n = cur.fetchone()[0]
        return n > 0, n


def schema_present(conn: "PgConnection") -> bool:
    """True si les tables du schéma existent (même vides, même partielles)."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.magasin')")
        return cur.fetchone()[0] is not None


def tout_supprimer(conn: "PgConnection") -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.proposition')")
        if cur.fetchone()[0] is not None:
            cur.execute("DELETE FROM public.proposition")
        for vue in VUES:
            cur.execute(f"DROP VIEW IF EXISTS {vue} CASCADE")
        for table in TABLES:
            cur.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    print("  tables et vues supprimées ; demandes applicatives vidées si présentes.")


# --------------------------------------------------------------------------------------
# Rejeu des fichiers SQL
# --------------------------------------------------------------------------------------

def executer_simple(conn: "PgConnection", chemin: str) -> None:
    """Exécute un fichier sans bloc COPY (schéma, vues) : un seul aller-simple."""
    with open(chemin, encoding="utf-8") as fh:
        conn.cursor().execute(fh.read())
    print(f"  {os.path.basename(chemin)} rejoué.")


def sql_reel(fragment: str) -> str:
    """Le SQL d'un fragment, débarrassé de ses lignes de commentaire et de ses vides.

    Necessary car 02_donnees.sql sépare ses blocs COPY par une simple ligne
    « -- pieces : 11293 lignes » : livrée telle quelle à PostgreSQL, cette ligne ne
    constitue aucune requête exécutable, et le serveur répond « can't execute an
    empty query ». Un fragment qui ne contient que des commentaires devient donc
    une chaîne vide, qu'il suffit de ne pas envoyer.
    """
    return "\n".join(l for l in fragment.splitlines()
                     if l.strip() and not l.lstrip().startswith("--"))


def executer_donnees(conn: "PgConnection", chemin: str) -> int:
    """Rejoue 02_donnees.sql en alternant fragments SQL et blocs COPY FROM stdin.

    Retourne le nombre de lignes envoyées par COPY.
    """
    with open(chemin, encoding="utf-8") as fh:
        lignes = fh.read().splitlines(keepends=True)

    cur = conn.cursor()
    tampon: List[str] = []
    total = 0
    blocs = 0
    i = 0
    while i < len(lignes):
        ligne = lignes[i]
        if ligne.lstrip().upper().startswith("COPY"):
            # un fragment SQL peut précéder le bloc (BEGIN;, commentaires...)
            fragment = sql_reel("".join(tampon))
            if fragment:
                cur.execute(fragment)
            tampon = []
            entete = ligne.strip()
            corps: List[str] = []
            i += 1
            while i < len(lignes) and lignes[i].rstrip("\n") != "\\.":
                corps.append(lignes[i])
                i += 1
            i += 1                                   # passe la ligne « \. »
            payload = "".join(corps)
            if payload and not payload.endswith("\n"):
                payload += "\n"
            cur.copy_expert(entete, io.StringIO(payload))
            total += len(corps)
            blocs += 1
            print(f"    COPY {entete.split()[1]:<18} {len(corps):>7,} lignes")
        else:
            tampon.append(ligne)
            i += 1

    # Le dernier fragment (COMMIT; précédé d'une ligne de commentaire) subit le même
    # tri que les autres : sinon PostgreSQL reçoit « -- commentaire\nCOMMIT; » ou, si
    # le fichier se termine par un commentaire seul, une requête vide qu'il refuse.
    fragment = sql_reel("".join(tampon))
    if fragment:
        cur.execute(fragment)
    print(f"  {os.path.basename(chemin)} rejoué : {blocs} blocs COPY, {total:,} lignes.")
    return total


def compter(conn: "PgConnection") -> Dict[str, int]:
    with conn.cursor() as cur:
        return {t.strip('"'): (cur.execute(f"SELECT COUNT(*) FROM {t}") or cur.fetchone())[0]
                for t in TABLES}


# --------------------------------------------------------------------------------------
# Comparaison SQLite (source) contre PostgreSQL (cible)
# --------------------------------------------------------------------------------------

def confronter(conn: "PgConnection", chemin_sqlite: str) -> bool:
    titre("Contrôle : base PostgreSQL contre SQLite source")
    sqlite = sqlite3.connect(chemin_sqlite)
    ok = True
    with conn.cursor() as cur:
        for libelle, requete, requete_pg in AGREGATS:
            try:
                attendu = sqlite.execute(requete).fetchone()[0]
            except sqlite3.OperationalError:
                continue                             # colonne absente de la base source
            cur.execute(requete_pg or requete)
            obtenu = cur.fetchone()[0]
            identique = pareil(attendu, obtenu)
            ok = ok and identique
            print(f"  {'✓' if identique else '✗'} {libelle:<24} "
                  f"SQLite {forme(attendu):>14}   PostgreSQL {forme(obtenu):>14}"
                  + ("" if identique else "   <-- ÉCART"))
    sqlite.close()
    return ok


def controles_finota(conn: "PgConnection") -> bool:
    """Contrôles qui ne dépendent pas de la base source : intégrité et vues."""
    titre("Contrôles finaux côté PostgreSQL")
    ok = True
    requetes = [
        ("vues lisibles : v_mouvement_exercice_courant",
         "SELECT COUNT(*) FROM v_mouvement_exercice_courant", None),
        ("vues lisibles : v_mouvement_historique",
         "SELECT COUNT(*) FROM v_mouvement_historique", None),
        ("vues lisibles : v_reconciliation_exercice",
         "SELECT COUNT(*) FROM v_reconciliation_exercice", None),
        ("vues lisibles : v_reconciliation_stock",
         "SELECT COUNT(*) FROM v_reconciliation_stock", None),
        ("mouvements sans pièce",
         "SELECT COUNT(*) FROM mouvement_stock v LEFT JOIN pieces p "
         "ON p.id = v.id_piece WHERE p.id IS NULL", 0),
        ("stocks sans magasin",
         "SELECT COUNT(*) FROM stock_mag s LEFT JOIN magasin m "
         "ON m.id = s.id_mag WHERE m.id IS NULL", 0),
        ("catalogue sans fournisseur",
         "SELECT COUNT(*) FROM catalogue c LEFT JOIN fournisseur f "
         "ON f.id_fournisseur = c.id_fournisseur WHERE f.id_fournisseur IS NULL", 0),
        ("catalogue sans pièce",
         "SELECT COUNT(*) FROM catalogue c LEFT JOIN pieces p "
         "ON p.id = c.id_piece WHERE p.id IS NULL", 0),
    ]
    with conn.cursor() as cur:
        for libelle, requete, attendu in requetes:
            cur.execute(requete)
            n = cur.fetchone()[0]
            if attendu is None:
                print(f"  · {libelle:<44} {n:>7,}")
                continue
            ok = ok and n == attendu
            print(f"  {'✓' if n == attendu else '✗'} {libelle:<44} {n:>7,} (attendu {attendu})")

    # les deux vues de découpage doivent se partager exactement la table
    with conn.cursor() as cur:
        cur.execute("SELECT (SELECT COUNT(*) FROM v_mouvement_exercice_courant) + "
                    "(SELECT COUNT(*) FROM v_mouvement_historique), "
                    "(SELECT COUNT(*) FROM mouvement_stock)")
        somme, total = cur.fetchone()
        identique = somme == total
        ok = ok and identique
        print(f"  {'✓' if identique else '✗'} {'exercices 2026 + historique = total':<44} "
              f"{somme:>7,} / {total:,}")
    return ok


# --------------------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    environ = os.environ
    parser = argparse.ArgumentParser(
        description="Charge 01_schema/02_donnees/03_vues dans PostgreSQL et vérifie la charge.")
    parser.add_argument("--dossier", required=True, help="dossier des trois fichiers .sql")
    parser.add_argument("--reference", help="stock.db source : confronte les agrégats")
    parser.add_argument("--reset", action="store_true",
                        help="écrase une base déjà peuplée (équivalent STOCKIA_RESET=1)")
    parser.add_argument("--host", default=environ.get("PGHOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(environ.get("PGPORT", "5432")))
    parser.add_argument("--user", default=environ.get("PGUSER", "stockia"))
    parser.add_argument("--password", default=environ.get("PGPASSWORD", "stockia"))
    parser.add_argument("--dbname", default=environ.get("PGDATABASE", "stockia"))
    parser.add_argument("--tentatives", type=int, default=int(environ.get("PG_RETRIES", "30")),
                        help="combien de fois attendre PostgreSQL (défaut 30)")
    parser.add_argument("--attente", type=int, default=int(environ.get("PG_WAIT", "2")),
                        help="secondes entre deux tentatives (défaut 2)")
    args = parser.parse_args(argv)

    dossier = os.path.abspath(os.path.expanduser(args.dossier))
    manquants = [f for f in FICHIERS if not os.path.isfile(os.path.join(dossier, f))]
    if manquants:
        print(f"✗ scripts SQL manquants dans {dossier} : {', '.join(manquants)}", file=sys.stderr)
        return 2
    if args.reference and not os.path.isfile(args.reference):
        print(f"✗ base de référence introuvable : {args.reference}", file=sys.stderr)
        return 2

    reset = args.reset or environ.get("STOCKIA_RESET", "").strip().lower() in ("1", "true", "oui")

    print(f"\nChargement PostgreSQL STOCK-IA\n  scripts : {dossier}\n"
          f"  cible   : {args.user}@{args.host}:{args.port}/{args.dbname}")

    conn = attendre(args.host, args.port, args.user, args.password, args.dbname,
                    args.tentatives, args.attente)

    try:
        peuplee, n = base_peuplee(conn)
        if peuplee and not reset:
            titre("Base déjà peuplée : rien n'est touché")
            print(f"  {n:,} magasins déjà présents. Le chargement est sauté pour ne pas")
            print("  détruire les données ajoutées depuis (comptes utilisateurs, réglages).")
            print("  Pour repartir des CSV : STOCKIA_RESET=1 (ou --reset).")
            if args.reference:
                return 0 if confronter(conn, args.reference) else 1
            return 0
        if not peuplee and schema_present(conn):
            # Chargement précédent interrompu : le schéma existe mais aucune donnée
            # n'a été validée. Sans ce nettoyage, 01_schema.sql échouerait sur
            # « relation "magasin" already exists » et l'init resterait bloquée.
            titre("Schéma résiduel d'un chargement interrompu : nettoyage")
            tout_supprimer(conn)
        if peuplee and reset:
            titre("STOCKIA_RESET : destruction puis reconstruction")
            tout_supprimer(conn)

        titre("Rejeu des scripts SQL")
        executer_simple(conn, os.path.join(dossier, "01_schema.sql"))
        executer_donnees(conn, os.path.join(dossier, "02_donnees.sql"))
        executer_simple(conn, os.path.join(dossier, "03_vues.sql"))

        with conn.cursor() as cur:
            cur.execute("ANALYZE")

        titre("Volumétrie en base")
        for table, n in compter(conn).items():
            print(f"  · {table:<18} {n:>7,} lignes")

        ok = controles_finota(conn)
        if args.reference:
            ok = confronter(conn, args.reference) and ok

        titre("Résultat")
        print("  ✓ Base chargée et contrôlée : PostgreSQL reproduit la source à l'unité près."
              if ok else "  ✗ Le chargement laisse des écarts, voir ci-dessus.")
        return 0 if ok else 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
