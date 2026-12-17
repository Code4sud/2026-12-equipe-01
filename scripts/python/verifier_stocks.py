#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verifier_stocks.py — Contrôle qualité des CSV du projet STOCK-IA.

Lit les fichiers CSV d'un dossier et vérifie, pour chacun :
  1. les DOUBLONS      : lignes dupliquées à l'identique + clés primaires en double
  2. les VALEURS VIDES : champs obligatoires absents, vides ou réduits à des espaces
  3. les VALEURS NÉGATIVES : colonnes numériques qui ne doivent pas passer sous zéro

Contrôles complémentaires (avertissements) :
  - un champ censé être numérique qui ne se parse pas
  - une valeur hors de la liste des codes attendus (enum)
  - une date au format autre que AAAA-MM-JJ
  - une ligne entièrement vide, une colonne manquante ou inattendue

Trois niveaux de gravité :
  ✗ bloquant     : le fichier n'est pas exploitable en l'état, fait échouer le code de retour
  ! avertissement: suspect, à regarder sans bloquer
  · indicatif    : simple note structurelle sur une clé non unique (comportement attendu)

Usage :
    python3 verifier_stocks.py [<dossier_des_csv>] [options]

    --seul nom.csv          ne vérifier qu'un seul fichier
    --max 8                 exemples détaillés affichés par règle (défaut 8, 0 = aucun)
    --tout                  afficher toutes les anomalies (ignore --max)
    --json rapport.json     export machine du rapport complet
    --csv anomalies.csv     export table des anomalies (une ligne par anomalie)

Code de retour : 0 si aucune anomalie bloquante, 1 sinon (pratique en CI ou en script).
Aucune dépendance externe : bibliothèque standard uniquement, Python 3.7+.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------------------
# 1. CONFIGURATION : ce qui est attendu dans chaque fichier
#    -> c'est ici qu'on adapte le script si le jeu de données évolue.
# --------------------------------------------------------------------------------------

SEPARATEUR = ";"          # les CSV du projet sont pointés-virgule (export FR)
ENCODAGE = "utf-8-sig"    # tolère le BOM éventuel d'un export Excel
ENCODAGE_FALLBACK = "latin-1"
FORMAT_DATE = "%Y-%m-%d"

BLOQUANT = "bloquant"
AVERTISSEMENT = "avertissement"
INFO = "indicatif"

LIBELLE_REGLES = {
    "doublon_ligne": "lignes dupliquées à l'identique",
    "doublon_cle_primaire": "clés primaires en double",
    "vide": "valeurs vides (champ obligatoire)",
    "negatif": "valeurs négatives",
    "nombre": "nombres invalides",
    "enum": "valeurs hors liste attendue",
    "date": "dates hors format",
    "ligne_vide": "lignes entièrement vides",
    "colonne_manquante": "colonnes manquantes",
    "colonne_inattendue": "colonnes inattendues",
}


@dataclass
class Fichier:
    """Contrat de qualité d'un CSV."""
    cle: Tuple[str, ...]                                  # identifie une ligne de façon unique
    obligatoires: Tuple[str, ...]                         # colonnes jamais vides
    numeriques: Dict[str, float] = field(default_factory=dict)   # colonne -> borne basse autorisée
    enumerations: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    dates: Tuple[str, ...] = ()                           # colonnes en AAAA-MM-JJ
    cles_etendues: Dict[str, Tuple[str, ...]] = field(default_factory=dict)  # contrôles indicatifs


