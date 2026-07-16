from __future__ import annotations

from datetime import datetime
from typing import Any

import openpyxl
import pandas as pd
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from config.constants import EXPORT_DATE_FORMAT, LISTA_TO_SAP_NUM
from models.schemas import AceroManualInputs, BranchArtifacts, TemplateData
from utils.excel_helpers import copy_sheet, copy_sheet_fast, load_workbook_from_bytes, workbook_to_bytes
from utils.formatting import (
    BF,
    BLF,
    CA,
    DARK_GREEN,
    FUENTE_FILL,
    GRAY_L,
    GREEN_L,
    HF,
    LA,
    NAVY,
    NF,
    RA,
    STEEL,
    TF,
    WHITE_F,
    YELLOW,
    styled_cell,
)
from utils.io_helpers import make_zip_bytes


ACERO_CATEGORY_COLUMN_MAP = {
    "RC 3-4-5": 12,  # L
    "RC 6": 13,      # M
    "RF 3-4-5": 14,  # N
    "GALV": 15,      # O
}


def _set_calc_mode(wb: Workbook) -> None:
    wb.calculation.calcMode = "auto"
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    wb.calculation.calcOnSave = True


def _populate_template_like_existencias(ws, branch_exist: dict[str, dict[str, Any]]) -> None:
    """
    Pobla la hoja Existencias usando ws.append(). Ademas de escribir full_row
    (datos del maestro con columnas 0-42), calcula y escribe las columnas
    especiales 44-45 del template:
      - col 44: Maximos de la sucursal (suma de maximos de sus almacenes)
      - col 45: Existencias de la sucursal (suma de disponibles de sus almacenes)
    Estas columnas son las que el sistema viejo leia para determinar stock.
    """
    for _, info in branch_exist.items():
        row = list(info.get("full_row", []))
        # Asegurar que la fila tenga al menos 46 elementos (cols 0-45)
        while len(row) < 46:
            row.append(None)
        row[44] = info.get("maximos", 0) or 0
        row[45] = info.get("existencias", 0) or 0
        ws.append(row)



def _inject_manual_params_into_acero(ws, manual_params: AceroManualInputs | None, branch: str) -> None:
    if manual_params is None or branch == "Cedis":
        return
    for category, col_idx in ACERO_CATEGORY_COLUMN_MAP.items():
        mercado = manual_params.mercado.get(category)
        reposicion = manual_params.reposicion.get(category)
        if mercado is not None:
            ws.cell(row=4, column=col_idx).value = float(mercado)
        if reposicion is not None:
            ws.cell(row=5, column=col_idx).value = float(reposicion)


def _populate_soleras(ws, outokumpu: dict[str, float]) -> None:
    """
    Bug fix: la hoja "Soleras laminadas" se copia con fórmulas (data_only=False),
    pero openpyxl no las ejecuta. Calculamos en Python los valores que normalmente
    calcularía Excel y los escribimos directamente en las celdas.

    Columnas (1-indexed en openpyxl):
      1=CCODIGO PLACA, 7=PZAS POR PLACA, 8=COSTO X PLACA,
      9=COSTO MAQUILA, 10=COSTO X PZA, 11=COSTO TOTAL
    """
    for row_idx in range(2, ws.max_row + 1):
        ccodigo = ws.cell(row_idx, 1).value
        if not ccodigo:
            continue
        pzas = ws.cell(row_idx, 7).value
        maquila = ws.cell(row_idx, 9).value
        costo_placa = outokumpu.get(str(ccodigo).strip())
        if costo_placa and isinstance(pzas, (int, float)) and pzas > 0:
            costo_pza = round(costo_placa / pzas, 6)
            costo_total = round(costo_pza + (float(maquila) if isinstance(maquila, (int, float)) else 0.0), 6)
            ws.cell(row_idx, 8).value = round(costo_placa, 6)
            ws.cell(row_idx, 10).value = costo_pza
            ws.cell(row_idx, 11).value = costo_total


