# Backend STOCK-IA (FastAPI)

## Règle de nommage

Deux couches, deux langues, et la frontière est le fil HTTP :

- **Anglais** : tout ce qui est identifiant Python — noms de modules, fonctions, variables,
  classes utilitaires, membres d'énumération, noms de tests, constantes d'exploitation.
- **Français** : tout ce qui est exposé au client et figé par `openapi.yaml` — chemins d'URL,
  clés JSON, noms de schémas (`Pieces`, `Alerte`, `Dormant`…), paramètres de requête et de
  chemin (`id_magasin`, `seuil_mois`, `q`), `operationId`, tags.

Les champs des modèles Pydantic de `app/schemas/models.py` sont français parce qu'ils *sont*
les clés du contrat. Les paramètres de routeur sont anglais et portent un alias FastAPI
(`store_id: StoreIdQuery` avec `Query(alias="id_magasin")`) : le contrat ne voit que l'alias.

```python
# deps.py
StoreIdQuery = Annotated[str | None, Query(alias="id_magasin", ...)]
# dashboard.py
def list_alerts(user: CurrentUser, store_id: StoreIdQuery = None, ...) -> AlerteList: ...
```

Les valeurs des énumérations exposées restent en français (`"en_attente"`, `"transfert"`),
seuls les noms des membres sont anglais (`StatutProposition.PENDING = "en_attente"`).

**Commentaires et docstrings** : en anglais, comme le code. Restent en français les textes
qui partent sur le fil ou dans la doc OpenAPI : messages d'erreur, `summary`, descriptions
de paramètres et d'opérations (repris du contrat), ainsi que la description du schéma `Meta`.

## Vérifier

```bash
.venv/bin/python -m pytest tests -q
```

`tests/test_contract.py` échoue si un chemin, un paramètre ou un `operationId` diverge
de `openapi.yaml`.