SCHEMA: Dict[str, Fichier] = {

    # Stock par magasin et par pièce : la clé est bien le couple (magasin, pièce).
    "stocks_magasins.csv": Fichier(
        cle=("id_magasin", "id_piece"),
        obligatoires=("id_magasin", "id_piece", "designation", "categorie",
                      "stock_physique", "stock_reserve", "seuil_min", "pmp_euro", "date_extraction"),
        numeriques={"stock_physique": 0, "stock_reserve": 0, "seuil_min": 0, "pmp_euro": 0},
        enumerations={"categorie": ("AUTO", "MOTO")},
        dates=("date_extraction",),
        cles_etendues={"id_piece seul n'est pas unique (une pièce est en stock "
                       "dans plusieurs magasins), ce n'est pas une erreur": ("id_piece",)},
    ),

    # Mouvements de stock : chaque mouvement a son identifiant propre.
    "mouvements_stocks.csv": Fichier(
        cle=("id_mouvement",),
        obligatoires=("id_mouvement", "id_magasin", "id_piece", "type_mvt", "quantite", "date_mvt"),
        numeriques={"quantite": 0},
        enumerations={"type_mvt": ("ENTREE", "SORTIE")},
        dates=("date_mvt",),
    ),

    # Catalogue fournisseurs : une offre = un fournisseur + une pièce.
    "catalogue_fournisseurs.csv": Fichier(
        cle=("id_fournisseur", "id_piece"),
        obligatoires=("id_fournisseur", "id_piece", "prix_unitaire_ht",
                      "delai_livraison_jours", "quantite_min_commande", "disponibilite"),
        numeriques={"prix_unitaire_ht": 0, "delai_livraison_jours": 0, "quantite_min_commande": 1},
        enumerations={"disponibilite": ("EN_STOCK", "STOCK_FAIBLE", "SUR_COMMANDE")},
        cles_etendues={"id_piece seul n'est pas unique (plusieurs fournisseurs "
                       "pour une même pièce), ce n'est pas une erreur": ("id_piece",)},
    ),

    # Référentiel des magasins : 3 lignes, id_magasin unique.
    "referentiel_magasins.csv": Fichier(
        cle=("id_magasin",),
        obligatoires=("id_magasin", "zone_anon", "delai_transfert_interne_jours", "cout_expedition_estime"),
        numeriques={"delai_transfert_interne_jours": 0, "cout_expedition_estime": 0},
    ),

    # Référentiel des équivalences : une ligne = un couple (pièce, équivalence).
    "referentiel_equivalences.csv": Fichier(
        cle=("id_piece", "id_equivalence"),
        obligatoires=("id_piece", "id_equivalence", "fabricant_anon", "type_fabricant",
                      "ids_vehicules_compatibles"),
        numeriques={},
        enumerations={"type_fabricant": ("OEM", "EQUIPEMENTIER")},
        cles_etendues={"id_equivalence seule n'est pas unique (une équivalence est "
                       "partagée entre plusieurs pièces), ce n'est pas une erreur": ("id_equivalence",)},
    ),
}


# --------------------------------------------------------------------------------------
# 2. MÉCANIQUE DU CONTRÔLE
# --------------------------------------------------------------------------------------

@dataclass
class Anomalie:
    fichier: str
    ligne: int                 # n° de ligne dans le fichier (1 = en-tête)
    colonne: str
    regle: str                 # "doublon_cle_primaire", "vide", "negatif", "nombre", "enum", "date", ...
    severite: str
    valeur: str
    detail: str


@dataclass
class Rapport:
    fichier: str
    chemin: str
    lignes: int = 0
    en_tetes: Tuple[str, ...] = ()
    anomalies: List[Anomalie] = field(default_factory=list)
    erreurs_lecture: List[str] = field(default_factory=list)

    def _de_severite(self, severite: str) -> List[Anomalie]:
        return [a for a in self.anomalies if a.severite == severite]

    @property
    def bloquantes(self) -> List[Anomalie]:
        return self._de_severite(BLOQUANT)

    @property
    def avertissements(self) -> List[Anomalie]:
        return self._de_severite(AVERTISSEMENT)

    @property
    def indicatifs(self) -> List[Anomalie]:
        return self._de_severite(INFO)

    @property
    def a_signaler(self) -> List[Anomalie]:
        """Ce qui mérite action : hors simples notes structurelles."""
        return [a for a in self.anomalies if a.severite != INFO]

    def par_regle(self, anomalies: Optional[List[Anomalie]] = None) -> "Counter[str]":
        return Counter(a.regle for a in (self.anomalies if anomalies is None else anomalies))

    def par_colonne(self, regle: str) -> "Counter[str]":
        return Counter(a.colonne for a in self.anomalies if a.regle == regle)


