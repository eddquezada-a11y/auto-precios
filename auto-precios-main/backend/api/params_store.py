"""
Persistencia simple de los parámetros manuales de Acero al carbón (Mejora #1).

Los valores manuales por sucursal (mercado/reposición × 4 categorías) cambian ~1 vez
al mes. En vez de recapturarlos cada corrida, se guardan en un archivo JSON sobre un
volumen de Docker (sin base de datos).

Ruta por la variable de entorno `ACERO_PARAMS_PATH` (default `data/acero_params.json`,
relativo al working dir del backend; en Docker se apunta a `/data/acero_params.json`
sobre un volumen nombrado). Single worker: last-write-wins, sin locks complejos.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

DEFAULT_PARAMS_PATH = "data/acero_params.json"


def _params_path() -> str:
    return os.environ.get("ACERO_PARAMS_PATH") or DEFAULT_PARAMS_PATH


def load_params() -> dict[str, Any]:
    """Lee el JSON de parámetros. Si no existe (o está corrupto), devuelve un objeto
    vacío `{"updated_at": null, "params": {}}` sin lanzar."""
    path = _params_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"updated_at": None, "params": {}}
    if not isinstance(data, dict):
        return {"updated_at": None, "params": {}}
    data.setdefault("updated_at", None)
    data.setdefault("params", {})
    return data


def save_params(params: dict[str, Any]) -> dict[str, Any]:
    """Escribe `{"updated_at": <ahora ISO>, "params": params}` de forma atómica
    (escribe a `.tmp` y `os.replace`). Crea el directorio si no existe. Devuelve el
    objeto guardado."""
    path = _params_path()
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    payload = {"updated_at": datetime.now().isoformat(timespec="seconds"), "params": params}
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)
    return payload
