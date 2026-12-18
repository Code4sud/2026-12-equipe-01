#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
harmoniser_libelles.py — Harmonisation des désignations de pièces (référentiel commun).

Les trois magasins saisissent la même pièce de plusieurs façons :
« PLAQUETTE FREIN AV », « PLAQUETTE DE FREIN AVANT », « Plaq. AV »… Ce module
ramène chaque désignation à un LIBELLÉ HARMONISÉ, lisible, et à une CLÉ de
comparaison qui sert à regrouper les variantes et à la recherche.

Le libellé d'origine n'est jamais modifié : le libellé harmonisé est une
colonne de plus (`designation_normalisee`), calculée par des règles fixes,
sans IA, donc reproductible.

Règles, dans l'ordre :
  1. nettoyage      : majuscules, accents retirés, retours à la ligne, guillemets,
                      séparateurs parasites (« ---- », « ==> »), espaces multiples,
                      virgule décimale (« 1,6 » → « 1.6 ») ;
  2. codes famille  : suffixes de rangement retirés (« - FILT », « - PEFO »…) ;
  3. nature         : libellé générique (« Pièce Moteur - Réf. … »), renvoi vers
                      une autre référence (« REMPLACE PAR … », « RPL PAR … ») ou
                      équivalent (« EQUIVALENT EQUIPEMENTIER — … ») ;
  4. corrections    : fautes de frappe relevées dans les CSV (SPY → SPI…) ;
  5. abréviations   : AV → AVANT, AVG → AVANT GAUCHE, PPE → POMPE, ECHAP → ECHAPPEMENT… ;
  6. tournures      : « JEU (DE) » en tête retiré (le conditionnement ne change pas la
                      pièce), « DE » après le nom de la pièce retiré
                      (« PLAQUETTE DE FREIN » → « PLAQUETTE FREIN »).

La clé de comparaison retire en plus les mots vides (DE, A, ET…) et le pluriel.

Bibliothèque standard uniquement. Ce fichier est copié à l'identique dans
backend/app/services/libelles.py (un test vérifie que les deux copies sont égales).

Usage :
    python3 harmoniser_libelles.py [<dossier des CSV>] [--csv rapport.csv] [--max 15]
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

# --------------------------------------------------------------------------------------
# Dictionnaires : c'est ici qu'on enrichit l'harmonisation.
# --------------------------------------------------------------------------------------

# Fautes de frappe et variantes d'orthographe relevées dans stocks_magasins.csv.
CORRECTIONS: Dict[str, str] = {
    "SPY": "SPI",
    "VILBREQUIN": "VILEBREQUIN",
    "REFRODISSEMENT": "REFROIDISSEMENT",
    "ESSUI": "ESSUIE",
    "JOITN": "JOINT",
    "SILENBLOC": "SILENTBLOC",
    "CYCLINDRE": "CYLINDRE",
    "PARE-CYCLINDRE": "PARE-CYLINDRE",
    "ASSITANCE": "ASSISTANCE",
    "GAS-OIL": "GASOIL",
    "CAME": "CAMES",
    "ABSABS": "ABS",
    "CHOCS": "CHOC",
}

# Abréviations métier → forme développée. Seuls les jetons sans ambiguïté sont
# développés : « G » et « D » seuls restent tels quels (gauche/droit, mais aussi
# diamètre « D 45 MM » ou « D'EAU »).
ABREVIATIONS: Dict[str, str] = {
    "AV": "AVANT",
    "AR": "ARRIERE",
    "AVG": "AVANT GAUCHE",
    "AVD": "AVANT DROIT",
    "ARG": "ARRIERE GAUCHE",
    "ARD": "ARRIERE DROIT",
    "PLAQ": "PLAQUETTE FREIN",
    "PLAQS": "PLAQUETTE FREIN",
    "ECHAP": "ECHAPPEMENT",
    "PPE": "POMPE",
    "ALT": "ALTERNATEUR",
    "ACCESSOIRES": "ACCESSOIRE",
    "COL": "COLLIER",
    "FIX": "FIXATION",
    "NECES": "NECESSAIRE",
    "CULBU": "CULBUTEUR",
    "CUL": "CULASSE",
    "SUP": "SUPERIEUR",
    "INF": "INFERIEUR",
    "INT": "INTERIEUR",
    "EXT": "EXTERIEUR",
    "NIV": "NIVEAU",
    "EMB": "EMBRAYAGE",
    "EMBR": "EMBRAYAGE",
    "BV": "BOITE DE VITESSES",
    "EG": "ESSUIE GLACE",
    "DIAM": "DIAMETRE",
    "LAT": "LATERALE",
    "RADIA": "RADIATEUR",
    "CHAUF": "CHAUFFAGE",
    "BK": "BREAK",
    "STD": "STANDARD",
    "TRAF": "TRAFIC",
    "MEG": "MEGANE",
    "ELAS": "ELASTIQUE",
    "RPL": "REMPLACE",
}

