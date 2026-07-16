"""
Verificación de integridad del núcleo.

Confirma que backend/{config,models,services,utils} son una copia VERBATIM de los
originales del repo (comparando hashes SHA-256 de cada .py). Debe reportar 0 diferencias.

Se hace skip automáticamente cuando los originales del repo no están disponibles
(p.ej. dentro del contenedor Docker, donde solo se copia backend/).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]  # backend/
REPO_ROOT = BACKEND.parent                      # raíz del repo (puede no existir en Docker)
CORE_DIRS = ["config", "models", "services", "utils"]


def _py_hashes(base: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for d in CORE_DIRS:
        root = base / d
        for f in sorted(root.rglob("*.py")):
            if "__pycache__" in f.parts:
                continue
            rel = f.relative_to(base).as_posix()
            out[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


@pytest.mark.skipif(
    not all((REPO_ROOT / d).exists() for d in CORE_DIRS),
    reason="Originales del repo no disponibles (p.ej. en Docker): no se compara integridad.",
)
def test_core_is_verbatim_copy():
    backend_hashes = _py_hashes(BACKEND)
    repo_hashes = _py_hashes(REPO_ROOT)

    missing = sorted(set(repo_hashes) - set(backend_hashes))
    extra = sorted(set(backend_hashes) - set(repo_hashes))
    differ = sorted(k for k in repo_hashes if k in backend_hashes and repo_hashes[k] != backend_hashes[k])

    assert not missing, f"Faltan en backend/: {missing}"
    assert not extra, f"Sobran en backend/ (no están en el original): {extra}"
    assert not differ, f"Difieren del original: {differ}"
