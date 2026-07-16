"""
Test de paridad end-to-end: la capa de orquestación (api/orchestration.py) es un
pass-through PURO de la pipeline del núcleo.

Diseño:
- Busca fixtures en backend/tests/fixtures/ (master.xlsx + templates/*.xlsx).
  Si NO existen, el test hace `skip` con un mensaje claro (no falla el build).
- Si existen: ejecuta la orquestación del backend (`run_analyze` + `run_process`) y,
  por separado, la pipeline del núcleo invocada A MANO con los mismos inputs. Compara:
    * stats por sucursal     → idénticos
    * TXT de variaciones     → bytes idénticos
    * Lista / Costos (xlsx)  → idénticos salvo `docProps/core.xml`

Nota sobre xlsx: openpyxl estampa la fecha de creación/modificación en
`docProps/core.xml` con la hora actual, por lo que dos builds en instantes distintos
producen ese único miembro del zip diferente. Se excluye de la comparación; todo el
resto del contenido del libro debe ser byte-idéntico. El TXT sí es 100% determinista.

Para validar con datos de producción, coloca un maestro real y plantillas reales en
backend/tests/fixtures/ (ver tests/fixtures/README.md).
"""
from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from config.constants import ACERO_CARBON_CATEGORIES
from models.schemas import AceroManualInputs
from services.exporters import build_branch_artifacts
from services.normalizers import infer_branch_from_filename
from services.parser import parse_master_data, parse_template_data
from services.pricing import run_branch_pricing

from api import orchestration

FIXTURES = Path(__file__).parent / "fixtures"
FECHA = "2026-06-22"


def _load_fixtures():
    master = FIXTURES / "master.xlsx"
    tdir = FIXTURES / "templates"
    if not master.exists() or not tdir.exists():
        return None
    templates = sorted(p for p in tdir.glob("*.xls*"))
    if not templates:
        return None
    return master, templates


def _xlsx_members_sans_core(b: bytes) -> dict[str, bytes]:
    z = zipfile.ZipFile(BytesIO(b))
    return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


@pytest.mark.skipif(
    _load_fixtures() is None,
    reason="Sin fixtures en tests/fixtures/ (se requiere master.xlsx + templates/*.xlsx).",
)
def test_parity_orchestration_vs_core():
    master_path, template_paths = _load_fixtures()
    master_bytes = master_path.read_bytes()
    templates_bytes = {p.name: p.read_bytes() for p in template_paths}

    assignments = []
    for name in templates_bytes:
        branch = infer_branch_from_filename(name)
        if branch:
            assignments.append({"file_name": name, "branch": branch})
    assert assignments, "Ninguna plantilla de fixtures infirió sucursal."

    # analyze → categorias_usadas para construir manual_params válidos (fail-closed).
    analyze_resp, _ = orchestration.run_analyze(master_bytes, templates_bytes, assignments, FECHA)
    assert not analyze_resp["blocked"], analyze_resp.get("warehouse_validation")
    used_by_branch = {b["branch"]: set(b["categorias_usadas"]) for b in analyze_resp["branches"]}

    manual_params_raw = {}
    for branch, used in used_by_branch.items():
        if branch == "Cedis":
            continue
        manual_params_raw[branch] = {
            "mercado": {c: 0.0 for c in ACERO_CARBON_CATEGORIES},
            "reposicion": {c: (50.0 if c in used else 0.0) for c in ACERO_CARBON_CATEGORIES},
        }

    # SUJETO: orquestación del backend.
    proc_resp, file_bytes_map = orchestration.run_process(
        master_bytes, templates_bytes, assignments, manual_params_raw, FECHA
    )
    assert not proc_resp["blocked"], proc_resp.get("validation")

    # REFERENCIA: pipeline del núcleo, a mano, mismos inputs.
    fecha = orchestration.parse_fecha(FECHA)
    master_data = parse_master_data(master_bytes)
    manual_by_branch = {
        branch: AceroManualInputs(mercado=raw["mercado"], reposicion=raw["reposicion"])
        for branch, raw in manual_params_raw.items()
    }
    ref_by_branch = {}
    for a in assignments:
        name, branch = a["file_name"], a["branch"]
        td = parse_template_data(templates_bytes[name], name, branch)
        results, stats, warns, summary_rows, lookups, bc, be, bl = run_branch_pricing(
            master_data, td, manual_by_branch.get(branch)
        )
        art = build_branch_artifacts(
            branch, td, results, lookups, stats, summary_rows, bc, be, bl, warns, fecha,
            manual_by_branch.get(branch),
        )
        ref_by_branch[branch] = (stats, art)

    assert proc_resp["branches"], "process no produjo sucursales."

    for branch_out in proc_resp["branches"]:
        branch = branch_out["branch"]
        ref_stats, ref_art = ref_by_branch[branch]

        for k in ("total", "con_precio", "variaciones", "nuevos", "perdidos", "sin_stock", "sin_costo"):
            assert branch_out["stats"][k] == ref_stats.get(k), f"stat '{k}' difiere en {branch}"

        # TXT: bytes idénticos.
        assert file_bytes_map[ref_art.txt_name] == ref_art.txt_bytes, f"TXT difiere en {branch}"

        # Lista / Costos: idénticos salvo docProps/core.xml.
        assert _xlsx_members_sans_core(file_bytes_map[ref_art.lista_excel_name]) == \
            _xlsx_members_sans_core(ref_art.lista_excel_bytes), f"Lista xlsx difiere en {branch}"
        assert _xlsx_members_sans_core(file_bytes_map[ref_art.costos_excel_name]) == \
            _xlsx_members_sans_core(ref_art.costos_excel_bytes), f"Costos xlsx difiere en {branch}"
