#!/usr/bin/env python3
"""
Script de validacion: compara viejo vs nuevo por sucursal, SKU y hoja de costos.

Uso:
    python validate_vs_viejo.py \
        --master Costos_listas_costos.xlsx \
        --templates "Chihuahua:Costos_Chihuahua.xlsx" "Hermosillo:Costos_Hermosillo.xlsx" \
        --listas    "Chihuahua:Lista_Chihuahua.xlsx"  "Hermosillo:Lista_Hermosillo.xlsx" \
        --verbose
"""
from __future__ import annotations
import argparse, sys, os, io
from pathlib import Path
from datetime import datetime
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from services.parser import parse_master_data, parse_template_data
from services.pricing import run_branch_pricing
from services.exporters import build_branch_artifacts
from openpyxl import load_workbook


def sn(v) -> float:
    try:
        return float(v) if v is not None else 0.0
    except Exception:
        return 0.0


def sn_p(v):
    try:
        return round(float(str(v).replace(',', '').split()[0]), 2) if v and str(v).strip() not in ('', 'None') else None
    except Exception:
        return None


def load_old_detalle(path: str) -> dict:
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb['Detalle']
    d = {}
    for row in ws.iter_rows(min_row=3, values_only=True):
        if not row[0]:
            continue
        d[str(row[0])] = {
            'fuente': row[5], 'precio_nuevo': sn_p(row[10]),
            'costo_mxn': sn(row[6]), 'costo_usd': sn(row[7]),
        }
    wb.close()
    return d


def compare_lista(results, old_path) -> list:
    new_map = {r['sku']: r for r in results}
    old_map = load_old_detalle(old_path)
    diffs = []
    for sku in sorted(set(new_map) & set(old_map)):
        n = new_map[sku]
        o = old_map[sku]
        p_new = round(n['precio_nuevo'], 2) if n['precio_nuevo'] else None
        p_old = o['precio_nuevo']
        f_new = n.get('fuente')
        f_old = o.get('fuente')
        if f_new == 'Everhard' and f_old == 'Everhard':
            continue
        if p_new != p_old or f_new != f_old:
            diffs.append({
                'sku': sku, 'f_new': f_new, 'f_old': f_old,
                'p_new': p_new, 'p_old': p_old,
            })
    return diffs


def compare_costos_file(generated_wb, manual_path) -> dict:
    wb_man = load_workbook(manual_path, read_only=True, data_only=True)

    gen_s = sum(1 for r in generated_wb['Existencias'].iter_rows(min_row=2, values_only=True)
                if r[0] and len(r) > 45 and sn(r[45]) > 0)
    man_s = sum(1 for r in wb_man['Existencias'].iter_rows(min_row=2, values_only=True)
                if r[0] and len(r) > 45 and sn(r[45]) > 0)

    def read_acero(wb):
        return {str(r[0]).strip(): r for r in wb['Acero al carbon'].iter_rows(min_row=2, values_only=True)
                if r[0] and r[1]}

    ga, ma = read_acero(generated_wb), read_acero(wb_man)
    h_diffs = [(s, sn(ma[s][7]), sn(ga[s][7])) for s in set(ga) & set(ma)
               if sn(ma[s][7]) > 0 and abs(sn(ma[s][7]) - sn(ga[s][7])) > 0.01]
    i_diffs = [(s, sn(ma[s][8]), sn(ga[s][8])) for s in set(ga) & set(ma)
               if sn(ma[s][8]) > 0 and abs(sn(ma[s][8]) - sn(ga[s][8])) > 0.01]

    def read_costos(wb):
        return {str(r[0]): (sn(r[9]), sn(r[10])) for r in wb['Costos'].iter_rows(min_row=2, values_only=True) if r[0]}

    gc, mc = read_costos(generated_wb), read_costos(wb_man)
    c_diffs = [(s, mc[s], gc[s]) for s in set(gc) & set(mc)
               if abs(mc[s][0] - gc[s][0]) > 0.01 or abs(mc[s][1] - gc[s][1]) > 0.01]

    wb_man.close()
    return {
        'exist': {'gen': gen_s, 'man': man_s, 'ok': gen_s == man_s},
        'acero_h': {'diffs': h_diffs, 'ok': len(h_diffs) == 0},
        'acero_i': {'diffs': i_diffs, 'ok': len(i_diffs) == 0},
        'costos': {'diffs': c_diffs, 'ok': len(c_diffs) == 0},
    }


