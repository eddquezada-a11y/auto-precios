from __future__ import annotations

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile


def to_bytes_io(data: bytes) -> BytesIO:
    return BytesIO(data)


def make_zip_bytes(named_payloads: list[tuple[str, bytes]]) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED) as zf:
        for name, payload in named_payloads:
            zf.writestr(name, payload)
    buffer.seek(0)
    return buffer.getvalue()
