# Équipe 01 — Hackathon IA Code4Sud × Oreus

Projet de l'équipe 01, réalisé pendant le hackathon (L'Épopée, Marseille, 16-18 décembre 2026). Organisé par Code4Sud avec Oreus, HPE, AMD et iQANTO, avec le soutien de Bpifrance.

## Le projet

Stockop aide les responsables de magasins à rechercher une pièce dans leur stock, puis dans les autres magasins, avant de comparer les fournisseurs. L'interface (dossier `frontend/`) consomme l'API FastAPI (dossier `backend/`) : toutes les données affichées viennent de la base PostgreSQL (peuplée depuis les CSV du hackathon par le conteneur `init`) via le moteur de calcul, et chaque proposition est enregistrée puis validée par une personne.

## Lancer le projet

### Prérequis

- Docker et Docker Compose (méthode recommandée), ou Python 3.11 et PostgreSQL 16 ;
- les cinq CSV du hackathon dans `data/` (voir [data/README.md](data/README.md)) ;
- une clé `API_KEY` Oreus, seulement pour l'assistant IA : le reste de l'application fonctionne sans.

### Avec Docker Compose (recommandé)

```bash
cp -n backend/.env.example backend/.env   # puis renseignez API_KEY et OREUS_AGENT_ID
docker compose up --build
```

Une seule commande démarre toute la pile ([compose.yaml](compose.yaml)) :

| Service | Rôle | Adresse |
| --- | --- | --- |
| `postgres` | base PostgreSQL 16, seule source de données du backend | `localhost:5432` |
| `init` | audite les CSV, les importe, vérifie la base, puis s'arrête | — |
| `backend` | API FastAPI et agent IA | http://localhost:8000/docs |
| `frontend` | nginx : interface et relais de `/api/` vers le backend | http://localhost:8080 |
| `pgadmin` | console d'administration de la base | http://localhost:5050 |

Le conteneur `init` ne peuple la base qu'au premier lancement. Pour la reconstruire depuis les CSV :

```bash
docker compose run --rm init --reset
```

Variables utiles : `FRONTEND_PORT` (8080), `POSTGRES_PORT` (5432), `PGADMIN_PORT` (5050).

### Sans Docker

```bash
# 1. Une base PostgreSQL joignable sur localhost:5432 (stockia/stockia), par exemple :
docker compose up -d postgres
# 2. Peupler la base depuis les CSV
python3 scripts/python/initialiser_base.py data
# 3. L'API
cd backend
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp -n .env.example .env
.venv/bin/uvicorn app.main:app --reload --port 8000
# 4. L'interface, dans un autre terminal
cd frontend && python3 -m http.server 5173
```

Interface : http://localhost:5173 · API : http://localhost:8000/api/v1 · Documentation : http://localhost:8000/docs

### Comptes de démonstration

| Identifiant | Périmètre |
| --- | --- |
| `demo_mag01`, `demo_mag02`, `demo_mag03` | responsable d'un magasin (ne voit que le sien) |
| `demo_central` | vue consolidée des trois magasins |

Mot de passe : `motdepasse_demo` (modifiable dans `backend/.env`).

### Tests

```bash
cd backend && .venv/bin/python -m pytest tests -q
```

## Qualité des données

Les CSV ne sont jamais corrigés à la main. Chaque lancement de `init` les fait passer par une
chaîne de contrôle ([scripts/python/initialiser_base.py](scripts/python/initialiser_base.py)) :

1. **Audit** ([verifier_stocks.py](scripts/python/verifier_stocks.py)) : doublons, valeurs vides
   ou négatives, nombres et dates mal formés, codes hors liste. Une anomalie bloquante arrête
   l'initialisation avant d'écrire dans la base.
2. **Import** ([importer_csv.py](scripts/python/importer_csv.py)) dans une base de travail dotée de
   contraintes (`CHECK`, clés étrangères), harmonisation des libellés (voir plus bas), puis
   contrôles d'intégrité.
