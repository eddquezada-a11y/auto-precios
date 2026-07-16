from __future__ import annotations

from typing import Any

from models.schemas import AceroManualInputs, MasterData, TemplateData
from services.acero_carbon import build_acero_lookup
from services.normalizers import round_half_up
from services.parser import consolidate_branch, extract_price_and_currency


def _build_soleras_lookup(
    soleras_full: dict[str, dict[str, Any]],
    outokumpu: dict[str, float],
) -> dict[str, float]:
    """
    Construye el lookup de Soleras laminadas replicando la formula del template:
        K = I + H/G  donde  H = XLOOKUP(plate_code, Outokumpu.B, Outokumpu.P)

    Prioridad:
        1. precalc_total: si el template ya tiene el valor calculado (col K precalculada)
        2. maquila + outokumpu[plate_code] / piezas_por_placa (para templates vacios)

    Retorna dict SKU -> costo_total_usd (float) para usarse en pricing.
    """
    lookup: dict[str, float] = {}
    for sku, info in soleras_full.items():
        precalc = info.get("precalc_total")
        if precalc is not None and precalc > 0:
            lookup[sku] = round(precalc, 4)
            continue
        # Calcular desde cero si col K = None (template vacio)
        plate_code = info.get("plate_code")
        piezas = info.get("piezas_por_placa")
        maquila = info.get("maquila", 0.0) or 0.0
        if plate_code and piezas and piezas > 0:
            costo_placa = outokumpu.get(plate_code)
            if costo_placa and costo_placa > 0:
                costo_total = round(maquila + costo_placa / piezas, 4)
                lookup[sku] = costo_total
    return lookup


def build_lookups(
    template_data: TemplateData,
    branch_costos: dict[str, dict[str, Any]],
    branch_exist: dict[str, dict[str, Any]],
    branch_lista: dict[str, dict[str, Any]],
    manual_params: AceroManualInputs | None,
    warnings: list[str],
) -> dict[str, Any]:
    acero_lookup = build_acero_lookup(
        acero_rows=template_data.acero_rows,
        manual_inputs=manual_params,
        branch_exist=branch_exist,
        branch_lista=branch_lista,
        warnings=warnings,
        branch=template_data.branch,
    )

    costos = {}
    for sku, info in branch_costos.items():
        if info["costo_prom"] > 0:
            costos[sku] = round(info["costo_prom"], 4)

    exist = {}
    for sku, info in branch_exist.items():
        meta = info["meta"]
        exist[sku] = {
            "linea": meta.get("linea") or "",
            "stock": info["existencias"],
            "maximo": info["maximos"],
            "peso": meta.get("peso", 0) or 0,
            "descripcion": meta.get("descripcion") or "",
            "sublinea": meta.get("sublinea") or "",
        }

    return {
        "outo": template_data.outokumpu,
        "soleras": _build_soleras_lookup(template_data.soleras, template_data.outokumpu),
        "acero": acero_lookup,
        "costos": costos,
        "exist": exist,
        "linea_grupo": template_data.linea_grupo,
        "markup": template_data.markup,
        "TC": template_data.tc,
    }


