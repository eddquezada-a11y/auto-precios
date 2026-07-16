from __future__ import annotations
from dataclasses import dataclass

APP_TITLE = "AUTO PRECIOS — Streamlit"
APP_DESCRIPTION = (
    "Procesa un archivo maestro SAP y una o varias plantillas de sucursal para "
    "generar listas de precios, respaldos de costos y TXT de variaciones SAP."
)

MASTER_REQUIRED_SHEETS = ["Listas", "Costos", "Existencias", "Almacenes"]
TEMPLATE_REQUIRED_SHEETS = [
    "Lista de precios",
    "Costos",
    "Markup",
    "Costos Outokumpu",
    "Soleras laminadas",
    "Acero al carbon",
    "Existencias",
    "Grupo vs linea",
]

# Filtrado estricto por almacen en todas las sucursales.
# GLOBAL_COST_BRANCHES deshabilitado intencionalmente: Chihuahua y Obregon Culiacan
# se tratan como cualquier otra sucursal (suma de sus almacenes asignados).
GLOBAL_COST_BRANCHES: set[str] = set()

CANONICAL_BRANCHES = [
    "Cedis",
    "Chihuahua",
    "Hermosillo",
    "Juarez",
    "Leon",
    "Monterrey",
    "Mexicali",
    "Obregon Culiacan",
]

LISTA_TO_SAP_NUM = {
    "Cedis": 18,
    "Chihuahua": 18,
    "Hermosillo": 19,
    "Juarez": 20,
    "Leon": 21,
    "Monterrey": 22,
    "Obregon Culiacan": 23,
    "Mexicali": 24,
}

# Codigo de almacen SAP -> nombre canonico de almacen (encabezado en hoja Existencias).
WH_CODE_TO_NAME = {
    "CHCDIS":  "Cedis",
    "CHMTZ":   "Chihuahua",
    "CHNNTE":  "Chihuahua Norte",
    "CHTIK":   "Tik",
    "HEHMO":   "Hermosillo",
    "JUCJU":   "Juarez",
    "LELEON":  "Leon",
    "MTYMTY":  "Monterrey",
    "MEMXL":   "Mexicali",
    "CUCLN":   "Culiacan",
    "OBCOB":   "Obregon",
}

# Almacenes validos por sucursal (fuente de verdad segun operacion).
# Se usa para validar (fail-closed) que los almacenes del maestro correspondan.
BRANCH_WAREHOUSE_CODES: dict[str, set[str]] = {
    "Cedis":            {"CHCDIS"},
    "Chihuahua":        {"CHCDIS", "CHMTZ", "CHNNTE", "CHTIK"},
    "Hermosillo":       {"HEHMO"},
    "Juarez":           {"JUCJU"},
    "Leon":             {"LELEON"},
    "Monterrey":        {"MTYMTY"},
    "Mexicali":         {"MEMXL"},
    "Obregon Culiacan": {"CUCLN", "OBCOB"},
}

MASTER_LIST_ALIASES = {
    "cedis": "Cedis",
    "lista de precios cedis lp": "Cedis",
    "chihuahua": "Chihuahua",
    "lista de precios chihuahua lp": "Chihuahua",
    "hermosillo": "Hermosillo",
    "lista de precios hermosillo lp": "Hermosillo",
    "juarez": "Juarez",
    "lista de precios juarez lp": "Juarez",
    "leon": "Leon",
    "lista de precios leon lp": "Leon",
    "monterrey": "Monterrey",
    "lista de precios monterrey lp": "Monterrey",
    "mexicali": "Mexicali",
    "lista de precios mexicali lp": "Mexicali",
    "obregon culiacan": "Obregon Culiacan",
    "obg cln": "Obregon Culiacan",
    "lista de precios obg cln lp": "Obregon Culiacan",
    "lista de precios obregon culiacan lp": "Obregon Culiacan",
}

BRANCH_FILENAME_HINTS = {
    "cedis": "Cedis",
    "chihuahua": "Chihuahua",
    "hermosillo": "Hermosillo",
    "juarez": "Juarez",
    "juarez ": "Juarez",
    "leon": "Leon",
    "monterrey": "Monterrey",
    "mexicali": "Mexicali",
    "obregon": "Obregon Culiacan",
    "culiacan": "Obregon Culiacan",
    "obregon culiacan": "Obregon Culiacan",
    "obg cln": "Obregon Culiacan",
}

ACERO_CARBON_CATEGORIES = ["RC 3-4-5", "RC 6", "RF 3-4-5", "GALV"]

# Mapeo de letra de columna de parametro (en fila 5 de Acero al carbon) -> categoria.
# La fuente de verdad del parametro a usar por fila es la FORMULA real de col I
# del template (que apunta a $L$5, $M$5, $N$5 o $O$5). Esto se lee en parser.py.
ACERO_PARAM_COL_TO_CATEGORY = {
    "L": "RC 3-4-5",
    "M": "RC 6",
    "N": "RF 3-4-5",
    "O": "GALV",
}
ACERO_CATEGORY_TO_PARAM_COL = {v: k for k, v in ACERO_PARAM_COL_TO_CATEGORY.items()}

# === POLITICA DE COSTO DE ACERO AL CARBON ===
#
# UNICA VERDAD DE NEGOCIO (alineada con sistema viejo `actualizacion_listas_precio.py`):
#
# El costo de pricing para Acero al carbon = col I de la plantilla manual =
#     costo_reposicion_herinox_kg_categoria * peso_unitario_sku
#
# Donde:
# - categoria de cada fila viene de la FORMULA real del template ($L$5/$M$5/$N$5/$O$5)
#   NO de heuristicas sobre descripcion/linea/sublinea.
# - "costo_reposicion_herinox_kg" es un INPUT obligatorio del usuario por sucursal,
#   4 valores (uno por categoria: L=RC345, M=RC6, N=RF345, O=GALV).
# - peso_unitario viene de la hoja Existencias del maestro.
#
# "Costo x kg mercado" se captura solo como REFERENCIA/AUDITORIA en el archivo
# Costos exportado (fila 5 col K del template). NO participa en el calculo de precio.
# Esta decision esta documentada asi en README.md.
ACERO_FINAL_COST_POLICY = "reposicion"

REASONABLE_TC_MIN = 10.0
REASONABLE_TC_MAX = 30.0

SAP_TXT_SUFFIX_CURRENCY = "MXP"

EXPORT_DATE_FORMAT = "%d-%m-%y"
DISPLAY_DATE_FORMAT = "%d/%m/%Y"


@dataclass(frozen=True)
class SheetColors:
    navy: str = "1B2A4A"
    steel: str = "2E75B6"
    yellow: str = "FFF2CC"
    green_light: str = "E2EFDA"
    gray_light: str = "F5F5F5"
    white: str = "FFFFFF"
    purple_light: str = "E8D5F5"
    teal_light: str = "D5F5E3"
    orange_light: str = "FCE4D6"
    dark_green: str = "14532D"


SHEET_COLORS = SheetColors()
