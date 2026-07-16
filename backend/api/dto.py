"""Modelos Pydantic de request para los endpoints JSON."""
from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel


class Assignment(BaseModel):
    file_name: str
    branch: Optional[str] = None


class AnalyzeRequest(BaseModel):
    fecha: str  # 'YYYY-MM-DD'
    assignments: List[Assignment]


class ManualParam(BaseModel):
    # dict por categoria de ACERO_CARBON_CATEGORIES -> valor
    mercado: Dict[str, float] = {}
    reposicion: Dict[str, float] = {}


class ProcessRequest(BaseModel):
    fecha: str  # 'YYYY-MM-DD'
    assignments: List[Assignment]
    manual_params: Dict[str, ManualParam] = {}


class SaveAceroParamsRequest(BaseModel):
    # Parámetros manuales persistidos por sucursal (Mejora #1).
    # Estructura: { branch: {"mercado": {cat: float}, "reposicion": {cat: float}} }
    params: Dict[str, Dict[str, Dict[str, float]]] = {}
