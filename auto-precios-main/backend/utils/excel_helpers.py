from __future__ import annotations

from copy import copy
from io import BytesIO

import openpyxl
from openpyxl import Workbook


def load_workbook_from_bytes(data: bytes, data_only: bool = True, read_only: bool = False):
    return openpyxl.load_workbook(BytesIO(data), data_only=data_only, read_only=read_only)


def workbook_to_bytes(wb: Workbook) -> bytes:
    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()


def copy_sheet_fast(src_ws, dst_wb: Workbook, name: str):
    """
    Copia solo encabezados (fila 1) + dimensiones de columna + propiedades de hoja.
    NO copia filas de datos — usar cuando los datos se van a poblar inmediatamente
    después (ej. Existencias). 10-100x más rápido que copy_sheet en hojas grandes.
    """
    ws = dst_wb.create_sheet(name)
    # Copiar solo fila 1 (encabezados) con estilos
    for c in range(1, src_ws.max_column + 1):
        src_cell = src_ws.cell(1, c)
        dst_cell = ws.cell(1, c)
        dst_cell.value = src_cell.value
        if src_cell.has_style:
            dst_cell.font = copy(src_cell.font)
            dst_cell.fill = copy(src_cell.fill)
            dst_cell.alignment = copy(src_cell.alignment)
            dst_cell.number_format = src_cell.number_format
            dst_cell.border = copy(src_cell.border)
    if 1 in src_ws.row_dimensions:
        ws.row_dimensions[1].height = src_ws.row_dimensions[1].height
    for col_letter, dim in src_ws.column_dimensions.items():
        ws.column_dimensions[col_letter].width = dim.width
    if src_ws.freeze_panes:
        ws.freeze_panes = src_ws.freeze_panes
    if getattr(src_ws.sheet_properties, "tabColor", None):
        ws.sheet_properties.tabColor = copy(src_ws.sheet_properties.tabColor)
    return ws


def copy_sheet(src_ws, dst_wb: Workbook, name: str):
    ws = dst_wb.create_sheet(name)
    for r in range(1, src_ws.max_row + 1):
        for c in range(1, src_ws.max_column + 1):
            src_cell = src_ws.cell(r, c)
            dst_cell = ws.cell(r, c)
            dst_cell.value = src_cell.value
            if src_cell.has_style:
                dst_cell.font = copy(src_cell.font)
                dst_cell.fill = copy(src_cell.fill)
                dst_cell.alignment = copy(src_cell.alignment)
                dst_cell.number_format = src_cell.number_format
                dst_cell.border = copy(src_cell.border)
                dst_cell.protection = copy(src_cell.protection)
        if r in src_ws.row_dimensions:
            ws.row_dimensions[r].height = src_ws.row_dimensions[r].height

    for col_letter, dim in src_ws.column_dimensions.items():
        ws.column_dimensions[col_letter].width = dim.width

    for merged in src_ws.merged_cells.ranges:
        ws.merge_cells(str(merged))

    if src_ws.freeze_panes:
        ws.freeze_panes = src_ws.freeze_panes
    if src_ws.auto_filter and src_ws.auto_filter.ref:
        ws.auto_filter.ref = src_ws.auto_filter.ref
    if getattr(src_ws.sheet_properties, 'tabColor', None):
        ws.sheet_properties.tabColor = copy(src_ws.sheet_properties.tabColor)
    return ws