def _populate_acero(
    ws,
    branch_exist: dict[str, dict[str, Any]],
    branch_costos: dict[str, dict[str, Any]],
    acero_lookup: dict[str, dict[str, Any]] | None,
) -> None:
    """
    Pobla columnas de datos en la hoja "Acero al carbon".

    Columnas (1-indexed en openpyxl):
      3=UDM, 4=Existencia, 5=Peso unitario, 6=Peso total,
      7=Costo inventario, 8=Costo x kg, 9=Costo reposicion

    Regla validada contra el sistema viejo:
      - col D (4) = qty_acumulada de Costos (NO existencias del maestro).
        El manual usa qty_acum para calcular D, F y H. Usar branch_exist.existencias
        da diferente cuando qty_acum != existencias_sucursal (ej. Monterrey LAMAC1400410).
      - col F (6) = col D * col E = qty_acum * peso_unitario
      - col G (7) = val_acumulado de Costos
      - col H (8) = col G / col F = val_acum / (qty_acum * peso) = costo_por_kg
      - col I (9) = costo_repos del lookup de Acero al carbon
    """
    SKIP_VALUES = {None, "", "código", "codigo", "Código"}

    for row_idx in range(2, ws.max_row + 1):
        sku_raw = ws.cell(row_idx, 1).value
        if sku_raw is None:
            continue
        sku = str(sku_raw).strip()
        if sku.lower() in SKIP_VALUES or len(sku) < 4:
            continue

        exist_info = branch_exist.get(sku, {})
        meta = exist_info.get("meta", {})
        costo_info = branch_costos.get(sku, {})
        acero_info = (acero_lookup or {}).get(sku, {})

        um = meta.get("um")
        peso_unit = meta.get("peso") or 0.0
        # col D = qty_acumulada de Costos (replica comportamiento del manual)
        qty_acum = costo_info.get("qty", 0.0)
        # col F = D * E = qty_acum * peso_unitario
        peso_total = round(float(peso_unit) * float(qty_acum), 4) if peso_unit and qty_acum else 0.0
        costo_inv = costo_info.get("val", 0.0)
        costo_repos = acero_info.get("costo_final_mxn") or None

        if um:
            ws.cell(row_idx, 3).value = um
        if qty_acum:
            ws.cell(row_idx, 4).value = qty_acum          # col D = Existencia = qty_acum
        if peso_unit:
            ws.cell(row_idx, 5).value = peso_unit          # col E = Peso unitario
        if peso_total:
            ws.cell(row_idx, 6).value = peso_total         # col F = Peso total
        if costo_inv:
            ws.cell(row_idx, 7).value = round(costo_inv, 2)  # col G = Costo inventario
        # col H = G / F = val_acum / (qty_acum * peso) = costo por kg
        if costo_inv and peso_total:
            ws.cell(row_idx, 8).value = round(costo_inv / peso_total, 6)
        if costo_repos:
            ws.cell(row_idx, 9).value = round(costo_repos, 4)  # col I = Costo reposicion