3. **Marquage** des mouvements par exercice ([traiter_mouvements_anciens.py](scripts/python/traiter_mouvements_anciens.py)).
4. **Chargement** dans PostgreSQL, puis comparaison avec les CSV (nombre de lignes, sommes des
   quantités, valeur du stock, dates extrêmes) : la base doit reproduire la source à l'unité près.

Pour relancer l'audit seul : `python3 scripts/python/verifier_stocks.py data`.

### Ce que l'audit valide

Sur les 23 853 lignes des cinq fichiers, l'audit ne trouve aucun doublon de clé, aucune valeur
vide, aucune valeur négative, aucune date mal formée et aucun code hors liste. La valeur du
stock (434 976,99 €) et les autres sommes de contrôle sont identiques dans les CSV et dans la base.

### Anomalies trouvées et traitement

| # | Anomalie | Ampleur | Traitement |
| --- | --- | --- | --- |
| 1 | **Les mouvements ne se réconcilient pas avec le stock.** Le solde cumulé des entrées et sorties vaut −27 227 unités, alors que le stock physique compte 5 589 unités. On compte 9,6 sorties pour une entrée (554 entrées, 5 323 sorties), et aucune entrée avant 2010. | Les 5 877 mouvements ; aucun couple (magasin, pièce) n'a un solde positif. | Le stock n'est jamais recalculé à partir des mouvements : `stocks_magasins.csv` fait foi pour les quantités. Les mouvements ne servent qu'à mesurer la consommation (sorties), pour les prévisions et les alertes. |
| 2 | **Historique très ancien.** Les mouvements vont du 13/07/2004 au 23/11/2026 ; 5 505 d'entre eux (94 %) précèdent 2026, alors que le stock est une photo du 09/12/2026. | 5 505 lignes | Aucune ligne supprimée ni modifiée. Une colonne `exercice` et des vues (exercice courant, historique, réconciliation) segmentent les données. Les calculs utilisent des fenêtres glissantes à partir de la date d'extraction : 180 jours pour la consommation moyenne, 12 mois pour le stock dormant, 24 mois pour les prévisions. |
| 3 | **Mouvements sans ligne de stock.** Des mouvements portent sur un couple (magasin, pièce) absent de `stocks_magasins.csv`. | 5 166 mouvements sur 5 877 | Conservés : ils comptent dans la consommation de la pièce, mais aucune quantité en stock n'est inventée pour eux. |
| 4 | **Stock majoritairement à zéro.** 9 590 lignes de stock sur 10 240 (94 %) ont un stock physique nul, donc sous leur seuil minimum. | 9 590 lignes | Gardées telles quelles. Une pièce ne déclenche une alerte de rupture que si elle a été consommée récemment (sorties sur 180 jours, ou activité sur 365 jours) : un stock nul sans demande ne produit pas d'alerte. |
| 5 | **Pièces sans fournisseur.** 9 370 pièces sur 11 293 n'ont ni offre fournisseur ni équivalence : le catalogue et le référentiel ne couvrent que 1 923 pièces. | 83 % des pièces | Le délai de réapprovisionnement est pris sur la pièce, sinon sur une pièce équivalente, sinon sur le délai le plus long du catalogue (hypothèse prudente). La source du délai (`catalog_part`, `catalog_equivalent`, `catalog_max_fallback`) est exposée par l'API. |
| 6 | **Équivalences incomplètes.** 1 443 groupes d'équivalence sur 1 682 ne contiennent qu'une seule pièce. 719 pièces du référentiel (dont 220 références suffixées `-EQ1`) n'existent dans aucun magasin. | 1 443 groupes, 719 pièces | Toutes les pièces du référentiel sont importées, même absentes des magasins, avec leurs offres fournisseurs. Un équivalent n'est proposé en transfert que s'il a une quantité transférable dans un autre magasin. |
| 7 | **Libellé de type différent.** Le CSV écrit `ENTREE` / `SORTIE` ; la base attend `Entrée` / `Sortie`. Aucun mouvement de type transfert, contrairement à ce qu'annonce la description du jeu de données. | Toutes les lignes | Normalisation à l'import, contrôlée par une contrainte `CHECK` ; zéro ligne rejetée. Les transferts proposés par l'application sont enregistrés à part, dans les propositions. |
| 8 | **Stock réservé quasi nul.** 43 unités réservées sur 5 589. Aucune ligne n'a plus de réservé que de physique. | 43 unités | Pris tel quel. Le disponible vaut physique moins réservé, et la quantité transférable est bornée à zéro. |

