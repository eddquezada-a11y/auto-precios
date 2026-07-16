"""
Orquestación pura de la pipeline de AUTO PRECIOS.

Reproduce EXACTAMENTE la secuencia de `app.py.main()` (Streamlit), cambiando solo
la E/S de Streamlit por estructuras de datos puras. NO reimplementa lógica de negocio:
llama a las mismas funciones del núcleo (`services/*`, `models/*`, `config/*`) en el
mismo orden y con los mismos argumentos.

Las funciones aquí son puras (no dependen de FastAPI ni del store de sesiones), de modo
que `tests/test_parity.py` puede ejercerlas directamente y compararlas contra la pipeline
del núcleo invocada a mano.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from config.constants import ACERO_CARBON_CATEGORIES, ACERO_PARAM_COL_TO_CATEGORY
from models.schemas import AceroManualInputs, BranchArtifacts, ValidationMessage
from services.acero_carbon import categorias_usadas_por_sucursal
from services.exporters import (
    build_branch_artifacts,
    build_global_txt,
    build_global_variaciones_excel,
    build_zip_for_artifacts,
)
from services.parser import consolidate_branch, parse_master_data, parse_template_data
from services.pricing import run_branch_pricing
from services.validators import (
    validate_branch_warehouses,
    validate_manual_params,
    validate_tc,
    validate_unique_branch_assignments,
)


# ─────────────────────────────────────────────────────────────────────────────
# Copiada VERBATIM de app.py (función pura, sin Streamlit).
# ─────────────────────────────────────────────────────────────────────────────
def _compute_real_cost_per_kg(branch_costos, branch_exist, acero_rows) -> dict[str, float | None]:
    """
    Calcula el costo x kg REAL por categoria leyendo la hoja Costos del maestro
    filtrado por sucursal. Para cada categoria, promedia val_acumulado / peso_total
    sobre los SKUs de esa categoria. Solo para referencia al usuario.
    """
    by_cat: dict[str, tuple[float, float]] = {c: (0.0, 0.0) for c in ACERO_CARBON_CATEGORIES}
    for row in acero_rows:
        sku = row.get("sku")
        if not sku:
            continue
        category = ACERO_PARAM_COL_TO_CATEGORY.get(row.get("param_col") or "")
        if not category:
            continue
        peso = 0.0
        try:
            peso = float(branch_exist.get(sku, {}).get("meta", {}).get("peso") or 0)
        except (TypeError, ValueError):
            peso = 0.0
        c = branch_costos.get(sku, {})
        qty = float(c.get("qty") or 0)
        val = float(c.get("val") or 0)
        if qty > 0 and peso > 0 and val > 0:
            v_ac, p_ac = by_cat[category]
            by_cat[category] = (v_ac + val, p_ac + qty * peso)
    out: dict[str, float | None] = {}
    for cat, (v_ac, p_ac) in by_cat.items():
        out[cat] = round(v_ac / p_ac, 4) if p_ac > 0 else None
    return out


# ─────────────────────────────────────────────────────────────────────────────
# SOLO DISPLAY (Mejora #2). Espejo de _compute_real_cost_per_kg pero agrupando por
# el TIPO DE MATERIAL real (la sección `row["category"]`), no por la fórmula de
# col I (`param_col`). NO participa en pricing ni validación ni exporters; su único
# consumidor es el campo `referencia` de la respuesta de /analyze.
# ─────────────────────────────────────────────────────────────────────────────
def _referencia_por_tipo(branch_costos, branch_exist, acero_rows):
    """SOLO display. Agrupa el costo x kg real por TIPO DE MATERIAL real (la sección
    `row["category"]`), no por la fórmula de col I. No participa en pricing ni validación.

    Devuelve por categoría:
      - usada: True si hay algún SKU de esa sección con peso_unitario > 0 (maestro).
      - costo_kg_real: promedio ponderado Σval / Σ(qty*peso) sobre SKUs de esa sección
        con qty>0, peso>0 y val>0; None si no hay datos.
    """
    cost_acc = {c: [0.0, 0.0] for c in ACERO_CARBON_CATEGORIES}  # [Σval, Σ(qty*peso)]
    usada = {c: False for c in ACERO_CARBON_CATEGORIES}
    for row in acero_rows:
        sku = row.get("sku")
        if not sku:
            continue
        category = row.get("category")  # la SECCIÓN (tipo de material real)
        if category not in ACERO_CARBON_CATEGORIES:
            continue
        try:
            peso = float(branch_exist.get(sku, {}).get("meta", {}).get("peso") or 0)
        except (TypeError, ValueError):
            peso = 0.0
        if peso > 0:
            usada[category] = True
        c = branch_costos.get(sku, {})
        try:
            qty = float(c.get("qty") or 0)
            val = float(c.get("val") or 0)
        except (TypeError, ValueError):
            qty = val = 0.0
        if qty > 0 and peso > 0 and val > 0:
            cost_acc[category][0] += val
            cost_acc[category][1] += qty * peso
    out = {}
    for cat in ACERO_CARBON_CATEGORIES:
        v, p = cost_acc[cat]
        out[cat] = {"usada": usada[cat], "costo_kg_real": round(v / p, 4) if p > 0 else None}
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Helpers de la capa HTTP (no son lógica de negocio).
# ─────────────────────────────────────────────────────────────────────────────
def parse_fecha(fecha_str: str) -> datetime:
    """Convierte 'YYYY-MM-DD' igual que app.py:
    fecha = datetime.combine(date.fromisoformat(...), datetime.min.time())."""
    return datetime.combine(date.fromisoformat(fecha_str), datetime.min.time())


def serialize_messages(messages: list[ValidationMessage]) -> list[dict[str, Any]]:
    return [
        {"level": m.level, "message": m.message, "branch": m.branch, "file_name": m.file_name}
        for m in messages
    ]


def build_manual_params_by_branch(
    selected_branches: list[str],
    manual_params_raw: dict[str, dict[str, dict[str, float]]],
) -> dict[str, AceroManualInputs]:
    """
    Reemplaza a `get_manual_params_from_state` de app.py: construye un
    `AceroManualInputs` por sucursal (Cedis excluido), con dicts sobre las 4
    categorias de ACERO_CARBON_CATEGORIES. La estructura resultante es idéntica
    a la que producía el flujo de Streamlit.
    """
    params_by_branch: dict[str, AceroManualInputs] = {}
    for branch in selected_branches:
        if branch == "Cedis":
            continue
        raw = manual_params_raw.get(branch, {}) or {}
        raw_mercado = raw.get("mercado", {}) or {}
        raw_reposicion = raw.get("reposicion", {}) or {}
        mercado = {
            category: float(raw_mercado.get(category, 0.0) or 0.0)
            for category in ACERO_CARBON_CATEGORIES
        }
        reposicion = {
            category: float(raw_reposicion.get(category, 0.0) or 0.0)
            for category in ACERO_CARBON_CATEGORIES
        }
        params_by_branch[branch] = AceroManualInputs(mercado=mercado, reposicion=reposicion)
    return params_by_branch


def _selected_pairs(assignments: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Lista de (file_name, branch) de las plantillas con sucursal asignada (no vacía)."""
    return [(a["file_name"], a["branch"]) for a in assignments if a.get("branch")]


