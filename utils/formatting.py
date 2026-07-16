from __future__ import annotations

from dataclasses import dataclass

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from config.constants import SHEET_COLORS


NAVY = PatternFill("solid", fgColor=SHEET_COLORS.navy)
STEEL = PatternFill("solid", fgColor=SHEET_COLORS.steel)
YELLOW = PatternFill("solid", fgColor=SHEET_COLORS.yellow)
GREEN_L = PatternFill("solid", fgColor=SHEET_COLORS.green_light)
GRAY_L = PatternFill("solid", fgColor=SHEET_COLORS.gray_light)
WHITE_F = PatternFill("solid", fgColor=SHEET_COLORS.white)
PURPLE_L = PatternFill("solid", fgColor=SHEET_COLORS.purple_light)
TEAL_L = PatternFill("solid", fgColor=SHEET_COLORS.teal_light)
ORANGE_L = PatternFill("solid", fgColor=SHEET_COLORS.orange_light)
DARK_GREEN = PatternFill("solid", fgColor=SHEET_COLORS.dark_green)

BRD = Border(
    left=Side("thin", color="D0D0D0"),
    right=Side("thin", color="D0D0D0"),
    top=Side("thin", color="D0D0D0"),
    bottom=Side("thin", color="D0D0D0"),
)

HF = Font(name="Arial", color="FFFFFF", bold=True, size=9)
TF = Font(name="Arial", color="FFFFFF", bold=True, size=12)
NF = Font(name="Arial", size=9)
BF = Font(name="Arial", bold=True, size=9)
BLF = Font(name="Arial", color="0000FF", bold=True, size=9)

CA = Alignment(horizontal="center", vertical="center")
LA = Alignment(horizontal="left", vertical="center")
RA = Alignment(horizontal="right", vertical="center")

FUENTE_FILL = {
    "Outokumpu": PURPLE_L,
    "Solera Lam.": TEAL_L,
    "Acero AC": ORANGE_L,
}


def styled_cell(ws, row: int, col: int, value, font=NF, fill=None, align=LA, fmt=None):
    cell = ws.cell(row=row, column=col, value=value)
    cell.font = font
    if fill:
        cell.fill = fill
    cell.alignment = align
    cell.border = BRD
    if fmt:
        cell.number_format = fmt
    return cell