def generate_branch_excel(
    lista_name: str,
    branch_costos: dict[str, dict[str, Any]],
    branch_exist: dict[str, dict[str, Any]],
    branch_lista: dict[str, dict[str, Any]],
    template_data: TemplateData,
    fecha: datetime,
    manual_params: AceroManualInputs | None = None,
    acero_lookup: dict[str, dict[str, Any]] | None = None,
    template_wb=None,
) -> bytes:
    wb = openpyxl.Workbook()
    _set_calc_mode(wb)
    ws = wb.active
    ws.title = "Lista de precios"
    ws.append(
        [
            "Número de artículo",
            "Descripción del artículo",
            "Lista de precios base",
            "Factor",
            "Precio base",
            "Precio",
            "Manual",
            "Unidad de medida de inventario",
            "Unidad de determinación de precios",
            None,
            None,
            None,
            None,
            "Fecha",
            fecha,
        ]
    )

    for art, info in sorted(branch_lista.items()):
        precio_base = info["precio_base"]
        precio = info["precio"]
        moneda = info.get("moneda") or ""
        precio_base_str = f"{precio_base:,.2f} {moneda}".strip() if precio_base else None
        precio_str = f"{precio:,.2f} {moneda}".strip() if precio else None
        ws.append(
            [
                art,
                info["descripcion"],
                info["lista_base"],
                info["factor"],
                precio_base_str,
                precio_str,
                info["manual"],
                "Manual",
                "Manual",
            ]
        )

    ws2 = wb.create_sheet("Costos")
    ws2.append(
        [
            "Número de artículo",
            "Descripción",
            "Fecha del sistema",
            "Fecha de contabilización",
            "Documento",
            "Almacén",
            "Cantidad",
            "Costos",
            "Valor trans.",
            "Cantidad acumulada",
            "Valor acumulado",
            None,
            "Fecha",
            fecha,
        ]
    )
    for art, info in sorted(branch_costos.items()):
        if info["qty"] > 0 or info["val"] > 0 or info.get("has_branch_presence"):
            ws2.append([art, info["descripcion"], None, None, None, None, None, 0, 0, info["qty"], info["val"]])

    if template_wb is None:
        template_wb = load_workbook_from_bytes(template_data.file_bytes, data_only=False)
    copy_sheet(template_wb["Markup"], wb, "Markup")
    copy_sheet(template_wb["Costos Outokumpu"], wb, "Costos Outokumpu")
    ws_soleras = copy_sheet(template_wb["Soleras laminadas"], wb, "Soleras laminadas")
    _populate_soleras(ws_soleras, template_data.outokumpu)

    ws_acero = copy_sheet(template_wb["Acero al carbon"], wb, "Acero al carbon")
    _inject_manual_params_into_acero(ws_acero, manual_params, lista_name)
    _populate_acero(ws_acero, branch_exist, branch_costos, acero_lookup)

    ws_exist = copy_sheet_fast(template_wb["Existencias"], wb, "Existencias")
    _populate_template_like_existencias(ws_exist, branch_exist)

    copy_sheet(template_wb["Grupo vs linea"], wb, "Grupo vs linea")
    return workbook_to_bytes(wb)


