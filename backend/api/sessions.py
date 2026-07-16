"""
Store de sesiones en memoria.

Guarda los bytes subidos (maestro + plantillas) y los artefactos generados, por
session_id. Limpieza perezosa por TTL al acceder.

IMPORTANTE: el backend DEBE correr con un solo worker (`uvicorn ... --workers 1`).
Este store vive en el proceso; con múltiples workers cada uno tendría su propio dict
y las sesiones no serían consistentes. Ver Dockerfile / docker-compose.
"""
from __future__ import annotations

import threading
import time
import uuid
from typing import Any

# TTL de una sesión: 2 horas. Uso interno con pocos usuarios.
SESSION_TTL_SECONDS = 2 * 60 * 60

_LOCK = threading.Lock()
_SESSIONS: dict[str, dict[str, Any]] = {}


def _now() -> float:
    return time.time()


def _evict_expired() -> None:
    """Limpieza perezosa: elimina sesiones con más de SESSION_TTL_SECONDS."""
    cutoff = _now() - SESSION_TTL_SECONDS
    expired = [sid for sid, s in _SESSIONS.items() if s.get("created_at", 0) < cutoff]
    for sid in expired:
        _SESSIONS.pop(sid, None)


def create_session(master_bytes: bytes, templates: dict[str, bytes]) -> str:
    """Crea una sesión nueva con los bytes del maestro y de cada plantilla por nombre."""
    session_id = str(uuid.uuid4())
    with _LOCK:
        _evict_expired()
        _SESSIONS[session_id] = {
            "created_at": _now(),
            "master_bytes": master_bytes,
            "templates": dict(templates),
            "parsed": None,          # cache opcional de analyze (master_data + template_data)
            "artifacts": {},         # nombre_archivo -> bytes
        }
    return session_id


def get_session(session_id: str) -> dict[str, Any] | None:
    with _LOCK:
        _evict_expired()
        return _SESSIONS.get(session_id)


def set_parsed_cache(session_id: str, cache: Any) -> None:
    with _LOCK:
        session = _SESSIONS.get(session_id)
        if session is not None:
            session["parsed"] = cache


def set_artifacts(session_id: str, file_bytes_map: dict[str, bytes]) -> None:
    with _LOCK:
        session = _SESSIONS.get(session_id)
        if session is not None:
            session["artifacts"] = dict(file_bytes_map)


def get_artifact(session_id: str, file_name: str) -> bytes | None:
    with _LOCK:
        _evict_expired()
        session = _SESSIONS.get(session_id)
        if session is None:
            return None
        return session.get("artifacts", {}).get(file_name)