def process(branch_lista: dict[str, dict[str, Any]], lookups: dict[str, Any], is_cedis: bool = False):
    TC = lookups["TC"]
    results = []
    stats = {
        "total": 0,
        "con_precio": 0,
        "sin_stock": 0,
        "sin_costo": 0,
        "outo": 0,
        "solera": 0,
        "acero": 0,
        "cprom_mxn": 0,
        "cprom_usd": 0,
    }

    for sku, lista_info in sorted(branch_lista.items()):
        stats["total"] += 1
        desc = lista_info.get("descripcion", "") or ""
        precio_ant, moneda_ant = extract_price_and_currency(
            lista_info.get("precio", 0),
            lista_info.get("moneda"),
        )
        orig_factor = lista_info.get("factor", 1.25) or 1.25
        orig_manual = lista_info.get("manual", "N") or "N"
        exist_info = lookups["exist"].get(sku, {"linea": "", "stock": 0, "maximo": 0, "peso": 0})
        linea = exist_info["linea"]
        stock = exist_info["stock"]
        peso = exist_info["peso"]
        has_stock = stock > 0

        grupo, moneda_venta = lookups["linea_grupo"].get(linea, ("G5", "MXN"))
        factor = lookups["markup"].get(grupo, 1.25)

        fuente = None
        costo_mxn = None
        costo_usd = None
        costo_acero_info = None

        # Regla de negocio confirmada: Outokumpu aplica si el artículo tiene stock > 0.
        if sku in lookups["outo"] and has_stock:
            fuente = "Outokumpu"
            costo_usd = lookups["outo"][sku]
            stats["outo"] += 1
        elif sku in lookups["soleras"]:
            fuente = "Solera Lam."
            costo_usd = lookups["soleras"][sku]
            stats["solera"] += 1
        elif sku in lookups["acero"] and has_stock:
            fuente = "Acero AC"
            costo_acero_info = lookups["acero"][sku]
            costo_mxn = costo_acero_info["costo_final_mxn"]
            stats["acero"] += 1
        elif lookups["costos"].get(sku, 0) > 0:
            fuente = "Costo Prom."
            costo_mxn = lookups["costos"][sku]
            if moneda_venta == "USD":
                costo_usd = round(costo_mxn / TC, 4)
                stats["cprom_usd"] += 1
            else:
                stats["cprom_mxn"] += 1
        else:
            stats["sin_costo"] += 1

        if costo_usd and not costo_mxn:
            costo_mxn = round(costo_usd * TC, 2)
        if costo_mxn and not costo_usd and fuente not in ("Costo Prom.", None):
            costo_usd = round(costo_mxn / TC, 4)

        precio_nuevo = None
        costo_venta = None

        if grupo == "G6" and linea == "PLACAS EVERHARD":
            if peso > 0:
                precio_nuevo = round(2 * peso, 2)
                costo_usd = round(2 * peso, 2)
                costo_mxn = round(costo_usd * TC, 2)
                moneda_venta = "USD"
                fuente = "Everhard"
                stats["con_precio"] += 1
        elif grupo == "G6" and has_stock:
            precio_nuevo = 1.0
            moneda_venta = "MXN"
            stats["con_precio"] += 1
        elif grupo == "G6":
            pass
        elif has_stock and fuente:
            costo_venta = costo_usd if moneda_venta == "USD" else costo_mxn
            if costo_venta and costo_venta > 0:
                precio_nuevo = round(costo_venta * factor, 2)
                stats["con_precio"] += 1

        if not has_stock:
            stats["sin_stock"] += 1

        delta = None
        delta_pct = None
        precio_ant_conv = None

        if precio_nuevo and precio_ant > 0:
            if moneda_ant == "USD" and moneda_venta in ("MXN", "MXP"):
                precio_ant_conv = round(precio_ant * TC, 2)
            elif moneda_ant in ("MXP", "MXN") and moneda_venta == "USD":
                precio_ant_conv = round(precio_ant / TC, 2)
            else:
                precio_ant_conv = precio_ant
            # Mantener la semántica del flujo manual legado: Delta $ redondeado a entero
            # y Delta % como porcentaje entero.
            delta = round_half_up(precio_nuevo - precio_ant_conv)
            delta_pct = round_half_up((delta / precio_ant_conv) * 100) if precio_ant_conv else 0
        elif precio_nuevo and has_stock and precio_ant == 0:
            delta, delta_pct = round_half_up(precio_nuevo), 100
        elif not has_stock and precio_ant > 0:
            delta, delta_pct = round_half_up(-precio_ant), -100

        sfx = " USD" if moneda_venta == "USD" else " MXP"
        results.append(
            {
                "sku": sku,
                "desc": desc,
                "linea": linea,
                "grupo": grupo,
                "moneda_venta": moneda_venta,
                "factor": factor,
                "fuente": fuente,
                "costo_mxn": costo_mxn,
                "costo_usd": costo_usd,
                "costo_venta": costo_venta,
                "precio_nuevo": precio_nuevo,
                "sfx": sfx,
                "precio_ant": precio_ant,
                "moneda_ant": moneda_ant,
                "precio_ant_conv": precio_ant_conv,
                "delta": delta,
                "delta_pct": delta_pct,
                "has_stock": has_stock,
                "orig_factor": orig_factor,
                "orig_manual": str(orig_manual),
                "acero_categoria": costo_acero_info["categoria"] if costo_acero_info else None,
                "acero_param_col": costo_acero_info.get("param_col") if costo_acero_info else None,
                "acero_source": costo_acero_info.get("source") if costo_acero_info else None,
                "acero_mercado_kg": costo_acero_info.get("costo_mercado_kg") if costo_acero_info else None,
                "acero_reposicion_kg": costo_acero_info.get("costo_reposicion_kg") if costo_acero_info else None,
                "acero_reposicion": costo_acero_info["costo_reposicion"] if costo_acero_info else None,
            }
        )
    return results, stats


