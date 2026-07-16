from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from config.constants import BRANCH_FILENAME_HINTS, MASTER_LIST_ALIASES


def round_half_up(value, ndigits: int = 0):
    """Redondea media al alza alejándose de cero, como Excel ROUND.
    round_half_up(0.5) == 1, round_half_up(-0.5) == -1.
    Si ndigits=0 retorna int; de lo contrario float."""
    if value is None:
        return 0 if ndigits == 0 else 0.0
    quant = Decimal('1') if ndigits == 0 else Decimal('1').scaleb(-ndigits)
    result = Decimal(str(value)).quantize(quant, rounding=ROUND_HALF_UP)
    return int(result) if ndigits == 0 else float(result)


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return re.sub(r"\s+", " ", text)


def normalize_key(value: Any) -> str:
    text = normalize_text(value)
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("/", " ").replace("-", " ")
    text = re.sub(r"[^A-Za-z0-9 ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def normalize_branch_name(value: Any) -> str | None:
    key = normalize_key(value)
    if not key:
        return None
    if key in MASTER_LIST_ALIASES:
        return MASTER_LIST_ALIASES[key]
    for hint, canonical in BRANCH_FILENAME_HINTS.items():
        if hint in key:
            return canonical
    return None


def normalize_master_list_name(value: Any) -> str | None:
    return normalize_branch_name(value)


def infer_branch_from_filename(file_name: str) -> str | None:
    name = normalize_key(file_name.replace(".xlsx", "").replace(".xlsm", ""))
    if not name:
        return None
    if "plantilla" in name:
        name = name.replace("plantilla", "").strip()
    return normalize_branch_name(name)


def normalize_currency(value: Any) -> str:
    text = normalize_text(value).upper()
    if text == "MXN":
        return "MXP"
    return text or ""
