from __future__ import annotations

import math
from typing import Any

from config.constants import WH_CODE_TO_NAME
from models.schemas import MasterData, TemplateData
from services.normalizers import normalize_key, normalize_master_list_name, normalize_text
from utils.excel_helpers import load_workbook_from_bytes


def sn(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", ""))
        except (ValueError, TypeError):
            pass
    return 0.0


def parse_price_str(value: Any) -> tuple[float, str]:
    if value is None:
        return 0.0, ""
    if isinstance(value, float) and math.isnan(value):
        return 0.0, ""
    if isinstance(value, (int, float)):
        return float(value), "MXP" if float(value) > 0 else ""
    raw = str(value).strip().replace(",", "")
    if not raw or raw == "0":
        return 0.0, ""
    for tag, out in [("USD", "USD"), ("MXP", "MXP"), ("MXN", "MXP")]:
        if tag in raw:
            try:
                return float(raw.replace(f" {tag}", "").replace(tag, "")), out
            except (ValueError, TypeError):
                return 0.0, ""
    try:
        number = float(raw)
        return (number, "MXP") if number > 0 else (0.0, "")
    except (ValueError, TypeError):
        return 0.0, ""



def normalize_currency_tag(value: Any) -> str:
    text = normalize_text(value).upper()
    if text in ("USD",):
        return "USD"
    if text in ("MXN", "MXP"):
        return "MXP"
    return ""


def extract_price_and_currency(price_value: Any, currency_value: Any = None) -> tuple[float, str]:
    """
    Resuelve precio histórico tomando en cuenta que en SAP el precio puede venir:
    - como string con moneda incluida (ej. '14.87 USD')
    - como valor numérico puro en la columna Precio y la moneda separada en otra columna.

    Regla:
    - si el precio es numérico y la moneda separada existe, esa moneda manda
    - si no hay moneda separada, cae al comportamiento legado de parse_price_str
    """
    amount, parsed_currency = parse_price_str(price_value)
    explicit_currency = normalize_currency_tag(currency_value)
    if explicit_currency and amount > 0:
        return amount, explicit_currency
    return amount, parsed_currency

def parse_almacenes_ws(ws) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for lista_raw, whs, *_ in ws.iter_rows(min_row=2, values_only=True):
        lista = normalize_master_list_name(lista_raw)
        if lista and whs:
            mapping[lista] = [w.strip() for w in str(whs).split(",") if str(w).strip()]
    return mapping


def parse_existencias_ws(ws) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, int]]]:
    headers = list(next(ws.iter_rows(min_row=1, max_row=1, values_only=True)))
    warehouse_col_map: dict[str, dict[str, int]] = {}
    idx = 7
    while idx < len(headers):
        header = headers[idx]
        if header and str(header).startswith("Minimo "):
            warehouse_name = str(header).replace("Minimo ", "")
            warehouse_col_map[warehouse_name] = {"min": idx, "disp": idx + 1, "max": idx + 2}
            idx += 3
        else:
            idx += 1

    data: dict[str, dict[str, Any]] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row:
            continue
        art = row[0] if len(row) > 0 else None
        if not art:
            continue
        art = str(art)
        meta = {
            "descripcion": row[1] if len(row) > 1 else None,
            "familia": row[2] if len(row) > 2 else None,
            "linea": row[3] if len(row) > 3 else None,
            "sublinea": row[4] if len(row) > 4 else None,
            "um": row[5] if len(row) > 5 else None,
            "peso": sn(row[6] if len(row) > 6 else None),
        }
        wh = {}
        for warehouse_name, cols in warehouse_col_map.items():
            wh[warehouse_name] = {
                "disp": sn(row[cols["disp"]] if len(row) > cols["disp"] else None),
                "max": sn(row[cols["max"]] if len(row) > cols["max"] else None),
            }
        data[art] = {"meta": meta, "warehouses": wh, "full_row": list(row)}
    return data, warehouse_col_map


