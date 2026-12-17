# Backend STOCK-IA (FastAPI)

## Règle de nommage

Le naming est **entièrement en anglais**, sur le fil comme dans le code ; le français ne
reste que dans la documentation (texte visible de l'API, pas les identifiants).

- **Anglais** : chemins d'URL (`/stores`, `/dormant-stock`, `/parts/{part_id}/forecast`), clés
  JSON, noms de schémas (`PartSummary`, `Alert`, `DormantItem`…), paramètres de requête et de
  chemin (`store_id`, `threshold_months`, `q`), `operationId`, tags, valeurs d'énumération
  (`"pending"`, `"transfer"`, `"CRITICAL"`) — donc tout `openapi.yaml` côté identifiants.
  Idem côté Python : modules, fonctions, variables, membres d'énumération, noms de tests.
- **Français** : la prose de la doc — `description` du contrat, `summary` et descriptions des
  routes, messages d'erreur renvoyés au client, description du schéma `Meta`.

Comme le fil est anglais, les champs Pydantic de `app/schemas/models.py` portent le même nom
que les clés du contrat : plus aucun alias FastAPI.

```python
# deps.py
StoreIdQuery = Annotated[str | None, Query(..., description="Filtre sur un magasin...")]
# dashboard.py
def list_alerts(user: CurrentUser, store_id: StoreIdQuery = None, ...) -> AlertList: ...
```

Seule exception, venue du terrain : **les noms des tables et colonnes sources restent en français**
(`stock_mag`, `pmp_euro`, `quantite_min_commande`). La couche persistance (`app/persistence/db_store.py`)
les mappe vers les champs anglais (`store_id`, `weighted_avg_cost_eur`, `min_order_quantity`) ;
le client ne voit jamais un nom de colonne. C'est là, et seulement là, qu'il faut lire le français.

**Commentaires et docstrings** : en anglais, comme le code.

## Vérifier

```bash
.venv/bin/python -m pytest tests -q
```

`tests/test_contract.py` échoue si un chemin, un paramètre ou un `operationId` diverge
de `openapi.yaml`.

## Assistant IA et Docker

L'agent Oreus est intégré à l'application backend. `POST /api/v1/assistant/chat` appelle les
handlers du backend avec l'utilisateur authentifié ; les opérations encore en `501` sont
signalées comme indisponibles, sans données simulées. Configurez `API_KEY` dans `.env`.

Depuis la racine du dépôt, lancez le service et son conteneur avec :

```bash
docker compose up --build
```

L'API et l'agent partagent le port `8000`. PostgreSQL est la seule source de données métier du
backend (`app/persistence/db_store.py`) : les CSV de `data/` ne servent qu'à peupler la base via
le conteneur `init` (`docker compose run --rm init --reset` pour recharger). Si la base est
injoignable, les routes répondent `503 database_unavailable` plutôt que de relire les CSV.