def lire_lignes(chemin: str) -> Tuple[List[dict], Tuple[str, ...], str, List[str]]:
    """Retourne (lignes, en-têtes, encodage utilisé, erreurs de lecture)."""
    for enc in (ENCODAGE, ENCODAGE_FALLBACK):
        try:
            with open(chemin, newline="", encoding=enc) as fh:
                reader = csv.DictReader(fh, delimiter=SEPARATEUR)
                en_tetes = tuple(reader.fieldnames or ())
                lignes = list(reader)
            return lignes, en_tetes, enc, []
        except UnicodeDecodeError:
            continue
        except csv.Error as exc:
            return [], (), enc, [f"lecture impossible ({enc}) : {exc}"]
    return [], (), ENCODAGE, ["lecture impossible : encodage non reconnu"]


def est_vide(valeur: Optional[str]) -> bool:
    return valeur is None or valeur.strip() == ""


def vers_flottant(valeur: str) -> Optional[float]:
    """Convertit '98.47' ou '98,47' en float. None si ce n'est pas un nombre."""
    propre = valeur.strip().replace("\u00a0", "").replace(" ", "")
    if propre.count(",") == 1 and "." not in propre:
        propre = propre.replace(",", ".")
    try:
        return float(propre)
    except ValueError:
        return None