# Abréviations qui ne valent qu'après un mot précis : « ACCES » est « accessoire »
# après COURROIE, mais « accès » dans « TRAPPE ACCÈS » (les accents sont déjà retirés).
ABREVIATIONS_EN_CONTEXTE: Dict[Tuple[str, str], str] = {
    ("COURROIE", "ACCES"): "ACCESSOIRE",
}

# Suffixes de rangement (famille interne) collés en fin de désignation.
CODES_FAMILLE = ("FILT", "PEFO", "BEGL", "COLL")

# Mots ignorés par la clé de comparaison (pas par le libellé harmonisé).
MOTS_VIDES = frozenset({"DE", "DU", "DES", "D", "A", "AU", "AUX", "LA", "LE", "LES",
                        "L", "ET", "POUR", "SUR", "AVEC", "EN"})

# Natures de libellé
REEL = "REEL"                  # une vraie désignation de pièce
GENERIQUE = "GENERIQUE"        # « Pièce Moteur - Réf. 0001-00002 » : aucune information
RENVOI = "RENVOI"              # « REMPLACE PAR 0110-00185 » : la ligne renvoie à une autre référence
EQUIVALENT = "EQUIVALENT"      # « EQUIVALENT EQUIPEMENTIER — … » : libellé de la pièce d'origine
NATURES = (REEL, GENERIQUE, RENVOI, EQUIVALENT)

_GENERIQUE = re.compile(r"^PIECE ([A-Z]+) - REF\.? ?[0-9A-Z-]+$")
_RENVOI = re.compile(r"\b(?:REMPLACE|REMPLACEE) PAR ([0-9]{4}-[0-9]{5}(?:-EQ[0-9]+)?)$")
_EQUIVALENT = re.compile(r"^EQUIVALENT (?:EQUIPEMENTIER|OEM)\s*[-—–:]+\s*")
_CODE_FAMILLE = re.compile(r"\s+-\s*(?:%s)$" % "|".join(CODES_FAMILLE))
_VIRGULE_DECIMALE = re.compile(r"(?<=\d),(?=\d)")
_SEPARATEURS = re.compile(r"-{2,}|={2,}>?|[\"\r\n\t]")
_PONCTUATION_BORD = "-/=>.,;:'"


@dataclass(frozen=True)
class Libelle:
    """Résultat de l'harmonisation d'une désignation."""

    origine: str
    normalise: str           # libellé harmonisé, lisible
    cle: str                 # clé de comparaison (regroupement, recherche)
    nature: str              # REEL, GENERIQUE, RENVOI ou EQUIVALENT
    renvoi: Optional[str]    # référence citée par un RENVOI


def _noter(trace: Optional[List[str]], regle: str) -> None:
    if trace is not None:
        trace.append(regle)


def sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


def nettoyer(texte: str) -> str:
    """Étape 1 : majuscules, accents, séparateurs, espaces, virgule décimale."""
    t = sans_accents(texte or "").upper()
    t = t.replace("°", " ")
    t = _SEPARATEURS.sub(" ", t)
    t = _VIRGULE_DECIMALE.sub(".", t)
    return " ".join(t.split())


def _jetons(texte: str, trace: Optional[List[str]] = None) -> List[str]:
    """Découpe en mots, corrige et développe chaque mot."""
    sortie: List[str] = []
    for brut in texte.split():
        mot = brut.strip(_PONCTUATION_BORD)
        if not mot:
            continue
        if mot in CORRECTIONS:
            _noter(trace, f"correction {mot} → {CORRECTIONS[mot]}")
            mot = CORRECTIONS[mot]
        precedent = sortie[-1] if sortie else ""
        if (precedent, mot) in ABREVIATIONS_EN_CONTEXTE:
            developpe = ABREVIATIONS_EN_CONTEXTE[(precedent, mot)]
            _noter(trace, f"abréviation {mot} → {developpe} (après {precedent})")
            mot = developpe
        elif mot in ABREVIATIONS:
            _noter(trace, f"abréviation {mot} → {ABREVIATIONS[mot]}")
            mot = ABREVIATIONS[mot]
        sortie.extend(mot.split())
    # « PLAQ FREIN » donnerait « PLAQUETTE FREIN FREIN »
    dedoublonne: List[str] = []
    for mot in sortie:
        if not (dedoublonne and dedoublonne[-1] == mot and not mot[0].isdigit()):
            dedoublonne.append(mot)
    return dedoublonne