### Référentiel commun : harmonisation des libellés

Les trois magasins écrivent la même pièce de plusieurs façons : « PLAQUETTE FREIN AV »,
« PLAQUETTE DE FREIN ARRIERE », « JOINT SPY » ou « JOINT SPI », « NECES FIX ECHAP »… À l'import,
chaque désignation reçoit un **libellé harmonisé**, calculé par des règles fixes
([harmoniser_libelles.py](scripts/python/harmoniser_libelles.py)). Ce calcul n'utilise pas d'IA :
il est reproductible et vérifiable. La désignation d'origine n'est jamais modifiée : la table
`stock_mag` gagne deux colonnes, `designation_normalisee` et `nature_libelle`.

| Règle | Exemple |
| --- | --- |
| Nettoyage : majuscules, accents, retours à la ligne, séparateurs (`----`, `==>`), espaces, virgule décimale | « BÉQUILLE CAPOT » → « BEQUILLE CAPOT » ; « 1,6 HDI » → « 1.6 HDI » |
| Codes de rangement retirés | « FILTRE A HUILE YAMAHA - FILT » → « FILTRE A HUILE YAMAHA » |
| Abréviations développées (37 au total) | AV → AVANT, AR → ARRIERE, AVG → AVANT GAUCHE, ECHAP → ECHAPPEMENT, PPE → POMPE, BV → BOITE DE VITESSES… |
| Fautes de frappe corrigées (13 au total) | SPY → SPI, VILBREQUIN → VILEBREQUIN, REFRODISSEMENT → REFROIDISSEMENT, JOITN → JOINT… |
| Tournures harmonisées | « PLAQUETTE DE FREIN » → « PLAQUETTE FREIN » ; « JEU PLAQUETTES » → « PLAQUETTE » ; « POMPE EAU » → « POMPE A EAU » |

Avec ces règles, l'exemple du sujet donne bien un seul libellé : « Plaq. AV » et « Jeu
plaquettes frein avant » deviennent tous deux « PLAQUETTE FREIN AVANT ».

Les règles ambiguës sont volontairement écartées. « G » et « D » seuls ne sont pas développés,
car « D » peut aussi noter un diamètre (« VIS D 10X28 »). « ACCES » ne devient « ACCESSOIRE »
qu'après « COURROIE », pour ne pas changer « TRAPPE ACCÈS ».

**Résultat sur `stocks_magasins.csv` (10 240 lignes) :**

| Nature du libellé | Lignes | Traitement |
| --- | --- | --- |
| `GENERIQUE` : « Pièce Moteur - Réf. … », « Pièce Divers - Réf. … » | 9 397 (92 %) | Aucune information à harmoniser : la recherche passe par la référence de la pièce. |
| `REEL` : une vraie désignation | 833 | Harmonisée : 370 lignes changent de libellé, et le vocabulaire passe de 843 à 765 mots distincts. |
| `RENVOI` : « REMPLACE PAR 0110-00185 », « RPL PAR … » | 9 | Signalée : la ligne ne décrit pas la pièce mais renvoie à une autre référence. Sur les 8 références citées, 2 seulement existent en stock. |
| `EQUIVALENT` : « EQUIVALENT EQUIPEMENTIER — … » | 1 | Préfixe retiré : la pièce prend le libellé de la pièce d'origine. |

**Utilisation dans l'application :** la recherche compare aussi les libellés harmonisés. Taper
« plaquette frein avant » ou « plaq av » retrouve « PLAQUETTE FREIN AV JUMPER 31 MH ». Avant,
il fallait taper exactement l'abréviation du CSV.

Pour voir le rapport complet (règles appliquées, regroupements, renvois) :