def valider(nom: str, chemin: str, contrat: Fichier) -> Rapport:
    """Applique toutes les règles du contrat à un CSV."""
    rap = Rapport(fichier=nom, chemin=chemin)
    lignes, en_tetes, _enc, erreurs = lire_lignes(chemin)
    rap.en_tetes = en_tetes
    rap.erreurs_lecture = erreurs
    rap.lignes = len(lignes)

    def ajouter(ligne: int, colonne: str, regle: str, severite: str, valeur: str, detail: str) -> None:
        rap.anomalies.append(Anomalie(nom, ligne, colonne, regle, severite, valeur, detail))

    if erreurs:
        return rap

    # --- structure : colonnes manquantes / inattendues -------------------------------
    attendues = set(contrat.obligatoires) | set(contrat.numeriques) | set(contrat.enumerations) | set(contrat.dates)
    recues = set(en_tetes)
    for manquante in sorted(attendues - recues):
        ajouter(1, manquante, "colonne_manquante", BLOQUANT, "",
                "colonne attendue par le contrat, absente du fichier")
    for surprise in sorted(recues - attendues):
        ajouter(1, surprise, "colonne_inattendue", AVERTISSEMENT, "",
                "colonne présente dans le fichier, absente du contrat")

    # --- lignes entièrement vides ----------------------------------------------------
    for i, r in enumerate(lignes, start=2):
        if all(est_vide(v) for v in r.values()):
            ajouter(i, "(ligne)", "ligne_vide", BLOQUANT, "", "ligne entièrement vide")

    # --- 1. doublons -----------------------------------------------------------------
    # 1a. lignes dupliquées à l'identique, toutes colonnes confondues
    empreintes: Dict[Tuple, List[int]] = defaultdict(list)
    for i, r in enumerate(lignes, start=2):
        cle_ligne = tuple((k, (r.get(k) or "").strip()) for k in sorted(r))
        empreintes[cle_ligne].append(i)
    for numeros in empreintes.values():
        if len(numeros) > 1:
            for i in numeros:
                ajouter(i, "(ligne)", "doublon_ligne", BLOQUANT, "",
                        f"ligne identique à {len(numeros)} reprises : "
                        f"lignes {', '.join(map(str, numeros[:12]))}{'…' if len(numeros) > 12 else ''}")

    # 1b. clés en double : la clé primaire est bloquante, les autres sont de simples notes
    for libelle, colonnes in list(contrat.cles_etendues.items()) + [("cle_primaire", contrat.cle)]:
        primaire = libelle == "cle_primaire"
        vu: Dict[Tuple, List[int]] = defaultdict(list)
        for i, r in enumerate(lignes, start=2):
            cle = tuple((r.get(c) or "").strip() for c in colonnes)
            if all(v == "" for v in cle):
                continue          # une clé vide relève du contrôle « vide », pas de celui-ci
            vu[cle].append(i)
        groupes = {cle: n for cle, n in vu.items() if len(n) > 1}
        if not groupes:
            continue
        if primaire:
            # une anomalie par ligne concernée : c'est la ligne qu'on va corriger
            for cle, numeros in groupes.items():
                for i in numeros:
                    ajouter(i, "+".join(colonnes), "doublon_cle_primaire", BLOQUANT, " | ".join(cle),
                            f"clé non unique ({len(numeros)} fois, "
                            f"lignes {', '.join(map(str, numeros[:12]))}{'…' if len(numeros) > 12 else ''})")
        else:
            # clé indicative : UNE seule note résumée, pour ne pas noyer le rapport
            cle_exemple, numeros_exemple = next(iter(groupes.items()))
            total_lignes = sum(len(n) for n in groupes.values())
            ajouter(numeros_exemple[0], "+".join(colonnes), f"doublon_{libelle}", INFO,
                    " | ".join(cle_exemple),
                    f"{len(groupes)} valeur(s) partagée(s) par {total_lignes} lignes "
                    f"(ex. « {' | '.join(cle_exemple)} » x{len(numeros_exemple)}). {libelle}.")

    # --- 2. valeurs vides ------------------------------------------------------------
    for colonne in contrat.obligatoires:
        if colonne not in en_tetes:
            continue          # déjà signalé en « colonne_manquante »
        for i, r in enumerate(lignes, start=2):
            if est_vide(r.get(colonne)):
                ajouter(i, colonne, "vide", BLOQUANT, (r.get(colonne) or ""),
                        "valeur obligatoire manquante")

    # --- 3. numériques : parse + négatifs --------------------------------------------
    for colonne, borne in contrat.numeriques.items():
        if colonne not in en_tetes:
            continue
        for i, r in enumerate(lignes, start=2):
            brut = r.get(colonne)
            if est_vide(brut):
                continue      # traité par le contrôle « vide » si la colonne est obligatoire
            nombre = vers_flottant(brut)
            if nombre is None:
                ajouter(i, colonne, "nombre", BLOQUANT, brut,
                        "valeur non numérique alors qu'un nombre est attendu")
            elif nombre < borne:
                ajouter(i, colonne, "negatif", BLOQUANT, brut,
                        f"valeur < {borne:g}, la borne basse autorisée est {borne:g}")

    # --- 4. énumérations -------------------------------------------------------------
    for colonne, autorisees in contrat.enumerations.items():
        if colonne not in en_tetes:
            continue
        for i, r in enumerate(lignes, start=2):
            valeur = (r.get(colonne) or "").strip()
            if valeur and valeur not in autorisees:
                ajouter(i, colonne, "enum", AVERTISSEMENT, valeur,
                        f"valeur hors liste attendue ({', '.join(autorisees)})")

    # --- 5. dates --------------------------------------------------------------------
    for colonne in contrat.dates:
        if colonne not in en_tetes:
            continue
        for i, r in enumerate(lignes, start=2):
            valeur = (r.get(colonne) or "").strip()
            if not valeur:
                continue
            try:
                dt.datetime.strptime(valeur, FORMAT_DATE)
            except ValueError:
                ajouter(i, colonne, "date", AVERTISSEMENT, valeur, "date hors format AAAA-MM-JJ")

    return rap