def _tournures(mots: List[str], trace: Optional[List[str]] = None) -> List[str]:
    """Étape 6 : conditionnement « JEU (DE) » en tête, « DE » après le nom."""
    if len(mots) > 1 and mots[0].isdigit() and mots[1] == "JEU":
        mots = mots[1:]                                   # « 1 JEU AMORTISSEUR »
    if len(mots) > 2 and mots[0] == "JEU" and mots[1] == "DE":
        if not mots[2].isdigit():                         # « JEU DE 2 COURROIES » reste tel quel
            mots = mots[2:]                               # « JEU DE PLAQUETTES »
            _noter(trace, "conditionnement « JEU » retiré")
    elif len(mots) > 1 and mots[0] == "JEU" and not mots[1].isdigit():
        mots = mots[1:]                                   # « JEU PLAQUETTES »
        _noter(trace, "conditionnement « JEU » retiré")
    if (len(mots) > 2 and mots[1] in ("DE", "D") and mots[2].isalpha()
            and mots[2] not in ("LA", "LE", "LES", "L")):
        # « PLAQUETTE DE FREIN » → « PLAQUETTE FREIN » ; mais « VIS D 10X28 » (diamètre)
        # et « RAIL DE LA PORTE » restent intacts
        mots = [mots[0]] + mots[2:]
        _noter(trace, "« DE » après le nom retiré")
    if mots[:2] == ["POMPE", "EAU"]:
        mots = ["POMPE", "A"] + mots[1:]                  # « POMPE EAU » → « POMPE A EAU »
        _noter(trace, "POMPE EAU → POMPE A EAU")
    if mots and mots[0] in ("PLAQUETTES", "AMORTISSEURS", "COURROIES", "BALAIS"):
        mots = [mots[0][:-1]] + mots[1:]                  # nom de la pièce au singulier
        _noter(trace, "nom de la pièce au singulier")
    return mots


def cle(normalise: str) -> str:
    """Clé de comparaison : sans mots vides, au singulier."""
    mots = []
    for mot in normalise.split():
        if mot in MOTS_VIDES:
            continue
        if (len(mot) > 4 and mot.isalpha() and mot.endswith("S")
                and not mot.endswith(("SS", "US", "IS", "OS", "AS"))):
            mot = mot[:-1]                       # pluriel ; FOCUS, ABS, BALAIS restent intacts
        mots.append(mot)
    return " ".join(mots)


def harmoniser(designation: str, trace: Optional[List[str]] = None) -> Libelle:
    """Désignation brute → libellé harmonisé, clé, nature.

    `trace`, si fourni, reçoit le nom de chaque règle appliquée (pour le rapport).
    """
    origine = designation or ""
    t = nettoyer(origine)
    generique = _GENERIQUE.match(t)
    if generique:
        normalise = f"PIECE {generique.group(1)}"
        return Libelle(origine, normalise, cle(normalise), GENERIQUE, None)

    if t != " ".join(origine.split()):
        if t != " ".join(origine.upper().split()):
            _noter(trace, "nettoyage (accents, séparateurs, retours à la ligne, virgule décimale)")
        else:
            _noter(trace, "mise en majuscules")
    if _CODE_FAMILLE.search(t):
        _noter(trace, "code famille retiré (- FILT, - PEFO…)")
        t = _CODE_FAMILLE.sub("", t)

    nature = REEL
    if _EQUIVALENT.match(t):
        t = _EQUIVALENT.sub("", t)
        nature = EQUIVALENT
        _noter(trace, "préfixe « EQUIVALENT EQUIPEMENTIER » retiré")

    mots = _tournures(_jetons(t, trace), trace)
    normalise = " ".join(mots)

    renvoi = _RENVOI.search(normalise)
    if renvoi:
        return Libelle(origine, normalise, cle(normalise), RENVOI, renvoi.group(1))

    return Libelle(origine, normalise, cle(normalise), nature, None)