```bash
python3 scripts/python/harmoniser_libelles.py data --csv libelles.csv
```

Les identifiants restent anonymisés (`MAG_xx`, `FOUR_xx`, `FAB_xx`, `ZONE_x`), comme le
jeu de données les fournit.

État actuel : contrat figé, socle transverse en place (`/stores`, `/meta/freshness`), cascade de
disponibilité niveaux 1 à 3, recherche et fiche pièce, équivalences, stocks par magasin, offres
fournisseurs et mouvements d'une pièce, tableau de bord, alertes de rupture, stock dormant,
prévisions, le cycle de vie des propositions (création depuis une trace, validation ou rejet
humain) et l'assistant IA (`/assistant/chat`, `/assistant/suggestions`), qui route chaque
question vers ces routes. Restent en stubs (501) : les routes de conversation avec historique.

## Frontend

HTML, CSS et JavaScript sans compilation, dans `frontend/` :

- `index.html` : shell de l'application et écran de connexion ;
- `js/api.js` : client de l'API (jeton Bearer en `sessionStorage`, erreurs, formatage) ;
- `js/app.js` : connexion, profil (`/me`), navigation ;
- `js/dashboard.js` (`/dashboard/summary`, `/alerts`), `js/search.js` (`/parts/search`, `/cascade`,
  `/proposals`), `js/stocks.js` (`/parts/search`, `/parts/{id}/stocks`, `/alerts`),
  `js/forecasts.js` (`/forecasts`), `js/dormants.js` (`/dormant-stock`),
  `js/assistant.js` (`/assistant/chat`, `/assistant/suggestions`) ;
- `css/` : thème olive et composants ; `Dockerfile` et `nginx.conf` pour le conteneur.

Connectez-vous avec un des comptes de démonstration ci-dessus. Le responsable de magasin ne voit
que son magasin (le backend l'impose, l'interface masque les filtres inutiles).

Sans Docker, avec le backend lancé sur le port 8000 :

```bash
cd frontend && python3 -m http.server 5173
```

Ouvrez http://localhost:5173 : sur ce port, l'interface appelle directement
`http://localhost:8000/api/v1` (origine autorisée par le CORS du backend). Pour une autre adresse,
définissez `window.STOCKOP_API_BASE` avant le chargement des scripts.

Les anciens tests `frontend/tests/*.cjs` portaient sur le jeu de données fictif, retiré : ils ne
s'appliquent plus.

## Publier sur le site du hackathon

1. Complétez `projet.json` (nom, pitch, description, écoles, technologies, liens).
2. Ajoutez vos captures dans `captures/` et listez-les dans `projet.json`.
3. Déposez votre vidéo de démo à la racine du dépôt, sous le nom `video.mp4`, et écrivez `"video": "video.mp4"` dans `projet.json` : elle se lit sur votre fiche. Un enregistrement d'écran de 1 à 3 minutes, en MP4 (H.264), 1080p, de moins de 50 Mo ; GitHub refuse un fichier de plus de 100 Mo.
4. Poussez sur `main` : votre fiche est mise à jour en une à deux minutes. Elle reste cachée au public jusqu'à la révélation des projets (vendredi 18 décembre à 11h30) ; d'ici là, vérifiez-la avec le lien d'aperçu épinglé dans le salon Discord de votre équipe.

Toute la doc : https://belugo.code4sud.fr/doc/

## Démo en ligne

Le dossier `frontend/` est publié sur GitHub Pages à chaque push sur `main` :
`https://code4sud.github.io/2026-12-equipe-01/`. Il a besoin d'un backend joignable : sans lui, seul
l'écran de connexion s'affiche (avec un message d'erreur réseau).

## Licence

MIT — voir `LICENSE`.

### Direction visuelle

La passe de finition utilise la méthode [unslop](https://github.com/heydamir/unslop), créée par Damir Sokolovsky (@heydamir), sous licence CC BY 4.0. L’audit se trouve dans `frontend/design/unslop-audit.md` ; le thème dans `frontend/css/`.