# --------------------------------------------------------------------------------------
# 3. RENDU
# --------------------------------------------------------------------------------------

ICONE = {BLOQUANT: "✗", AVERTISSEMENT: "!", INFO: "·"}
LARGEUR = 92


def afficher(rap: Rapport, max_exemples: int, contrat: Fichier) -> None:
    print(f"\n{'═' * LARGEUR}")
    print(f"  {rap.fichier}   —   {rap.lignes} lignes")
    print(f"  colonnes : {' ; '.join(rap.en_tetes)}")
    print(f"  clé unique attendue : {' + '.join(contrat.cle)}")
    print(f"{'═' * LARGEUR}")

    if rap.erreurs_lecture:
        for e in rap.erreurs_lecture:
            print(f"  {ICONE[BLOQUANT]} {e}")
        return

    signalees = rap.a_signaler
    if not signalees:
        print("  ✓ aucune anomalie : pas de doublon, pas de valeur vide, pas de valeur négative")
    else:
        severite_de = {a.regle: a.severite for a in signalees}
        print("\n  Récapitulatif")
        print("  " + "─" * 66)
        for regle, total in sorted(rap.par_regle(signalees).items(), key=lambda kv: -kv[1]):
            sev = severite_de.get(regle, AVERTISSEMENT)
            print(f"  {ICONE[sev]} {LIBELLE_REGLES.get(regle, regle):<44} {total:>5}")
        print("  " + "─" * 66)
        print(f"    bloquantes : {len(rap.bloquantes)}   |   avertissements : {len(rap.avertissements)}")

        for regle in ("doublon_cle_primaire", "doublon_ligne", "vide", "negatif", "nombre", "enum", "date"):
            par_col = rap.par_colonne(regle)
            if not par_col:
                continue
            print(f"\n  Détail « {LIBELLE_REGLES.get(regle, regle)} »")
            for colonne, total in par_col.most_common():
                print(f"    • {colonne:<32} {total:>5} occurrence(s)")
            if max_exemples:
                for a in [x for x in rap.anomalies if x.regle == regle][:max_exemples]:
                    print(f"        ligne {a.ligne:<6} {a.colonne:<26} valeur={a.valeur!r:<16} {a.detail}")

    if rap.indicatifs:
        print("\n  Notes structurelles (aucune correction attendue)")
        for a in rap.indicatifs:
            print(f"  {ICONE[INFO]} {a.colonne} : {a.detail}")


