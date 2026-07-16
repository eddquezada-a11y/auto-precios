"""
App FastAPI de AUTO PRECIOS.

Monta CORS (configurable por FRONTEND_ORIGINS) y el router bajo el prefijo /api.
En producción nginx sirve el SPA y proxya /api, así que CORS solo importa en dev.

Correr (desde backend/):  uvicorn api.main:app --reload
En prod/Docker:           uvicorn api.main:app --host 0.0.0.0 --port 8000 --workers 1
                          (un solo worker: el store de sesiones vive en memoria)
"""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .routes import router

DEFAULT_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def _frontend_origins() -> list[str]:
    raw = os.environ.get("FRONTEND_ORIGINS", "")
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins or DEFAULT_ORIGINS


app = FastAPI(title="AUTO PRECIOS API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_frontend_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")


@app.get("/api/health")
def health():
    return {"status": "ok"}
