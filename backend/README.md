# Connexion à l'agent Oreus

Backend FastAPI minimal : il transmet les conversations à l'agent Oreus avec la clé d'organisation stockée côté serveur dans `backend/.env`. Il n'héberge pas de frontend et ne charge pas les CSV du projet.

## Démarrer

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r ia/requirements.txt
cp .env.example .env
# Renseigner API_KEY dans .env
uvicorn ia.main:app --reload
```

La documentation interactive est disponible sur `http://localhost:8000/docs`; l'état du service est disponible sur `/health`. Dans Swagger, ouvre `POST /api/v1/assistant/chat`, clique sur **Try it out**, puis exécute l'exemple `{"question":"J'ai besoin de 4 pièces P000123 à MAG_01, lance la cascade.","history":[]}`.

## Configuration

- `API_KEY` : clé API Oreus de type agent.
- `OREUS_BASE_URL` : hôte Oreus, par défaut `https://app.oreus.ai`.
- `OREUS_AGENT_ID` : facultatif; sans valeur, le service choisit le premier agent accessible avec la clé.

## Routage simulé des questions

`POST /api/v1/assistant/chat` repère le sujet et simule l'appel au service correspondant du contrat :

- alerte ou rupture → `/alerts`
- pièce, référence ou compatibilité → `/parts/search`
- stock dormant → `/dormants`
- prévision → `/forecasts`
- besoin, commande, réapprovisionnement ou transfert → `/cascade`

Les données simulées servent à tester l'orchestration dans Swagger, sans lire les CSV. Elles sont explicitement signalées dans le contexte envoyé à Oreus et dans `meta.simulation`; elles ne représentent pas l'état réel du stock. Les en-têtes `X-Demo-Service-Route` et `X-Data-Mode` indiquent le service sélectionné et le mode de démonstration.

Corps de la requête (l'historique est facultatif) :

```json
{
  "question": "J'ai besoin de 4 pièces P000123 à MAG_01, lance la cascade.",
  "history": []
}
```

La réponse contient `reponse`, `meta`, `calculs`, `chiffres_verifies` et `liens`. Un jeton utilisateur facultatif peut être transmis avec `x-oreus-user-authorization` pour la facturation individuelle.

La clé Oreus authentifie le backend auprès d'Oreus; elle n'authentifie pas les visiteurs de ce service. Avant de l'exposer sur Internet, protégez l'endpoint par l'authentification de votre application.
