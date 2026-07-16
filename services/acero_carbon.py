from __future__ import annotations

from typing import Any

from config.constants import (
    ACERO_CATEGORY_TO_PARAM_COL,
    ACERO_PARAM_COL_TO_CATEGORY,
)
from models.schemas import AceroManualInputs


def _extract_weight(branch_exist: dict[str, dict[str, Any]], sku: str) -> float:
    try:
        meta = branch_exist.get(sku, {}).get("meta", {})
        return float(meta.get("peso") or 0)
    except (TypeError, ValueError):
        return 0.0


def categorias_usadas_por_sucursal(
    acero_rows: list[dict[str, Any]],
    branch_exist: dict[str, dict[str, Any]],
) -> set[str]:
    """
    Devuelve el conjunto de categorias de Acero al carbon EFECTIVAMENTE usadas
    en la plantilla de la sucursal. Una categoria cuenta como "usada" si hay
    al menos un SKU cuya formula de col I apunta a esa columna de parametro
    Y el SKU tiene peso_unitario > 0 en Existencias del maestro.
    """
    usadas: set[str] = set()
    for row in acero_rows:
        sku = row.get("sku")
        if not sku:
            continue
        param_col = row.get("param_col")
        category = ACERO_PARAM_COL_TO_CATEGORY.get(param_col or "")
        if not category:
            continue
        if _extract_weight(branch_exist, sku) > 0:
            usadas.add(category)
    return usadas


def build_acero_lookup(
    acero_rows: list[dict[str, Any]],
    manual_inputs: AceroManualInputs | None,
    branch_exist: dict[str, dict[str, Any]],
    branch_lista: dict[str, dict[str, Any]],
    warnings: list[str],
    branch: str,
) -> dict[str, dict[str, Any]]:
    """
    Construye el lookup de Acero al carbon (fuente de pricing).

    POLITICA (unica verdad alineada con sistema viejo):
        costo_final_mxn = costo_reposicion_herinox_kg_categoria * peso_unitario_sku

    Donde:
    - La CATEGORIA de cada fila se determina por la FORMULA real de col I en el
      template ($L$5 -> RC 3-4-5, $M$5 -> RC 6, $N$5 -> RF 3-4-5, $O$5 -> GALV).
      Esto se parsea en parser.parse_acero_rows como `param_col`.
    - El VALOR de costo_reposicion_herinox_kg es INPUT OBLIGATORIO del usuario
      (manual_inputs.reposicion[categoria]) cuando la categoria se usa en la sucursal.
    - peso_unitario viene de Existencias del maestro (branch_exist[sku].meta.peso).

    Fuente de cada SKU en el lookup resultante:
        "manual_inputs"  -> calculo con el valor que ingreso el usuario (canonico)
        "template_col_i" -> valor precalculado por Excel en col I (solo cuando el
                            template ya viene lleno; equivalente funcional)

    Si el usuario NO proporciono el valor para la categoria de un SKU y el template
    tampoco trae col I, el SKU queda FUERA del lookup y tomara Costo Prom. si existe
    (comportamiento del sistema viejo).
    """
    lookup: dict[str, dict[str, Any]] = {}

    reposicion_manual: dict[str, float] = {}
    if manual_inputs is not None:
        reposicion_manual = {k: float(v) for k, v in manual_inputs.reposicion.items() if v and v > 0}

    for row in acero_rows:
        sku = row.get("sku")
        if not sku:
            continue

        peso_unit = _extract_weight(branch_exist, sku)
        param_col = row.get("param_col")
        category = ACERO_PARAM_COL_TO_CATEGORY.get(param_col or "") if param_col else None
        raw_cost = row.get("raw_cost_col_i")

        # Prioridad 1: input manual del usuario (canonico de pricing)
        if category and peso_unit > 0:
            reposicion_kg = reposicion_manual.get(category)
            if reposicion_kg and reposicion_kg > 0:
                costo_repos = round(float(reposicion_kg) * peso_unit, 4)
                lookup[sku] = {
                    "categoria": category,
                    "param_col": param_col,
                    "costo_final_mxn": costo_repos,
                    "costo_reposicion": costo_repos,
                    "costo_reposicion_kg": float(reposicion_kg),
                    "costo_mercado_kg": (manual_inputs.mercado.get(category)
                                         if manual_inputs else None),
                    "peso_unitario": peso_unit,
                    "source": "manual_inputs",
                }
                continue

        # Prioridad 2: col I precalculada por Excel (templates ya llenados manualmente).
        # Este camino existe para compatibilidad con plantillas que ya vienen evaluadas;
        # en operacion real (template vacio) nunca se usa.
        if isinstance(raw_cost, (int, float)) and raw_cost > 0:
            lookup[sku] = {
                "categoria": category,
                "param_col": param_col,
                "costo_final_mxn": round(float(raw_cost), 4),
                "costo_reposicion": round(float(raw_cost), 4),
                "costo_reposicion_kg": (round(float(raw_cost) / peso_unit, 6)
                                         if peso_unit > 0 else None),
                "costo_mercado_kg": None,
                "peso_unitario": peso_unit,
                "source": "template_col_i",
            }
            continue

        # Si no hay input manual ni col I precalculada, el SKU no entra al lookup.
        # Pricing tomara Costo Prom. si existe.

    return lookup