def _branch_context(master_data, template_data, branch: str) -> dict[str, Any] | None:
    """
    Reproduce el pre-parseo de FASE 1 de app.py para una sucursal:
    consolida la sucursal y calcula categorias usadas + costo x kg real.
    Devuelve None para Cedis (que no captura parámetros), igual que app.py
    (que hace `continue` para Cedis).
    """
    wh_codes = master_data.almacenes.get(branch, [])
    bc, be, _ = consolidate_branch(
        branch, wh_codes, master_data.costos, master_data.existencias, master_data.listas
    )
    if branch == "Cedis":
        return None
    cat_usadas = categorias_usadas_por_sucursal(template_data.acero_rows, be)
    costo_real = _compute_real_cost_per_kg(bc, be, template_data.acero_rows)
    # SOLO display (Mejora #2): referencia por tipo de material real.
    referencia = _referencia_por_tipo(bc, be, template_data.acero_rows)
    return {
        "categorias_usadas": cat_usadas,
        "costo_kg_real_por_categoria": costo_real,
        "referencia": referencia,
    }


# ─────────────────────────────────────────────────────────────────────────────
# FASE 1 — analyze (asignación + validación de almacenes + pre-parseo)
# ─────────────────────────────────────────────────────────────────────────────
def run_analyze(
    master_bytes: bytes,
    templates_bytes_by_name: dict[str, bytes],
    assignments: list[dict[str, Any]],
    fecha_str: str,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """
    Devuelve (response_dict, cache). `cache` trae master_data y los template_data
    parseados (keyed por (file_name, branch)) para reutilizar en process; es None
    cuando la respuesta está bloqueada.
    """
    selected = _selected_pairs(assignments)
    selected_branches = [b for _, b in selected]

    # 1. Asignaciones únicas (fail-closed).
    assignment_messages = validate_unique_branch_assignments(selected_branches)
    if any(m.level == "error" for m in assignment_messages):
        return (
            {
                "blocked": True,
                "warehouse_validation": serialize_messages(assignment_messages),
                "branches": [],
            },
            None,
        )

    # 2. Parseo del maestro.
    master_data = parse_master_data(master_bytes)

    # 3. Validación de almacenes por sucursal (fail-closed).
    wh_messages: list[ValidationMessage] = []
    for branch in selected_branches:
        wh_messages.extend(validate_branch_warehouses(master_data, branch))
    if any(m.level == "error" for m in wh_messages):
        return (
            {"blocked": True, "warehouse_validation": serialize_messages(wh_messages), "branches": []},
            None,
        )

    # 4. Pre-parseo por plantilla: categorias usadas + costo real por categoria.
    branches_out: list[dict[str, Any]] = []
    parsed_templates: dict[tuple[str, str], Any] = {}
    for file_name, branch in selected:
        template_data = parse_template_data(templates_bytes_by_name[file_name], file_name, branch)
        parsed_templates[(file_name, branch)] = template_data
        ctx = _branch_context(master_data, template_data, branch)
        branches_out.append(
            {
                "branch": branch,
                "is_cedis": branch == "Cedis",
                "categorias_usadas": sorted(ctx["categorias_usadas"]) if ctx else [],
                "costo_kg_real": ctx["costo_kg_real_por_categoria"] if ctx else {},
                # SOLO display (Mejora #2): por tipo de material real, no por fórmula col I.
                "referencia": ctx["referencia"] if ctx else {},
            }
        )

    response = {
        "blocked": False,
        "warehouse_validation": serialize_messages(wh_messages),
        "branches": branches_out,
    }
    cache = {"master_data": master_data, "templates": parsed_templates}
    return response, cache


# ─────────────────────────────────────────────────────────────────────────────
# FASE 2 — process (parámetros manuales + pricing + generación de artefactos)
# ─────────────────────────────────────────────────────────────────────────────
def run_process(
    master_bytes: bytes,
    templates_bytes_by_name: dict[str, bytes],
    assignments: list[dict[str, Any]],
    manual_params_raw: dict[str, dict[str, dict[str, float]]],
    fecha_str: str,
    cache: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, bytes]]:
    """
    Devuelve (response_dict, file_bytes_map). `file_bytes_map` mapea nombre de
    archivo -> bytes para todos los artefactos generados (por sucursal + globales
    + zip), listo para guardarse en la sesión. Está vacío si la respuesta bloquea.
    """
    selected = _selected_pairs(assignments)
    selected_branches = [b for _, b in selected]
    fecha = parse_fecha(fecha_str)

    cache = cache or {}
    master_data = cache.get("master_data") or parse_master_data(master_bytes)
    cached_templates: dict[tuple[str, str], Any] = cache.get("templates", {})

    def _template(file_name: str, branch: str):
        td = cached_templates.get((file_name, branch))
        if td is None:
            td = parse_template_data(templates_bytes_by_name[file_name], file_name, branch)
        return td

    manual_params_by_branch = build_manual_params_by_branch(selected_branches, manual_params_raw)

    # 1. Recalcular contexto de categorias_usadas (la validación de params depende de él).
    contexto_por_sucursal: dict[str, dict[str, Any]] = {}
    parsed_templates: dict[tuple[str, str], Any] = {}
    for file_name, branch in selected:
        template_data = _template(file_name, branch)
        parsed_templates[(file_name, branch)] = template_data
        ctx = _branch_context(master_data, template_data, branch)
        if ctx is not None:
            contexto_por_sucursal[branch] = ctx

    # 2. Validación fail-closed de parámetros manuales por categoria usada.
    manual_messages: list[ValidationMessage] = []
    for branch in selected_branches:
        cat_usadas = contexto_por_sucursal.get(branch, {}).get("categorias_usadas")
        manual_messages.extend(
            validate_manual_params(
                branch, manual_params_by_branch.get(branch), categorias_usadas=cat_usadas
            )
        )
    if any(m.level == "error" for m in manual_messages):
        return (
            {
                "blocked": True,
                "validation": serialize_messages(manual_messages),
                "branches": [],
                "global": None,
                "errors": [],
            },
            {},
        )

    # 3. Loop de pricing por plantilla (mismo orden que app.py).
    artifacts: list[BranchArtifacts] = []
    error_rows: list[dict[str, Any]] = []
    for file_name, branch in selected:
        try:
            template_data = parsed_templates[(file_name, branch)]
            tc_messages = validate_tc(template_data.tc, branch)
            if any(m.level == "error" for m in tc_messages):
                error_rows.extend(
                    {"level": m.level, "branch": branch, "message": m.message} for m in tc_messages
                )
                continue

            (
                results,
                stats,
                branch_warnings,
                summary_rows,
                lookups,
                branch_costos,
                branch_exist,
                branch_lista,
            ) = run_branch_pricing(
                master_data=master_data,
                template_data=template_data,
                manual_params=manual_params_by_branch.get(branch),
            )

            artifact = build_branch_artifacts(
                branch=branch,
                template_data=template_data,
                results=results,
                lookups=lookups,
                stats=stats,
                summary_rows=summary_rows,
                branch_costos=branch_costos,
                branch_exist=branch_exist,
                branch_lista=branch_lista,
                warnings=branch_warnings,
                fecha=fecha,
                manual_params=manual_params_by_branch.get(branch),
            )
            artifacts.append(artifact)
        except Exception as exc:  # noqa: BLE001 — replica el try/except por sucursal de app.py
            error_rows.append({"level": "error", "branch": branch, "message": str(exc)})

    # 4. Salidas globales + recolección de bytes.
    file_bytes_map: dict[str, bytes] = {}
    global_info: dict[str, str] | None = None
    if artifacts:
        zip_name, zip_payload = build_zip_for_artifacts(artifacts, fecha)
        global_txt_name, global_txt_payload = build_global_txt(artifacts, fecha)
        global_xlsx_name, global_xlsx_payload = build_global_variaciones_excel(artifacts, fecha)

        for art in artifacts:
            file_bytes_map[art.lista_excel_name] = art.lista_excel_bytes
            file_bytes_map[art.costos_excel_name] = art.costos_excel_bytes
            file_bytes_map[art.txt_name] = art.txt_bytes
        file_bytes_map[zip_name] = zip_payload
        file_bytes_map[global_txt_name] = global_txt_payload
        file_bytes_map[global_xlsx_name] = global_xlsx_payload

        global_info = {"zip": zip_name, "txt": global_txt_name, "xlsx": global_xlsx_name}

    branches_out: list[dict[str, Any]] = []
    for art in artifacts:
        tipo_cambio = next(
            (r["Valor"] for r in art.summary_rows if r["Métrica"] == "Tipo de Cambio"), None
        )
        branches_out.append(
            {
                "branch": art.branch,
                "stats": {
                    "total": art.stats.get("total"),
                    "con_precio": art.stats.get("con_precio"),
                    "variaciones": art.stats.get("variaciones"),
                    "nuevos": art.stats.get("nuevos"),
                    "perdidos": art.stats.get("perdidos"),
                    "sin_stock": art.stats.get("sin_stock"),
                    "sin_costo": art.stats.get("sin_costo"),
                },
                "tipo_cambio": tipo_cambio,
                "summary_rows": art.summary_rows,
                "warnings": list(art.warnings),
                "files": {
                    "lista": art.lista_excel_name,
                    "costos": art.costos_excel_name,
                    "txt": art.txt_name,
                },
            }
        )

    response = {
        "blocked": False,
        "validation": serialize_messages(manual_messages),
        "branches": branches_out,
        "global": global_info,
        "errors": error_rows,
    }
    return response, file_bytes_map
