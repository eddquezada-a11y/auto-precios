from __future__ import annotations

from typing import Iterable

from config.constants import (
    ACERO_CARBON_CATEGORIES,
    BRANCH_WAREHOUSE_CODES,
    MASTER_REQUIRED_SHEETS,
    REASONABLE_TC_MAX,
    REASONABLE_TC_MIN,
    TEMPLATE_REQUIRED_SHEETS,
)
from models.schemas import AceroManualInputs, MasterData, TemplateData, ValidationMessage
from utils.excel_helpers import load_workbook_from_bytes


def validate_workbook_structure(
    file_bytes: bytes,
    file_name: str,
    required_sheets: Iterable[str],
) -> tuple[list[str], list[ValidationMessage]]:
    messages: list[ValidationMessage] = []
    try:
        wb = load_workbook_from_bytes(file_bytes, data_only=True, read_only=True)
    except Exception as exc:
        return [], [ValidationMessage("error", f"Archivo no valido o corrupto: {exc}", file_name=file_name)]

    sheet_names = wb.sheetnames
    messages.append(
        ValidationMessage("info", f"Archivo Excel valido con {len(sheet_names)} hojas.", file_name=file_name)
    )
    missing = [sheet for sheet in required_sheets if sheet not in sheet_names]
    if missing:
        messages.append(
            ValidationMessage("error", f"Faltan hojas obligatorias: {', '.join(missing)}", file_name=file_name)
        )
    return sheet_names, messages


def validate_master_workbook(file_bytes: bytes, file_name: str):
    return validate_workbook_structure(file_bytes, file_name, MASTER_REQUIRED_SHEETS)


def validate_template_workbook(file_bytes: bytes, file_name: str):
    return validate_workbook_structure(file_bytes, file_name, TEMPLATE_REQUIRED_SHEETS)


def validate_manual_params(
    branch: str,
    params: AceroManualInputs | None,
    categorias_usadas: set[str] | None = None,
) -> list[ValidationMessage]:
    """
    Fail-closed: los parametros de Acero al carbon son OBLIGATORIOS cuando la
    sucursal usa alguna categoria en su plantilla.

    - branch=Cedis: se omite (Cedis no captura parametros manuales).
    - categorias_usadas=None: se validan las 4 categorias (modo conservador).
    - categorias_usadas={"RC 3-4-5", "GALV"}: solo esas (modo optimizado).

    El valor que entra al motor de pricing es 'reposicion'. 'mercado' se captura
    como referencia/auditoria y se escribe al template exportado; NO bloquea
    si queda en 0 pero emite warning.
    """
    messages: list[ValidationMessage] = []
    if branch == "Cedis":
        return messages

    targets = set(categorias_usadas) if categorias_usadas is not None else set(ACERO_CARBON_CATEGORIES)
    if not targets:
        return messages

    if params is None:
        messages.append(ValidationMessage(
            "error",
            f"Faltan parametros manuales de Acero al carbon (categorias: {', '.join(sorted(targets))}).",
            branch=branch,
        ))
        return messages

    for category in sorted(targets):
        reposicion = params.reposicion.get(category, 0.0) or 0.0
        if reposicion <= 0:
            messages.append(ValidationMessage(
                "error",
                f"'Costo reposicion Herinox' para {category} es obligatorio (se usa en pricing).",
                branch=branch,
            ))
        mercado = params.mercado.get(category, 0.0) or 0.0
        if mercado <= 0:
            messages.append(ValidationMessage(
                "warning",
                f"'Costo x kg mercado' para {category} es 0 (referencia/auditoria).",
                branch=branch,
            ))
    return messages


def validate_tc(tc: float, branch: str) -> list[ValidationMessage]:
    if tc is None or tc <= 0:
        return [ValidationMessage("error", f"Tipo de cambio invalido para {branch}: {tc}.", branch=branch)]
    if REASONABLE_TC_MIN < tc < REASONABLE_TC_MAX:
        return []
    return [ValidationMessage(
        "warning",
        f"Tipo de cambio inusual para {branch}: {tc:.4f}. Revisa 'Costos Outokumpu'.",
        branch=branch,
    )]


def validate_unique_branch_assignments(branches: list[str]) -> list[ValidationMessage]:
    messages: list[ValidationMessage] = []
    seen: set[str] = set()
    for branch in branches:
        if branch in seen:
            messages.append(ValidationMessage("error", f"La sucursal {branch} esta asignada mas de una vez."))
        seen.add(branch)
    return messages


def validate_branch_warehouses(master_data: MasterData, branch: str) -> list[ValidationMessage]:
    """Fail-closed: los almacenes del maestro deben coincidir con el mapeo canonico."""
    messages: list[ValidationMessage] = []
    expected = BRANCH_WAREHOUSE_CODES.get(branch)
    if expected is None:
        return [ValidationMessage("error", f"Sucursal desconocida: {branch}.", branch=branch)]

    actual = set(master_data.almacenes.get(branch, []))
    if not actual:
        messages.append(ValidationMessage(
            "error", f"Sin almacenes mapeados para {branch} en la hoja 'Almacenes' del maestro.", branch=branch,
        ))
        return messages

    extra = actual - expected
    missing = expected - actual
    if extra:
        messages.append(ValidationMessage(
            "error",
            f"{branch}: almacenes no esperados en maestro: {sorted(extra)}. Esperados: {sorted(expected)}.",
            branch=branch,
        ))
    if missing:
        messages.append(ValidationMessage(
            "error",
            f"{branch}: faltan almacenes esperados en maestro: {sorted(missing)}.",
            branch=branch,
        ))
    return messages