def generate_lista_excel(results, tc: float, markup: dict[str, float], sucursal: str, fecha: str) -> Workbook:
    wb = Workbook()
    _set_calc_mode(wb)

    ws = wb.active
    ws.title = "Lista SAP"
    ws.sheet_properties.tabColor = "1B2A4A"
    sap_headers = [
        "Número de artículo",
        "Descripción del artículo",
        "Lista de precios base",
        "Factor",
        "Precio base",
        "Precio",
        "Manual",
        "Precio base",
        "Precio",
        "Manual",
        "Unidad de medida de inventario",
        "Unidad de determinación de precios",
    ]
    sap_widths = [22, 45, 16, 8, 16, 16, 8, 16, 16, 8, 16, 16]

    for c in range(1, 13):
        ws.cell(row=1, column=c).fill = NAVY
    ws["A1"].value = f"Lista de Precio {sucursal} — {fecha} — TC: {tc:.4f}"
    ws["A1"].font = TF
    ws.row_dimensions[1].height = 30

    for idx, (header, width) in enumerate(zip(sap_headers, sap_widths), start=1):
        styled_cell(ws, 2, idx, header, HF, STEEL, CA)
        ws.column_dimensions[get_column_letter(idx)].width = width

    for idx, res in enumerate(results):
        row = 3 + idx

        # Calcular valores de precio primero
        if res["linea"] == "PLACAS EVERHARD" and res["precio_nuevo"]:
            p5 = f"{res['precio_nuevo']:,.2f} USD"
            p6 = f"{res['precio_nuevo']:,.2f} USD"
            f4 = res["factor"]; m7 = "Y"
            highlight = "everhard_price"
        elif res["linea"] == "PLACAS EVERHARD":
            p5 = 0; p6 = 0; f4 = res["factor"]; m7 = "Y"; highlight = None
        elif res["grupo"] == "G6" and res["has_stock"]:
            p5 = "1.00 MXP"; p6 = "1.00 MXP"
            f4 = markup.get("G5", 1.35); m7 = "Y"; highlight = None
        elif res["grupo"] == "G6":
            p5 = 0; p6 = 0; f4 = markup.get("G5", 1.35); m7 = "Y"; highlight = None
        elif res["precio_nuevo"] and res["has_stock"]:
            p5 = f"{res['costo_venta']:,.2f}{res['sfx']}"
            p6 = f"{res['precio_nuevo']:,.2f}{res['sfx']}"
            f4 = res["factor"]; m7 = "Y"; highlight = "price"
        else:
            p5 = 0; p6 = 0; f4 = res["factor"]; m7 = "Y"; highlight = None

        ws.append([res["sku"], res["desc"], "Precio Base", f4, p5, p6, m7, 0, 0, "N", "Manual", "Manual"])

        # Aplicar estilos solo donde es necesario
        if highlight == "price":
            ws.cell(row, 5).fill = YELLOW; ws.cell(row, 5).font = BF
            ws.cell(row, 6).fill = YELLOW; ws.cell(row, 6).font = BLF
            ws.cell(row, 7).fill = GREEN_L; ws.cell(row, 7).font = BF
        elif highlight == "everhard_price":
            ws.cell(row, 5).fill = YELLOW; ws.cell(row, 5).font = BF
            ws.cell(row, 6).fill = YELLOW; ws.cell(row, 6).font = BLF
            ws.cell(row, 7).fill = GREEN_L; ws.cell(row, 7).font = BF

    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:L{2 + len(results)}"

    ws2 = wb.create_sheet("Detalle")
    ws2.sheet_properties.tabColor = "2E75B6"
    detail_headers = [
        "Código",
        "Descripción",
        "Línea",
        "Grupo",
        "Moneda",
        "Fuente Costo",
        "Costo MXN",
        "Costo USD",
        "Factor",
        "Precio Anterior",
        "Precio Nuevo",
        "Dif. en Mon. Venta",
        "Delta $",
        "Delta %",
    ]
    detail_widths = [22, 40, 28, 8, 8, 14, 14, 14, 8, 18, 18, 16, 12, 10]
    for c in range(1, len(detail_headers) + 1):
        ws2.cell(row=1, column=c).fill = NAVY
    ws2["A1"].value = f"Detalle — {sucursal} — {fecha} — TC: {tc:.4f}"
    ws2["A1"].font = TF
    ws2.row_dimensions[1].height = 30
    for idx, (header, width) in enumerate(zip(detail_headers, detail_widths), start=1):
        styled_cell(ws2, 2, idx, header, HF, STEEL, CA)
        ws2.column_dimensions[get_column_letter(idx)].width = width

    FONT_GREEN = openpyxl.styles.Font(name="Arial", size=9, color="006100")
    FONT_RED   = openpyxl.styles.Font(name="Arial", size=9, color="C00000")

    for idx, res in enumerate(results):
        row = 3 + idx
        fuente_fill = FUENTE_FILL.get(res["fuente"])

        precio_ant_str = f"{res['precio_ant']:,.2f} {res['moneda_ant']}" if res["precio_ant"] > 0 else ""
        if res["precio_nuevo"] and res["has_stock"]:
            sfx2 = "USD" if res["moneda_venta"] == "USD" else "MXP"
            precio_nuevo_str = f"{res['precio_nuevo']:,.2f} {sfx2}"
        else:
            precio_nuevo_str = ""

        if res["precio_nuevo"] and res["precio_ant_conv"]:
            diff = round(res["precio_nuevo"] - res["precio_ant_conv"], 2)
            diff_str = f"{diff:,.2f} {'USD' if res['moneda_venta'] == 'USD' else 'MXP'}"
        else:
            diff = None
            diff_str = ""

        ws2.append([
            res["sku"],
            res["desc"],
            res["linea"],
            res["grupo"],
            res["moneda_venta"],
            res["fuente"] or "",
            round(res["costo_mxn"], 2) if res["costo_mxn"] else "",
            round(res["costo_usd"], 2) if res["costo_usd"] else "",
            res["factor"],
            precio_ant_str,
            precio_nuevo_str,
            diff_str,
            res["delta"] if res["delta"] is not None else "",
            (res["delta_pct"] / 100 if res["delta_pct"] else 0) if res["delta"] is not None else "",
        ])

        # Estilos selectivos — solo lo que realmente varía por fila
        if fuente_fill:
            ws2.cell(row, 6).fill = fuente_fill
        if precio_nuevo_str:
            ws2.cell(row, 11).fill = YELLOW
            ws2.cell(row, 11).font = BLF
        if diff is not None:
            f_color = FONT_GREEN if diff >= 0 else FONT_RED
            ws2.cell(row, 12).font = f_color
        if res["delta"] is not None:
            f_color = FONT_GREEN if res["delta"] >= 0 else FONT_RED
            ws2.cell(row, 13).font = f_color
            ws2.cell(row, 13).number_format = "#,##0"
            ws2.cell(row, 14).font = f_color
            ws2.cell(row, 14).number_format = "0%"

    ws2.freeze_panes = "A3"
    ws2.auto_filter.ref = f"A2:N{2 + len(results)}"

    ws3 = wb.create_sheet("Resumen")
    ws3.sheet_properties.tabColor = "22C55E"
    ws3["A1"].value = "RESUMEN"
    ws3["A1"].font = TF
    for c in range(1, 4):
        ws3.cell(row=1, column=c).fill = DARK_GREEN
    ws3.column_dimensions["A"].width = 40
    ws3.column_dimensions["B"].width = 15
    return wb