def exporter_json(rapports: List[Rapport], chemin: str) -> None:
    data = {
        "genere_le": dt.datetime.now().isoformat(timespec="seconds"),
        "fichiers": [
            {
                "fichier": r.fichier,
                "chemin": r.chemin,
                "lignes": r.lignes,
                "en_tetes": list(r.en_tetes),
                "erreurs_lecture": r.erreurs_lecture,
                "bloquantes": len(r.bloquantes),
                "avertissements": len(r.avertissements),
                "par_regle": dict(r.par_regle(r.a_signaler)),
                "anomalies": [
                    {"ligne": a.ligne, "colonne": a.colonne, "regle": a.regle,
                     "severite": a.severite, "valeur": a.valeur, "message": a.detail}
                    for a in r.anomalies
                ],
            }
            for r in rapports
        ],
    }
    with open(chemin, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def exporter_csv(rapports: List[Rapport], chemin: str) -> None:
    with open(chemin, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh, delimiter=SEPARATEUR)
        writer.writerow(["fichier", "ligne", "colonne", "regle", "severite", "valeur", "message"])
        for r in rapports:
            for a in r.anomalies:
                writer.writerow([a.fichier, a.ligne, a.colonne, a.regle, a.severite, a.valeur, a.detail])


# --------------------------------------------------------------------------------------
# 4. MAIN
# --------------------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Contrôle qualité des CSV STOCK-IA : doublons, valeurs vides, valeurs négatives.")
    parser.add_argument("dossier", nargs="?", default=".",
                        help="dossier contenant les CSV (défaut : dossier courant)")
    parser.add_argument("--seul", help="ne vérifier qu'un seul fichier (nom du CSV)")
    parser.add_argument("--max", type=int, default=8, dest="max_exemples",
                        help="exemples détaillés par règle (défaut 8)")
    parser.add_argument("--tout", action="store_true", help="afficher toutes les anomalies")
    parser.add_argument("--json", dest="json_sortie", metavar="FICHIER", help="export JSON du rapport")
    parser.add_argument("--csv", dest="csv_sortie", metavar="FICHIER", help="export CSV des anomalies")
    args = parser.parse_args(argv)

    dossier = os.path.abspath(os.path.expanduser(args.dossier))
    if not os.path.isdir(dossier):
        print(f"✗ dossier introuvable : {dossier}", file=sys.stderr)
        return 2

    noms = [args.seul] if args.seul else sorted(n for n in os.listdir(dossier)
                                                if n.lower().endswith(".csv"))
    if not noms:
        print(f"✗ aucun CSV trouvé dans {dossier}", file=sys.stderr)
        return 2

    print(f"\nContrôle qualité des CSV — dossier : {dossier}")
    print(f"{len(noms)} fichier(s) à vérifier.")

    rapports: List[Rapport] = []
    max_exemples = sys.maxsize if args.tout else max(0, args.max_exemples)

    for nom in noms:
        chemin = os.path.join(dossier, nom)
        contrat = SCHEMA.get(nom)
        if contrat is None:
            print(f"\n{'─' * LARGEUR}\n  {nom} : aucun contrat dans SCHEMA, fichier ignoré "
                  f"(ajoute-le pour le contrôler)\n{'─' * LARGEUR}")
            continue
        rap = valider(nom, chemin, contrat)
        rapports.append(rap)
        afficher(rap, max_exemples, contrat)

    bloquantes = sum(len(r.bloquantes) for r in rapports)
    avertis = sum(len(r.avertissements) for r in rapports)
    notes = sum(len(r.indicatifs) for r in rapports)

    print(f"\n{'═' * LARGEUR}")
    print("  SYNTHÈSE")
    print(f"{'═' * LARGEUR}")
    print(f"  {'fichier':<32} {'lignes':>8} {'bloquants':>10} {'avertis.':>10} {'notes':>7}")
    print("  " + "─" * 72)
    for r in rapports:
        print(f"  {r.fichier:<32} {r.lignes:>8} {len(r.bloquantes):>10} "
              f"{len(r.avertissements):>10} {len(r.indicatifs):>7}")
    print("  " + "─" * 72)
    print(f"  {'TOTAL':<32} {sum(r.lignes for r in rapports):>8} {bloquantes:>10} "
          f"{avertis:>10} {notes:>7}")

    if bloquantes == 0 and avertis == 0:
        print("\n  ✓ Aucun doublon de clé, aucune valeur vide, aucune valeur négative.")
    elif bloquantes == 0:
        print(f"\n  ! Aucun doublon, aucune valeur vide, aucune valeur négative. "
              f"{avertis} suspect(s) à regarder ci-dessus.")
    else:
        print(f"\n  ✗ {bloquantes} anomalie(s) bloquante(s) à corriger.")

    if args.json_sortie:
        exporter_json(rapports, args.json_sortie)
        print(f"  rapport JSON  → {args.json_sortie}")
    if args.csv_sortie:
        exporter_csv(rapports, args.csv_sortie)
        print(f"  anomalies CSV → {args.csv_sortie}")

    return 1 if bloquantes else 0


if __name__ == "__main__":
    sys.exit(main())
