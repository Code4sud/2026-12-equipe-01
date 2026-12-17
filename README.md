# Équipe 01 — Hackathon IA Code4Sud × Oreus

Projet de l'équipe 01, réalisé pendant le hackathon (L'Épopée, Marseille, 16-18 décembre 2026). Organisé par Code4Sud avec Oreus, HPE, AMD et iQANTO, avec le soutien de Bpifrance.

## Le projet

_Deux ou trois phrases : le problème, la solution, pour qui._

## Lancer le projet

```bash
# 1. Les données (non versionnées) : déposer les 5 CSV dans data/ — voir data/README.md
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/uvicorn app.main:app --reload --port 8000
```

API : http://localhost:8000/api/v1 · Documentation interactive : http://localhost:8000/docs
Deux comptes de démonstration : `demo_manager` (MAG_01) et `demo_central` (vue consolidée),
mot de passe `motdepasse_demo` (surchargeable dans `.env`).

Tests du contrat : `cd backend && .venv/bin/python -m pytest tests -q`

État actuel : contrat figé, socle transverse en place (`/stores`, `/meta/freshness`), cascade de
disponibilité niveaux 1 à 3, recherche et fiche pièce, équivalences, et le cycle de vie des
propositions (création depuis une trace, validation ou rejet humain). Restent en stubs (501) :
alertes, stock dormant, prévisions et l'agent Oreus.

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
