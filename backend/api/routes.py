"""
Los 4 endpoints de AUTO PRECIOS.

Todos los endpoints de proceso son `def` (no `async def`): el parsing/pricing con
openpyxl es CPU-bound, así FastAPI los corre en el threadpool y no bloquea el event loop.
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from config.constants import CANONICAL_BRANCHES  # noqa: F401 (referencia documental)
from services.normalizers import infer_branch_from_filename
from services.validators import validate_master_workbook, validate_template_workbook

from . import orchestration, params_store, sessions
from .dto import AnalyzeRequest, ProcessRequest, SaveAceroParamsRequest

router = APIRouter()


# ── Endpoint 1 ───────────────────────────────────────────────────────────────
@router.post("/sessions")
def create_session(master: UploadFile = File(...), templates: List[UploadFile] = File(default=[])):
    """Carga maestro + plantillas, valida estructura y crea la sesión."""
    master_bytes = master.file.read()
    sheet_names, master_messages = validate_master_workbook(master_bytes, master.filename)
    master_valid = not any(m.level == "error" for m in master_messages)

    templates_bytes: dict[str, bytes] = {}
    templates_out = []
    for item in templates:
        file_bytes = item.file.read()
        templates_bytes[item.filename] = file_bytes
        tmpl_sheets, tmpl_messages = validate_template_workbook(file_bytes, item.filename)
        valid = not any(m.level == "error" for m in tmpl_messages)
        templates_out.append(
            {
                "file_name": item.filename,
                "valid": valid,
                "detected_branch": infer_branch_from_filename(item.filename),
                "messages": orchestration.serialize_messages(tmpl_messages),
                "sheet_names": tmpl_sheets,
            }
        )

    session_id = sessions.create_session(master_bytes, templates_bytes)

    return {
        "session_id": session_id,
        "master": {
            "file_name": master.filename,
            "valid": master_valid,
            "messages": orchestration.serialize_messages(master_messages),
            "sheet_names": sheet_names,
        },
        "templates": templates_out,
    }


# ── Endpoint 2 ───────────────────────────────────────────────────────────────
@router.post("/sessions/{session_id}/analyze")
def analyze(session_id: str, body: AnalyzeRequest):
    session = sessions.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Sesión no encontrada o expirada.")

    assignments = [a.model_dump() for a in body.assignments]
    response, cache = orchestration.run_analyze(
        master_bytes=session["master_bytes"],
        templates_bytes_by_name=session["templates"],
        assignments=assignments,
        fecha_str=body.fecha,
    )
    if cache is not None:
        sessions.set_parsed_cache(session_id, cache)
    return response


# ── Endpoint 3 ───────────────────────────────────────────────────────────────
@router.post("/sessions/{session_id}/process")
def process(session_id: str, body: ProcessRequest):
    session = sessions.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Sesión no encontrada o expirada.")

    assignments = [a.model_dump() for a in body.assignments]
    manual_params_raw = {
        branch: {"mercado": mp.mercado, "reposicion": mp.reposicion}
        for branch, mp in body.manual_params.items()
    }

    response, file_bytes_map = orchestration.run_process(
        master_bytes=session["master_bytes"],
        templates_bytes_by_name=session["templates"],
        assignments=assignments,
        manual_params_raw=manual_params_raw,
        fecha_str=body.fecha,
        cache=session.get("parsed"),
    )
    if file_bytes_map:
        sessions.set_artifacts(session_id, file_bytes_map)
    return response


# ── Endpoint 4 ───────────────────────────────────────────────────────────────
_MEDIA_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".zip": "application/zip",
    ".txt": "text/plain; charset=utf-8",
}


@router.get("/sessions/{session_id}/download")
def download(session_id: str, file: str):
    """Sirve SOLO nombres de archivo conocidos de la sesión (nunca rutas del filesystem)."""
    payload = sessions.get_artifact(session_id, file)
    if payload is None:
        raise HTTPException(status_code=404, detail="Archivo no encontrado en la sesión.")

    media_type = "application/octet-stream"
    for suffix, mt in _MEDIA_TYPES.items():
        if file.endswith(suffix):
            media_type = mt
            break

    from io import BytesIO

    return StreamingResponse(
        BytesIO(payload),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{file}"'},
    )


# ── Parámetros manuales persistidos (Mejora #1) ──────────────────────────────
# Aditivos: no tocan los 4 endpoints anteriores ni el cálculo de precios.
@router.get("/acero-params")
def get_acero_params():
    """Devuelve los parámetros manuales guardados: {"updated_at": ...|null, "params": {...}}."""
    return params_store.load_params()


@router.put("/acero-params")
def put_acero_params(body: SaveAceroParamsRequest):
    """Guarda los parámetros manuales y devuelve el objeto persistido (con updated_at)."""
    return params_store.save_params(body.params)
