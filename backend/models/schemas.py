from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ValidationMessage:
    level: str  # info, warning, error
    message: str
    file_name: str | None = None
    branch: str | None = None


@dataclass
class UploadedTemplateRef:
    file_name: str
    file_bytes: bytes
    detected_branch: str | None = None
    selected_branch: str | None = None
    valid: bool = False
    messages: List[ValidationMessage] = field(default_factory=list)
    sheet_names: List[str] = field(default_factory=list)


@dataclass
class AceroManualInputs:
    mercado: Dict[str, float]
    reposicion: Dict[str, float]


@dataclass
class TemplateData:
    branch: str
    file_name: str
    file_bytes: bytes
    tc: float
    markup: Dict[str, float]
    outokumpu: Dict[str, float]
    soleras: Dict[str, Dict[str, Any]]
    acero_rows: List[Dict[str, Any]]
    linea_grupo: Dict[str, tuple[str, str]]
    workbook_sheet_names: List[str] = field(default_factory=list)
    template_costos: Dict[str, Dict[str, Any]] = field(default_factory=dict)


@dataclass
class MasterData:
    almacenes: Dict[str, List[str]]
    existencias: Dict[str, Dict[str, Any]]
    costos: Dict[str, Dict[str, Any]]
    listas: Dict[str, Dict[str, Dict[str, Any]]]
    warnings: List[str] = field(default_factory=list)


@dataclass
class BranchArtifacts:
    branch: str
    lista_excel_name: str
    lista_excel_bytes: bytes
    costos_excel_name: str
    costos_excel_bytes: bytes
    txt_name: str
    txt_bytes: bytes
    stats: Dict[str, Any]
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    summary_rows: List[Dict[str, Any]] = field(default_factory=list)
    results: List[Dict[str, Any]] = field(default_factory=list)
