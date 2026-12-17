# Données — non versionnées

Les cinq CSV du hackathon (« STOCK-IA — 3 magasins ») sont **volontairement absents de ce
dépôt public** : le brief interdit de publier les données anonymisées du ministère.

Pour les obtenir, récupérez l'archive remise par l'organisation (section « Les données » du
brief) et déposez les cinq fichiers à la racine de ce dossier :

| Fichier | Contenu |
| --- | --- |
| `stocks_magasins.csv` | stock, réservé, seuil minimum, prix moyen, date d'extraction |
| `mouvements_stocks.csv` | entrées, sorties, transferts — base des prévisions |
| `referentiel_equivalences.csv` | pièces, fabricants, véhicules compatibles |
| `referentiel_magasins.csv` | délai et coût d'un transfert entre magasins |
| `catalogue_fournisseurs.csv` | prix HT, délai, quantité minimale, disponibilité |

Ces CSV servent à peupler la base PostgreSQL via le conteneur `init` (`docker compose run --rm init --reset`). Le backend ne les lit plus directement : il interroge la base (`DATABASE_URL` dans `backend/.env`).