def fill_summary_sheet(wb: Workbook, summary_rows: list[dict[str, Any]]) -> None:
    ws = wb["Resumen"]
    for idx, row in enumerate(summary_rows, start=3):
        ws.cell(row=idx, column=1, value=row["Métrica"]).font = BF
        ws.cell(row=idx, column=2, value=row["Valor"]).font = NF
        ws.cell(row=idx, column=2).alignment = CA


def _col5(valor: Any) -> Any:
    """Columna 5 del TXT de variaciones.

    Si está vacío ("" / None / NaN) se reemplaza por ".000001".
    Si hay algún valor, se deja tal cual (no se agrega nada).
    """
    if valor is None or (isinstance(valor, float) and pd.isna(valor)) or str(valor).strip() == "":
        return ".000001"
    return valor


def generate_txt(results: list[dict[str, Any]], lookups: dict[str, Any], num_lista: int) -> tuple[bytes, int, int, int]:
    txt_lines: list[str] = []
    n_var = n_lost = n_new = 0
    for res in results:
        codigo = res["sku"]
        factor = res["factor"]
        if res["grupo"] == "G6":
            factor = lookups["markup"].get("G5", 1.35)
        moneda = "USD" if res["moneda_venta"] == "USD" else "MXP"

        if not res["has_stock"] and res["precio_ant"] > 0:
            valor_col_5 = _col5(res.get("precio_nuevo", ""))
            txt_lines.append(f'{num_lista}\t{codigo}\t"-2"\t"{factor}"\t"{valor_col_5}"\t"{moneda}"\t""\t"MXP"\t""\t"MXP"')
            n_lost += 1
        elif res["precio_nuevo"] and res["has_stock"] and res["precio_ant"] == 0:
            valor_col_5 = _col5(res["precio_nuevo"])
            txt_lines.append(f'{num_lista}\t{codigo}\t"-2"\t"{factor}"\t"{valor_col_5}"\t"{moneda}"\t""\t"MXP"\t""\t"MXP"')
            n_new += 1
        elif res["delta"] and res["delta"] != 0:
            valor_col_5 = _col5(res["precio_nuevo"])
            txt_lines.append(f'{num_lista}\t{codigo}\t"-2"\t"{factor}"\t"{valor_col_5}"\t"{moneda}"\t""\t"MXP"\t""\t"MXP"')
            n_var += 1
    content = "\r\n".join(txt_lines)
    return content.encode("utf-8"), n_var, n_lost, n_new