def correspond(recherche: str, designation_cle: str) -> bool:
    """Vrai si chaque mot de la recherche commence un mot de la désignation.

    « plaq av » → clé « PLAQUETTE FREIN AVANT » : retrouve
    « PLAQUETTE DE FREIN AVANT TRANSIT » comme « PLAQUETTE FREIN AV JUMPER ».
    """
    cherches = harmoniser(recherche).cle.split()
    if not cherches:
        return False
    mots = designation_cle.split()
    return all(any(m.startswith(c) for m in mots) for c in cherches)


# --------------------------------------------------------------------------------------
# Rapport (ligne de commande)
# --------------------------------------------------------------------------------------

def regrouper(designations: Iterable[str]) -> Dict[str, List[str]]:
    """Clé → désignations d'origine distinctes qui la partagent."""
    groupes: Dict[str, set] = {}
    for d in designations:
        lib = harmoniser(d)
        if lib.nature in (REEL, EQUIVALENT):
            groupes.setdefault(lib.cle, set()).add(d)
    return {k: sorted(v) for k, v in groupes.items()}


def statistiques(designations: List[str]) -> Tuple[Dict[str, int], int, int, int, int]:
    """(lignes par nature, libellés réels distincts avant, après, lignes modifiées)."""
    par_nature = {n: 0 for n in NATURES}
    avant, apres = set(), set()
    modifiees = 0
    for d in designations:
        lib = harmoniser(d)
        par_nature[lib.nature] += 1
        if lib.nature in (REEL, EQUIVALENT):
            avant.add(d)
            apres.add(lib.cle)
            if lib.normalise != d:
                modifiees += 1
    return par_nature, len(avant), len(apres), modifiees, len(designations)


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    import csv
    import os

    p = argparse.ArgumentParser(description="Rapport d'harmonisation des désignations.")
    p.add_argument("dossier", nargs="?", default=os.path.join(os.path.dirname(__file__), "..", "..", "data"))
    p.add_argument("--csv", help="export : une ligne par désignation distincte")
    p.add_argument("--max", type=int, default=15, help="regroupements affichés (défaut 15)")
    args = p.parse_args(argv)

    chemin = os.path.join(args.dossier, "stocks_magasins.csv")
    if not os.path.isfile(chemin):
        print(f"✗ fichier introuvable : {chemin}")
        return 1
    with open(chemin, encoding="utf-8-sig", newline="") as fh:
        designations = [r["designation"] for r in csv.DictReader(fh, delimiter=";")]

    par_nature, avant, apres, modifiees, total = statistiques(designations)
    print(f"\nHarmonisation des désignations — {chemin}")
    print(f"  {total:,} lignes de stock")
    for n in NATURES:
        print(f"    {n:<11} {par_nature[n]:>7,} lignes")
    print(f"  libellés réels distincts : {avant} avant → {apres} après harmonisation")
    print(f"  lignes dont le libellé change : {modifiees:,}")
    reels = [d for d in designations if harmoniser(d).nature != GENERIQUE]
    mots_avant = {m for d in reels for m in d.split()}
    mots_apres = {m for d in reels for m in harmoniser(d).normalise.split()}
    print(f"  vocabulaire (mots distincts) : {len(mots_avant):,} avant → {len(mots_apres):,} après")

    regles: Dict[str, int] = {}
    for d in designations:
        trace: List[str] = []
        harmoniser(d, trace)
        for r in set(trace):
            regles[r] = regles.get(r, 0) + 1
    print("\n  Règles appliquées (lignes concernées)")
    for r, n in sorted(regles.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"    {n:>6,}  {r}")

    groupes = {k: v for k, v in regrouper(designations).items() if len(v) > 1}
    print(f"\n  {len(groupes)} libellé(s) harmonisé(s) qui réunissent plusieurs écritures :")
    for k, v in sorted(groupes.items(), key=lambda kv: (-len(kv[1]), kv[0]))[: args.max]:
        print(f"    → {harmoniser(v[0]).normalise}")
        for d in v:
            print(f"        « {' '.join(d.split())} »")

    renvois = sorted({harmoniser(d).renvoi for d in designations if harmoniser(d).nature == RENVOI})
    if renvois:
        print(f"\n  {len(renvois)} désignation(s) qui renvoient à une autre référence : {', '.join(renvois)}")

    if args.csv:
        with open(args.csv, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["designation", "designation_normalisee", "cle", "nature", "renvoi"])
            for d in sorted(set(designations)):
                lib = harmoniser(d)
                w.writerow([d, lib.normalise, lib.cle, lib.nature, lib.renvoi or ""])
        print(f"\n  export : {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