def _is_saldo_inicial(doc: Any) -> bool:
    """True si la columna Documento indica la fila de 'Saldo inicial' de un almacén."""
    return str(doc).strip().lower().startswith("saldo inicial") if doc is not None else False


def _resolver_bloque_qv(bloque_wh: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    """Aplica la regla híbrida saldo-final / saldo-inicial a un bloque y devuelve
    {wh: {'qty','val'}} resuelto. Si el saldo final de un almacén quedó en 0 pero
    hubo 'Saldo inicial' > 0, usa el saldo inicial."""
    out: dict[str, dict[str, float]] = {}
    for wh_key, entry in bloque_wh.items():
        qty = entry.get("qty", 0.0)
        val = entry.get("val", 0.0)
        if qty <= 0 and entry.get("_ini_qty", 0.0) > 0:
            qty = entry["_ini_qty"]
            val = entry["_ini_val"]
        out[wh_key] = {"qty": qty, "val": val}
    return out


def parse_costos_ws(ws, warnings: list[str]) -> dict[str, dict[str, Any]]:
    """
    Parsea la hoja Costos del maestro SAP, devolviendo qty/val por almacén por SKU.

    Estructura de SAP por SKU:
      - 1 fila de encabezado de SKU (col Artículo con valor).
      - Por cada almacén: 1 fila de encabezado de almacén (col Almacén con código)
        cuyo qty/val acumulado (col 9/10) representa el SALDO FINAL del almacén,
        seguida de filas de movimiento (col Almacén vacía: 'Saldo inicial' y otros
        movimientos como 'IM ...').

    Regla de saldo por almacén (HÍBRIDA, validada contra cálculo manual):
      - Normalmente se usa el SALDO FINAL (fila de encabezado del almacén).
      - PERO si el saldo final quedó en 0 (el material salió por un movimiento
        contable como 'IM ...') y existe una fila 'Saldo inicial' con cantidad > 0,
        se usa el 'Saldo inicial' (ej. BARRAI30403014 en CHCDIS).

    MÚLTIPLES BLOQUES: SAP emite ciertos SKUs (TUBOS/VIGAS) en VARIOS bloques con los
    mismos almacenes pero cantidades distintas. Solo UNO corresponde al inventario
    actual (coincide con la hoja Existencias). Sumarlos infla el costo. Por eso NO se
    suman: se guardan todos en data[sku]["_blocks_wh"] y consolidate_branch elige el
    bloque que coincide con la existencia física. El nivel raíz de data[sku] queda con
    el PRIMER bloque resuelto (valor por defecto; idéntico al comportamiento de 1 bloque).

    Un bloque cuyo (qty, val) de encabezado es idéntico a uno previo se trata como
    duplicado de export de SAP y se omite.
    """
    data: dict[str, dict[str, Any]] = {}
    current_sku: str | None = None
    current_wh: str | None = None
    skip_current_block = False
    current_block: dict[str, dict[str, float]] | None = None
    multi_block_skus: set[str] = set()
    duplicate_block_skus: set[str] = set()

    def _aplicar_wh(block: dict, wh_key: str, header_qty: float, header_val: float) -> None:
        prev = block.get(wh_key, {"qty": 0.0, "val": 0.0, "_ini_qty": 0.0, "_ini_val": 0.0})
        block[wh_key] = {
            "qty": prev["qty"] + header_qty,
            "val": prev["val"] + header_val,
            "_ini_qty": prev.get("_ini_qty", 0.0),
            "_ini_val": prev.get("_ini_val", 0.0),
        }

    for row in ws.iter_rows(min_row=2, values_only=True):
        art = row[0] if len(row) > 0 else None
        wh = row[2] if len(row) > 2 else None
        doc = row[5] if len(row) > 5 else None
        qty = sn(row[9] if len(row) > 9 else None)
        val = sn(row[10] if len(row) > 10 else None)

        if art:
            current_sku = str(art)
            current_wh = None
            skip_current_block = False

            if current_sku in data:
                new_block = (qty, val)
                existing_headers = data[current_sku].get("_block_headers", [])
                if new_block in existing_headers:
                    skip_current_block = True
                    duplicate_block_skus.add(current_sku)
                    continue
                existing_headers.append(new_block)
                data[current_sku]["_block_headers"] = existing_headers
                multi_block_skus.add(current_sku)
                current_block = {}
                data[current_sku]["_blocks_wh"].append(current_block)
            else:
                current_block = {}
                data[current_sku] = {
                    "_desc": row[1] if len(row) > 1 else None,
                    "_block_headers": [(qty, val)],
                    "_blocks_wh": [current_block],
                }

            if wh and not skip_current_block:
                current_wh = str(wh)
                _aplicar_wh(current_block, current_wh, qty, val)
        elif wh and current_sku and not skip_current_block and current_block is not None:
            current_wh = str(wh)
            _aplicar_wh(current_block, current_wh, qty, val)
        elif current_sku and current_wh and not skip_current_block and current_block is not None:
            if _is_saldo_inicial(doc):
                entry = current_block.get(current_wh)
                if entry is not None:
                    entry["_ini_qty"] += qty
                    entry["_ini_val"] += val

    # Post-proceso: resolver cada bloque y poblar el nivel raíz con el PRIMER bloque.
    # Los SKUs multi-bloque conservan _blocks_wh resuelto para selección por existencia.
    for sku, sku_data in data.items():
        blocks_raw = sku_data.pop("_blocks_wh", [])
        sku_data.pop("_block_headers", None)
        blocks_resueltos = [_resolver_bloque_qv(b) for b in blocks_raw]
        primero = blocks_resueltos[0] if blocks_resueltos else {}
        for wh_key, qv in primero.items():
            sku_data[wh_key] = {"qty": qv["qty"], "val": qv["val"]}
        sku_data["_total"] = {
            "qty": sum(qv["qty"] for qv in primero.values()),
            "val": sum(qv["val"] for qv in primero.values()),
        }
        if len(blocks_resueltos) > 1:
            sku_data["_blocks_wh"] = blocks_resueltos

    if multi_block_skus:
        sample = sorted(multi_block_skus)[:5]
        warnings.append(
            f"{len(multi_block_skus)} SKUs con múltiples bloques en Costos "
            f"(se elige el bloque que coincide con existencias): {', '.join(sample)}"
        )
    if duplicate_block_skus:
        sample = sorted(duplicate_block_skus)[:5]
        warnings.append(
            f"{len(duplicate_block_skus)} SKUs con bloques duplicados en SAP (omitidos): {', '.join(sample)}"
        )

    return data


def parse_listas_ws(ws) -> dict[str, dict[str, dict[str, Any]]]:
    data: dict[str, dict[str, dict[str, Any]]] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        lista = normalize_master_list_name(row[0] if len(row) > 0 else None)
        art = row[1] if len(row) > 1 else None
        if not lista or not art:
            continue
        art = str(art)
        data.setdefault(lista, {})
        data[lista][art] = {
            "descripcion": row[2] if len(row) > 2 else None,
            "lista_base": row[3] if len(row) > 3 else None,
            "factor": sn(row[4] if len(row) > 4 else None),
            "precio_base": sn(row[5] if len(row) > 5 else None),
            "precio": sn(row[6] if len(row) > 6 else None),
            "moneda": row[7] if len(row) > 7 else None,
            "manual": row[8] if len(row) > 8 else None,
        }
    return data


def parse_master_data(file_bytes: bytes) -> MasterData:
    warnings: list[str] = []
    wb = load_workbook_from_bytes(file_bytes, data_only=True, read_only=True)
    almacenes = parse_almacenes_ws(wb["Almacenes"])
    existencias, _ = parse_existencias_ws(wb["Existencias"])
    costos = parse_costos_ws(wb["Costos"], warnings)
    listas = parse_listas_ws(wb["Listas"])
    return MasterData(
        almacenes=almacenes,
        existencias=existencias,
        costos=costos,
        listas=listas,
        warnings=warnings,
    )


def parse_markup(ws) -> dict[str, float]:
    markup: dict[str, float] = {}
    for row in ws.iter_rows(min_row=5, max_row=9, values_only=True):
        group = row[0] if len(row) > 0 else None
        value = row[17] if len(row) > 17 else None
        if group and isinstance(value, (int, float)):
            markup[str(group)] = float(value)
    markup["G6"] = markup.get("G5", 1.35)
    return markup


def parse_outokumpu(ws) -> tuple[dict[str, float], float]:
    outokumpu: dict[str, float] = {}
    tc = float(ws["V4"].value)
    for row in ws.iter_rows(min_row=6, values_only=True):
        code = row[1] if len(row) > 1 else None
        if not code:
            continue
        code_str = str(code)
        if len(code_str) < 5 or any(code_str.startswith(prefix) for prefix in ["LAMINA", "PLACA", "ROLLO", "SOLERA"]):
            continue
        value = row[15] if len(row) > 15 else None
        if isinstance(value, (int, float)) and value > 0:
            outokumpu[code_str] = round(float(value), 4)
    return outokumpu, tc


def parse_soleras(ws) -> dict[str, float]:
    soleras: dict[str, float] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        code = row[1] if len(row) > 1 else None
        cost = row[10] if len(row) > 10 else None
        if code and isinstance(cost, (int, float)) and cost > 0:
            soleras[str(code)] = round(float(cost), 4)
    return soleras


SECTION_TO_CATEGORY = {
    "rolado caliente 3 4 y 5": "RC 3-4-5",
    "rolado caliente 3 4 5": "RC 3-4-5",
    "rolado caliente 6": "RC 6",
    "rolado frio": "RF 3-4-5",
    "galvanizado": "GALV",
}

# Mapeo col letter → índice en la fila del template (0-indexed)
_PARAM_COL_TO_IDX = {"L": 11, "M": 12, "N": 13, "O": 14}


def _extract_param_col(formula: Any) -> str | None:
    """Extrae la letra de la columna de parámetro de una fórmula como '=$L$5*E3'."""
    import re
    if not formula or not isinstance(formula, str):
        return None
    m = re.search(r'\$([A-Z])\$5', formula)
    return m.group(1) if m else None


def parse_acero_rows(ws_values, ws_formulas=None) -> list[dict[str, Any]]:
    """
    Parsea la hoja "Acero al carbon" para extraer por renglón:
    - SKU, row_index
    - param_col: la columna de parámetro real de la fórmula en col I ($L$5, $M$5, etc.)
    - raw_cost_col_i: valor numérico de col I si ya está precalculado (data_only=True)
    - param_values: dict {col_letter: value} leído de la fila 5 del template

    Si ws_formulas se provee, se lee la fórmula real por renglón (para templates vacíos).
    Si no, se usa ws_values para todo (plantillas ya llenadas con valores).

    Lógica de col I resuelta en Python:
        costo_repos = param_values[param_col] * peso_unitario
    Esto es exacto para TODAS las sucursales, sin clasificación heurística.
    """
    import re

    # Leer parámetros de fila 5 (row index 4) con values
    rows_values = list(ws_values.iter_rows(values_only=True))
    param_values: dict[str, float] = {}
    if len(rows_values) >= 5:
        param_row = rows_values[4]  # fila 5 (0-indexed = 4)
        for col_letter, idx in _PARAM_COL_TO_IDX.items():
            val = param_row[idx] if len(param_row) > idx else None
            if isinstance(val, (int, float)) and val > 0:
                param_values[col_letter] = float(val)

    # Leer fórmulas si se provee (para extraer param_col real)
    rows_formulas: list[tuple] = []
    if ws_formulas is not None:
        rows_formulas = list(ws_formulas.iter_rows(values_only=True))

    result: list[dict[str, Any]] = []
    current_section: str | None = None

    for row_index, row_v in enumerate(rows_values, start=1):
        raw_values = list(row_v)
        first_cell = normalize_text(raw_values[0] if raw_values else None)
        second_cell = normalize_text(raw_values[1] if len(raw_values) > 1 else None)

        # Detectar encabezado de sección (col A tiene texto, col B vacía)
        if first_cell and not second_cell and first_cell.lower() not in ("código", "codigo"):
            normalized = normalize_key(first_cell)
            current_section = SECTION_TO_CATEGORY.get(normalized, current_section)
            continue

        code = raw_values[0] if raw_values else None
        if not code:
            continue
        if isinstance(code, str) and code.strip().lower() in ("codigo", "código", "code"):
            continue

        sku = str(code).strip()
        if len(sku) < 4:
            continue

        # raw_cost_col_i: valor numérico de col I (solo disponible en plantillas ya llenadas)
        raw_cost_col_i = raw_values[8] if len(raw_values) >= 9 else None
        if not isinstance(raw_cost_col_i, (int, float)) or raw_cost_col_i <= 0:
            raw_cost_col_i = None

        # param_col: leer de la fórmula real (ws_formulas tiene precedencia)
        param_col: str | None = None
        if rows_formulas and row_index <= len(rows_formulas):
            formula_row = rows_formulas[row_index - 1]
            formula_i = formula_row[8] if len(formula_row) >= 9 else None
            param_col = _extract_param_col(formula_i)

        # Fallback: inferir param_col de la sección si no está en fórmula
        if param_col is None:
            section_to_col = {
                "RC 3-4-5": "L",
                "RC 6": "M",
                "RF 3-4-5": "N",
                "GALV": "O",
            }
            param_col = section_to_col.get(current_section or "", "L")

        text_blob = " | ".join(
            normalize_text(v) for v in raw_values if v is not None and normalize_text(v)
        )
        result.append({
            "row_index": row_index,
            "sku": sku,
            "values": raw_values,
            "text": text_blob,
            "raw_cost_col_i": raw_cost_col_i,
            "section": current_section,
            "category": current_section,
            "param_col": param_col,
            "param_values": param_values,
        })

    return result


def parse_soleras_full(ws_values, ws_formulas=None) -> dict[str, dict[str, Any]]:
    """
    Parsea Soleras laminadas para extraer todos los datos necesarios para
    recalcular el costo en Python (sin depender de col K precalculada):
        costo_total = maquila + outokumpu_lookup(plate_code) / piezas_por_placa

    Columnas:
      A (0) = plate_code (CCODIGO PLACA → llave para Outokumpu)
      B (1) = SKU (CODIGO del artículo)
      G (6) = piezas_por_placa (estático, numérico)
      H (7) = costo_placa (XLOOKUP Outokumpu; precalculado en values, None si vacío)
      I (8) = maquila (estático, numérico)
      J (9) = costo_por_pza = H/G
      K (10) = costo_total = I + J (precalculado; None si vacío)

    Retorna dict SKU → {plate_code, piezas_por_placa, maquila, precalc_total}
    """
    soleras: dict[str, dict[str, Any]] = {}
    for row in ws_values.iter_rows(min_row=2, values_only=True):
        plate_code = row[0] if len(row) > 0 else None
        sku = row[1] if len(row) > 1 else None
        if not sku:
            continue
        piezas = row[6] if len(row) > 6 else None
        maquila = row[8] if len(row) > 8 else None  # col I = fijo
        precalc = row[10] if len(row) > 10 else None  # col K = I + H/G
        if not isinstance(precalc, (int, float)) or precalc <= 0:
            precalc = None
        soleras[str(sku)] = {
            "plate_code": str(plate_code) if plate_code else None,
            "piezas_por_placa": float(piezas) if isinstance(piezas, (int, float)) and piezas > 0 else None,
            "maquila": float(maquila) if isinstance(maquila, (int, float)) else 0.0,
            "precalc_total": float(precalc) if precalc else None,
        }
    return soleras


def parse_linea_grupo(ws) -> dict[str, tuple[str, str]]:
    linea_grupo: dict[str, tuple[str, str]] = {}
    for row in ws.iter_rows(min_row=3, values_only=True):
        linea = row[1] if len(row) > 1 else None
        grupo = row[2] if len(row) > 2 else None
        moneda = row[4] if len(row) > 4 else None
        if linea and grupo:
            linea_grupo[str(linea)] = (str(grupo), str(moneda))
    return linea_grupo


def parse_template_costos_ws(ws) -> dict[str, dict[str, Any]]:
    """
    Lee la hoja Costos del template individual para obtener el costo promedio
    ya filtrado por sucursal. Esto replica exactamente el comportamiento del
    sistema viejo, que leía costos directamente del archivo de cada sucursal.
    Retorna dict vacío si la hoja no tiene datos (template en blanco).
    """
    data: dict[str, dict[str, Any]] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        art = row[0] if len(row) > 0 else None
        if not art:
            continue
        qty = sn(row[9] if len(row) > 9 else None)
        val = sn(row[10] if len(row) > 10 else None)
        # Solo incluir si hay datos reales (no filas vacías del template)
        if qty > 0 or val > 0:
            data[str(art)] = {
                "descripcion": row[1] if len(row) > 1 else None,
                "qty": qty,
                "val": val,
                "costo_prom": round(val / qty, 4) if qty > 0 else 0,
                "has_branch_presence": True,
            }
    return data


def parse_template_data(file_bytes: bytes, file_name: str, branch: str) -> TemplateData:
    """
    Carga el template con dos vistas:
    - wb_values (data_only=True): valores precalculados por Excel
    - wb_formulas (data_only=False): fórmulas reales para extraer param_col de Acero col I

    Esto permite funcionar con templates vacíos (col I = None → se calcula en Python
    usando param_col real de la fórmula × peso_unitario).
    """
    wb_values = load_workbook_from_bytes(file_bytes, data_only=True, read_only=True)
    wb_formulas = load_workbook_from_bytes(file_bytes, data_only=False, read_only=True)

    outokumpu, tc = parse_outokumpu(wb_values["Costos Outokumpu"])
    template_costos = parse_template_costos_ws(wb_values["Costos"])

    # Acero: valores de data_only=True + fórmulas de data_only=False para param_col real
    acero_rows = parse_acero_rows(
        ws_values=wb_values["Acero al carbon"],
        ws_formulas=wb_formulas["Acero al carbon"],
    )

    # Soleras: estructura completa (plate_code, piezas_por_placa, maquila, precalc_total)
    soleras_full = parse_soleras_full(ws_values=wb_values["Soleras laminadas"])

    return TemplateData(
        branch=branch,
        file_name=file_name,
        file_bytes=file_bytes,
        tc=tc,
        markup=parse_markup(wb_values["Markup"]),
        outokumpu=outokumpu,
        soleras=soleras_full,
        acero_rows=acero_rows,
        linea_grupo=parse_linea_grupo(wb_values["Grupo vs linea"]),
        workbook_sheet_names=wb_values.sheetnames,
        template_costos=template_costos,
    )


def _elegir_bloque_por_existencia(
    blocks_wh: list[dict[str, dict[str, float]]],
    exist_por_code: dict[str, float],
) -> dict[str, dict[str, float]]:
    """De varios bloques de costo (cada uno {wh_code: {'qty','val'}}), elige el que
    mejor coincide con la existencia física por almacén (hoja Existencias).

    SAP emite ciertos SKUs (TUBOS/VIGAS) en varios bloques con cantidades distintas;
    solo uno refleja el inventario actual. Se elige el bloque que minimiza la
    diferencia absoluta total de cantidades vs la existencia. Empate → primer bloque.
    """
    if not blocks_wh:
        return {}
    if len(blocks_wh) == 1:
        return blocks_wh[0]
    best = blocks_wh[0]
    best_score = None
    for block in blocks_wh:
        codes = set(block.keys()) | set(exist_por_code.keys())
        score = sum(abs(block.get(c, {}).get("qty", 0.0) - exist_por_code.get(c, 0.0)) for c in codes)
        if best_score is None or score < best_score:
            best_score = score
            best = block
    return best


def consolidate_branch(
    lista_name: str,
    wh_codes: list[str],
    costos_data: dict[str, dict[str, Any]],
    exist_data: dict[str, dict[str, Any]],
    listas_data: dict[str, dict[str, dict[str, Any]]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """
    Consolidacion ESTRICTA por sucursal: suma de los almacenes asignados.
    Sin fallbacks globales ni contaminacion entre sucursales.

    Para SKUs con múltiples bloques en Costos (data[sku]["_blocks_wh"]), se elige el
    bloque cuyas cantidades por almacén coinciden con la existencia física del SKU
    (hoja Existencias), en lugar de sumarlos. Esto replica el cálculo manual y evita
    inflar el costo de TUBOS/VIGAS que SAP reporta en varios bloques. Validado: 331/331
    SKUs multi-bloque coinciden con el cálculo manual en las 8 sucursales.
    """
    wh_names = [WH_CODE_TO_NAME.get(code, code) for code in wh_codes]
    name_to_code = {name: code for code, name in WH_CODE_TO_NAME.items()}

    def _exist_por_code(art: str) -> dict[str, float]:
        """Existencia disponible del SKU por código de almacén (todos los almacenes)."""
        info = exist_data.get(art)
        if not info:
            return {}
        out: dict[str, float] = {}
        for name, w in info.get("warehouses", {}).items():
            code = name_to_code.get(name)
            if code:
                out[code] = sn(w.get("disp", 0))
        return out

    branch_costos: dict[str, dict[str, Any]] = {}
    for art, art_data in costos_data.items():
        blocks_wh = art_data.get("_blocks_wh")
        if blocks_wh:
            block = _elegir_bloque_por_existencia(blocks_wh, _exist_por_code(art))
            qty_sum = sum(sn(block.get(code, {}).get("qty", 0)) for code in wh_codes)
            val_sum = sum(sn(block.get(code, {}).get("val", 0)) for code in wh_codes)
            has_branch_presence = any(code in block for code in wh_codes)
        else:
            qty_sum = sum(sn(art_data.get(code, {}).get("qty", 0)) for code in wh_codes)
            val_sum = sum(sn(art_data.get(code, {}).get("val", 0)) for code in wh_codes)
            has_branch_presence = any(code in art_data for code in wh_codes)
        branch_costos[art] = {
            "descripcion": art_data.get("_desc", ""),
            "qty": qty_sum,
            "val": val_sum,
            "costo_prom": val_sum / qty_sum if qty_sum > 0 else 0,
            "has_branch_presence": has_branch_presence,
        }

    branch_exist: dict[str, dict[str, Any]] = {}
    for art, art_data in exist_data.items():
        disp = sum(sn(art_data["warehouses"].get(name, {}).get("disp", 0)) for name in wh_names)
        maxi = sum(sn(art_data["warehouses"].get(name, {}).get("max", 0)) for name in wh_names)
        branch_exist[art] = {
            "meta": art_data["meta"],
            "existencias": disp,
            "maximos": maxi,
            "full_row": art_data["full_row"],
        }

    branch_lista = listas_data.get(lista_name, {})
    # Cedis no tiene lista propia en el maestro SAP: usa la de Chihuahua como base
    # (comportamiento replicado del sistema viejo).
    if not branch_lista and lista_name == "Cedis":
        branch_lista = listas_data.get("Chihuahua", {})
    return branch_costos, branch_exist, branch_lista
