# Équipe 01 — Hackathon IA Code4Sud × Oreus

Projet de l'équipe 01, réalisé pendant le hackathon (L'Épopée, Marseille, 16-18 décembre 2026). Organisé par Code4Sud avec Oreus, HPE, AMD et iQANTO, avec le soutien de Bpifrance.

## Le projet

_Deux ou trois phrases : le problème, la solution, pour qui._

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
Deux comptes de démonstration : `demo_manager` (MAG_01) et `demo_central` (vue consolidée),
mot de passe `motdepasse_demo` (surchargeable dans `.env`).

Tests du contrat : `cd backend && .venv/bin/python -m pytest tests -q`

## Lancer avec Docker

Déposez les cinq CSV dans `data/`, puis configurez Oreus dans `backend/.env` :

```bash
cp -n backend/.env.example backend/.env
# Ajoutez votre API_KEY Oreus dans backend/.env
docker compose up --build
```

Le backend et l'agent IA sont servis dans le même conteneur sur le port 8000 ; PostgreSQL est
lancé à côté pour le contrôle de santé. La persistance métier reste basée sur les CSV.
La documentation est disponible sur http://localhost:8000/docs. Si les CSV sont dans un autre
dossier, définissez `STOCK_IA_DATA_DIR` (par exemple `./STOCK-IA_Dataset_Hackathon_3_Magasins`)
avant `docker compose up`.

État actuel : contrat figé, socle transverse en place (`/stores`, `/meta/freshness`), cascade de
disponibilité niveaux 1 à 3, recherche et fiche pièce, équivalences, stocks par magasin, offres
fournisseurs et mouvements d'une pièce, tableau de bord, alertes de rupture, stock dormant,
prévisions, le cycle de vie des propositions (création depuis une trace, validation ou rejet
humain) et l'assistant IA (`/assistant/chat`, `/assistant/suggestions`), qui route chaque
question vers ces routes. Restent en stubs (501) : les routes de conversation avec historique.

## Publier sur le site du hackathon

1. Complétez `projet.json` (nom, pitch, description, écoles, technologies, liens).
2. Ajoutez vos captures dans `captures/` et listez-les dans `projet.json`.
3. Déposez votre vidéo de démo à la racine du dépôt, sous le nom `video.mp4`, et écrivez `"video": "video.mp4"` dans `projet.json` : elle se lit sur votre fiche. Un enregistrement d'écran de 1 à 3 minutes, en MP4 (H.264), 1080p, de moins de 50 Mo ; GitHub refuse un fichier de plus de 100 Mo.
4. Poussez sur `main` : votre fiche est mise à jour en une à deux minutes. Elle reste cachée au public jusqu'à la révélation des projets (vendredi 18 décembre à 11h30) ; d'ici là, vérifiez-la avec le lien d'aperçu épinglé dans le salon Discord de votre équipe.

Toute la doc : https://belugo.code4sud.fr/doc/

## Démo en ligne

Si votre projet est un site sans serveur, il est publié automatiquement sur GitHub Pages à chaque push :
`https://code4sud.github.io/2026-12-equipe-01/`. Reportez cette adresse dans le champ `demo` de `projet.json`.

## Licence

MIT — voir `LICENSE`.