def icon(ok: bool) -> str:
    return '✓' if ok else '✗'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--master', required=True)
    parser.add_argument('--templates', nargs='+', metavar='BRANCH:PATH')
    parser.add_argument('--listas', nargs='+', metavar='BRANCH:PATH')
    parser.add_argument('--verbose', '-v', action='store_true')
    args = parser.parse_args()

    if not os.path.exists(args.master):
        print("ERROR: maestro no existe")
        sys.exit(1)

    print(f"Leyendo maestro: {args.master}")
    master_data = parse_master_data(open(args.master, 'rb').read())

    templates = {b: p for item in (args.templates or []) for b, p in [item.split(':', 1)]}
    listas = {b: p for item in (args.listas or []) for b, p in [item.split(':', 1)]}

    if not templates:
        print("ERROR: especifica --templates")
        sys.exit(1)

    fecha = datetime.now()
    total_lista_diffs = 0
    all_ok = True

    for branch in sorted(templates):
        tmpl_path = templates[branch]
        tmpl_bytes = open(tmpl_path, 'rb').read()
        tmpl = parse_template_data(tmpl_bytes, tmpl_path, branch)
        results, stats, warnings, sr, lookups, bc, be, bl = run_branch_pricing(
            master_data=master_data, template_data=tmpl, manual_params=None)

        print(f"\n{'='*60}")
        print(f"  {branch}")
        print(f"{'='*60}")
        print(f"  con_precio={stats['con_precio']}  sin_stock={stats['sin_stock']}  sin_costo={stats['sin_costo']}")

        branch_ok = True

        if branch in listas:
            lista_diffs = compare_lista(results, listas[branch])
            l_ok = len(lista_diffs) == 0
            print(f"  Lista precios    {icon(l_ok)}  ({len(lista_diffs)} diffs)")
            if args.verbose and lista_diffs:
                for d in lista_diffs:
                    print(f"    {d['sku']:<35} nuevo={d['p_new']} viejo={d['p_old']} f_n={d['f_new']} f_v={d['f_old']}")
            total_lista_diffs += len(lista_diffs)
            if not l_ok:
                branch_ok = False

        artifact = build_branch_artifacts(
            branch=branch, template_data=tmpl, results=results, lookups=lookups,
            stats=stats, summary_rows=sr, branch_costos=bc, branch_exist=be,
            branch_lista=bl, warnings=warnings, fecha=fecha)
        wb_gen = load_workbook(io.BytesIO(artifact.costos_excel_bytes), read_only=True, data_only=True)
        cr = compare_costos_file(wb_gen, tmpl_path)
        wb_gen.close()

        e_ok = cr['exist']['ok']
        h_ok = cr['acero_h']['ok']
        i_ok = cr['acero_i']['ok']
        c_ok = cr['costos']['ok']

        e_detail = "" if e_ok else f"  gen={cr['exist']['gen']} man={cr['exist']['man']}"
        h_detail = "" if h_ok else f"  {len(cr['acero_h']['diffs'])} diffs"
        i_detail = "" if i_ok else f"  {len(cr['acero_i']['diffs'])} diffs"
        c_detail = "" if c_ok else f"  {len(cr['costos']['diffs'])} diffs"

        print(f"  Existencias c45  {icon(e_ok)}{e_detail}")
        print(f"  Acero col H      {icon(h_ok)}{h_detail}")
        print(f"  Acero col I      {icon(i_ok)}{i_detail}")
        print(f"  Costos qty/val   {icon(c_ok)}{c_detail}")

        if args.verbose:
            for s, hm, hg in cr['acero_h']['diffs']:
                print(f"    H {s}: manual={hm:.4f} gen={hg:.4f}")
            for s, im, ig in cr['acero_i']['diffs']:
                print(f"    I {s}: manual={im:.4f} gen={ig:.4f}")
            for s, mc, gc in cr['costos']['diffs'][:5]:
                print(f"    C {s}: qty_m={mc[0]} qty_g={gc[0]}")

        if not (e_ok and h_ok and i_ok and c_ok):
            branch_ok = False
        if not branch_ok:
            all_ok = False

    resultado = "✓ TODAS CORRECTAS" if all_ok else "✗ HAY DIFERENCIAS"
    print(f"\n{'='*60}")
    print(f"  RESULTADO: {resultado} | diffs_lista={total_lista_diffs}")
    print(f"{'='*60}")


if __name__ == '__main__':
    main()