def build_branch_artifacts(
    branch: str,
    template_data: TemplateData,
    results: list[dict[str, Any]],
    lookups: dict[str, Any],
    stats: dict[str, Any],
    summary_rows: list[dict[str, Any]],
    branch_costos: dict[str, dict[str, Any]],
    branch_exist: dict[str, dict[str, Any]],
    branch_lista: dict[str, dict[str, Any]],
    warnings: list[str],
    fecha: datetime,
    manual_params: AceroManualInputs | None = None,
) -> BranchArtifacts:
    fecha_str = fecha.strftime(EXPORT_DATE_FORMAT)

    wb_lista = generate_lista_excel(results, lookups["TC"], lookups["markup"], branch, fecha_str)
    fill_summary_sheet(wb_lista, summary_rows)
    lista_bytes = workbook_to_bytes(wb_lista)

    _tmpl_wb = load_workbook_from_bytes(template_data.file_bytes, data_only=False)
    costos_bytes = generate_branch_excel(
        lista_name=branch,
        branch_costos=branch_costos,
        branch_exist=branch_exist,
        branch_lista=branch_lista,
        template_data=template_data,
        fecha=fecha,
        manual_params=manual_params,
        acero_lookup=lookups.get("acero"),
        template_wb=_tmpl_wb,
    )

    num_lista = LISTA_TO_SAP_NUM.get(branch, 0)
    txt_bytes, n_var, n_lost, n_new = generate_txt(results, lookups, num_lista)
    if num_lista == 0:
        warnings.append(f"{branch}: sin número de lista SAP.")
    stats.update({"variaciones": n_var, "nuevos": n_new, "perdidos": n_lost, "num_lista_sap": num_lista})

    return BranchArtifacts(
        branch=branch,
        lista_excel_name=f"Lista_{branch}_{fecha_str}.xlsx",
        lista_excel_bytes=lista_bytes,
        costos_excel_name=f"Costos_{branch}_{fecha_str}.xlsx",
        costos_excel_bytes=costos_bytes,
        txt_name=f"Variaciones_{branch}_{fecha_str}.txt",
        txt_bytes=txt_bytes,
        stats=stats,
        warnings=warnings,
        summary_rows=summary_rows,
        results=results,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Salidas globales adicionales (aditivas, no modifican nada existente).
# ─────────────────────────────────────────────────────────────────────────────

def build_global_txt(artifacts: list[BranchArtifacts], fecha: datetime) -> tuple[str, bytes]:
    """
    Concatenacion pura de los TXT individuales por sucursal que ya genera la app.
    No recalcula, no cambia el criterio de inclusion. Solo une.
    """
    fecha_str = fecha.strftime(EXPORT_DATE_FORMAT)
    name = f"Variaciones_GLOBAL_{fecha_str}.txt"
    parts = [a.txt_bytes for a in artifacts if a.txt_bytes and a.branch != "Cedis"]
    payload = b"\r\n".join(parts)
    return name, payload


def build_global_variaciones_excel(artifacts: list[BranchArtifacts], fecha: datetime) -> tuple[str, bytes]:
    """
    Excel global que consolida las variaciones de listas de todas las sucursales.
    Filtro de visualizacion: solo registros cuyo Delta % NO sea -100, NO sea 0,
    y NO sea vacio/nulo. No modifica como se calcula delta ni delta_pct.
    """
    fecha_str = fecha.strftime(EXPORT_DATE_FORMAT)
    name = f"Variaciones_Listas_GLOBAL_{fecha_str}.xlsx"

    wb = openpyxl.Workbook()
    _set_calc_mode(wb)
    ws = wb.active
    ws.title = "Variaciones"
    ws.sheet_properties.tabColor = "2E75B6"

    headers = [
        "Sucursal",
        "Número de lista SAP",
        "Código",
        "Descripción",
        "Línea",
        "Grupo",
        "Moneda",
        "Fuente Costo",
        "Costo MXN",
        "Costo USD",
        "Factor",
        "Precio Anterior",
        "Precio Nuevo",
        "Delta $",
        "Delta %",
    ]
    widths = [20, 18, 22, 40, 28, 8, 8, 14, 14, 14, 8, 18, 18, 12, 10]

    for c in range(1, len(headers) + 1):
        ws.cell(row=1, column=c).fill = NAVY
    ws["A1"].value = f"Variaciones GLOBAL — {fecha_str}"
    ws["A1"].font = TF
    ws.row_dimensions[1].height = 30

    for idx, (header, width) in enumerate(zip(headers, widths), start=1):
        styled_cell(ws, 2, idx, header, HF, STEEL, CA)
        ws.column_dimensions[get_column_letter(idx)].width = width

    FONT_GREEN = openpyxl.styles.Font(name="Arial", size=9, color="006100")
    FONT_RED = openpyxl.styles.Font(name="Arial", size=9, color="C00000")

    data_rows = 0
    for art in artifacts:
        branch = art.branch
        num_lista = art.stats.get("num_lista_sap")
        for res in art.results:
            dp = res.get("delta_pct")
            # Filtro obligatorio: NO -100, NO 0, NO vacio/nulo
            if dp is None or dp == 0 or dp == -100:
                continue

            fuente_fill = FUENTE_FILL.get(res.get("fuente"))

            precio_ant = res.get("precio_ant")
            moneda_ant = res.get("moneda_ant") or ""
            precio_ant_str = f"{precio_ant:,.2f} {moneda_ant}".strip() if precio_ant and precio_ant > 0 else ""

            precio_nuevo = res.get("precio_nuevo")
            has_stock = res.get("has_stock")
            if precio_nuevo and has_stock:
                sfx2 = "USD" if res.get("moneda_venta") == "USD" else "MXP"
                precio_nuevo_str = f"{precio_nuevo:,.2f} {sfx2}"
            else:
                precio_nuevo_str = ""

            delta_val = res.get("delta")

            ws.append([
                branch,
                num_lista,
                res.get("sku"),
                res.get("desc"),
                res.get("linea"),
                res.get("grupo"),
                res.get("moneda_venta"),
                res.get("fuente") or "",
                round(res["costo_mxn"], 2) if res.get("costo_mxn") else "",
                round(res["costo_usd"], 2) if res.get("costo_usd") else "",
                res.get("factor"),
                precio_ant_str,
                precio_nuevo_str,
                delta_val if delta_val is not None else "",
                (dp / 100),
            ])
            r = ws.max_row
            data_rows += 1

            if fuente_fill:
                ws.cell(r, 8).fill = fuente_fill
            if precio_nuevo_str:
                ws.cell(r, 13).fill = YELLOW
                ws.cell(r, 13).font = BLF
            if delta_val is not None:
                f_color = FONT_GREEN if delta_val >= 0 else FONT_RED
                ws.cell(r, 14).font = f_color
                ws.cell(r, 14).number_format = "#,##0"
                ws.cell(r, 15).font = f_color
                ws.cell(r, 15).number_format = "0%"

    ws.freeze_panes = "A3"
    if data_rows > 0:
        ws.auto_filter.ref = f"A2:O{2 + data_rows}"
    else:
        ws.auto_filter.ref = "A2:O2"

    return name, workbook_to_bytes(wb)


def build_zip_for_artifacts(artifacts: list[BranchArtifacts], fecha: datetime) -> tuple[str, bytes]:
    payloads: list[tuple[str, bytes]] = []
    for item in artifacts:
        payloads.extend(
            [
                (item.lista_excel_name, item.lista_excel_bytes),
                (item.costos_excel_name, item.costos_excel_bytes),
                (item.txt_name, item.txt_bytes),
            ]
        )

    # Salidas globales adicionales — aditivas, no afectan los archivos por sucursal.
    if artifacts:
        global_txt_name, global_txt_bytes = build_global_txt(artifacts, fecha)
        global_xlsx_name, global_xlsx_bytes = build_global_variaciones_excel(artifacts, fecha)
        payloads.append((global_txt_name, global_txt_bytes))
        payloads.append((global_xlsx_name, global_xlsx_bytes))

    zip_name = f"Listas_precios_{fecha.strftime(EXPORT_DATE_FORMAT)}.zip"
    return zip_name, make_zip_bytes(payloads)
