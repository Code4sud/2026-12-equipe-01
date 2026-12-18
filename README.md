# Équipe 01 — Hackathon IA Code4Sud × Oreus

Projet de l'équipe 01, réalisé pendant le hackathon (L'Épopée, Marseille, 16-18 décembre 2026). Organisé par Code4Sud avec Oreus, HPE, AMD et iQANTO, avec le soutien de Bpifrance.

## Le projet

Stockop aide les responsables de magasins à rechercher une pièce dans leur stock, puis dans les autres magasins, avant de comparer les fournisseurs. L'interface (dossier `frontend/`) consomme l'API FastAPI (dossier `backend/`) : toutes les données affichées viennent de la base PostgreSQL (peuplée depuis les CSV du hackathon par le conteneur `init`) via le moteur de calcul, et chaque proposition est enregistrée puis validée par une personne.

## Lancer le projet

```bash
# 1. Les données (non versionnées) : déposer les 5 CSV dans data/ — voir data/README.md
cd backend
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp -n .env.example .env
.venv/bin/uvicorn app.main:app --reload --port 8000
```

API : http://localhost:8000/api/v1 · Documentation interactive : http://localhost:8000/docs
Assistant IA : `POST /api/v1/assistant/chat` avec le même jeton Bearer que les autres routes.
Quatre comptes de démonstration : `demo_mag01`, `demo_mag02`, `demo_mag03` (un responsable par magasin) et `demo_central` (vue consolidée),
mot de passe `motdepasse_demo` (surchargeable dans `.env`).

Tests du contrat : `cd backend && .venv/bin/python -m pytest tests -q`

## Lancer avec Docker

Déposez les cinq CSV dans `data/`, puis configurez Oreus dans `backend/.env` :

```bash
cp -n backend/.env.example backend/.env
# Ajoutez votre API_KEY Oreus dans backend/.env
docker compose up --build
```

L'application est servie sur http://localhost:8080 (port modifiable avec `FRONTEND_PORT`). Le
conteneur `frontend` (nginx) sert les fichiers statiques et relaie `/api/` vers le conteneur
`backend` : le navigateur reste sur une seule origine. Le backend et l'agent IA sont servis dans
le même conteneur sur le port 8000 ; PostgreSQL est lancé à côté pour le contrôle de santé. La persistance métier reste basée sur les CSV.
La documentation est disponible sur http://localhost:8000/docs. Si les CSV sont dans un autre
dossier, définissez `STOCK_IA_DATA_DIR` (par exemple `./STOCK-IA_Dataset_Hackathon_3_Magasins`)
avant `docker compose up`.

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