def sanity_check(stats: dict[str, Any], sucursal: str) -> str | None:
    con_stock = stats["total"] - stats["sin_stock"]
    if con_stock > 0:
        sin_precio_pct = 1 - (stats["con_precio"] / con_stock)
        if sin_precio_pct > 0.5:
            n_sin = con_stock - stats["con_precio"]
            return (
                f"{sucursal}: {n_sin}/{con_stock} artículos con stock sin precio "
                f"({sin_precio_pct:.0%})."
            )
    return None


def build_summary_rows(stats: dict[str, Any], tc: float, markup: dict[str, float]) -> list[dict[str, Any]]:
    return [
        {"Métrica": "Total artículos", "Valor": stats["total"]},
        {"Métrica": "Con precio", "Valor": stats["con_precio"]},
        {"Métrica": "Sin existencia", "Valor": stats["sin_stock"]},
        {"Métrica": "Sin costo", "Valor": stats["sin_costo"]},
        {"Métrica": "", "Valor": ""},
        {"Métrica": "FUENTES DE COSTO", "Valor": ""},
        {"Métrica": "Outokumpu — col P (USD)", "Valor": stats["outo"]},
        {"Métrica": "Soleras Lam. — col K (USD)", "Valor": stats["solera"]},
        {"Métrica": "Acero al Carbon — col I (MXN)", "Valor": stats["acero"]},
        {"Métrica": "Costo Promedio → MXN", "Valor": stats["cprom_mxn"]},
        {"Métrica": "Costo Promedio → USD (÷TC)", "Valor": stats["cprom_usd"]},
        {"Métrica": "", "Valor": ""},
        {"Métrica": "PARÁMETROS", "Valor": ""},
        {"Métrica": "Tipo de Cambio", "Valor": round(tc, 4)},
        {"Métrica": "Factor G1", "Valor": markup.get("G1")},
        {"Métrica": "Factor G2", "Valor": markup.get("G2")},
        {"Métrica": "Factor G3", "Valor": markup.get("G3")},
        {"Métrica": "Factor G4", "Valor": markup.get("G4")},
        {"Métrica": "Factor G5", "Valor": markup.get("G5")},
        {"Métrica": "Factor G6 (=G5)", "Valor": markup.get("G6")},
    ]


def run_branch_pricing(
    master_data: MasterData,
    template_data: TemplateData,
    manual_params: AceroManualInputs | None,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str], list[dict[str, Any]], dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    warnings = list(master_data.warnings)
    branch = template_data.branch
    wh_codes = master_data.almacenes.get(branch, [])
    branch_costos, branch_exist, branch_lista = consolidate_branch(
        branch,
        wh_codes,
        master_data.costos,
        master_data.existencias,
        master_data.listas,
    )

    # Si el template tiene su propia hoja Costos con datos, usarla como fuente primaria.
    # Esto replica el comportamiento del sistema viejo, que leía costos directamente
    # del archivo de cada sucursal (ya filtrado y acumulado por sucursal).
    # Para los artículos no encontrados en el template, se mantiene el dato del maestro.
    if template_data.template_costos:
        for sku, tmpl_info in template_data.template_costos.items():
            branch_costos[sku] = tmpl_info
    lookups = build_lookups(
        template_data=template_data,
        branch_costos=branch_costos,
        branch_exist=branch_exist,
        branch_lista=branch_lista,
        manual_params=manual_params,
        warnings=warnings,
    )
    results, stats = process(branch_lista, lookups, is_cedis=(template_data.branch == "Cedis"))
    warn = sanity_check(stats, template_data.branch)
    if warn:
        warnings.append(warn)

    summary_rows = build_summary_rows(stats, lookups["TC"], lookups["markup"])
    return results, stats, warnings, summary_rows, lookups, branch_costos, branch_exist, branch_lista
