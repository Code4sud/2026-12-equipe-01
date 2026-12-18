"""STOCK-IA FastAPI application.

All routes are served under `/api/v1`; the contract is exposed on
`/openapi.json` and the interactive docs on `/docs`.
"""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from .errors import ApiError, api_error_handler, validation_error_handler
from .routers import assistant, cascade, dashboard, parts, proposals, transverse

DESCRIPTION = """API du démonstrateur STOCK-IA (hackathon, garages auto/moto du ministère de l'Intérieur).

- **Une personne décide** : aucun achat n'est passé ; un transfert ne déplace le stock qu'une fois accepté par le magasin cédant.
- **Aucune invention** : tout chiffre vient du moteur déterministe, jamais du modèle de langage.
- **Transparence** : chaque réponse calculée porte `meta` (date des données, sources, version des règles).
- **IA maîtrisée** : l'assistant n'utilise que la plateforme et le SDK Oreus, en lecture seule.
"""

API_PREFIX = "/api/v1"

app = FastAPI(
    title="STOCK-IA API",
    version="1.2.0",
    summary="API du démonstrateur STOCK-IA (hackathon, garages auto/moto du ministère de l'Intérieur).",
    description=DESCRIPTION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)

for module in (transverse, dashboard, parts, cascade, proposals, assistant):
    app.include_router(module.router, prefix=API_PREFIX)
