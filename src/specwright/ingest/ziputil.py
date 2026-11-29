"""Safe access to OOXML (DOCX/XLSX) containers: archive size/entry/ratio limits (PLAN §0A.8)."""

from __future__ import annotations

import io
import zipfile

MAX_ENTRIES = 1000
MAX_TOTAL_UNCOMPRESSED = 100 * 1024 * 1024
MAX_ENTRY_BYTES = 50 * 1024 * 1024
MAX_RATIO = 200  # uncompressed / compressed; zip bombs are far above this


class UnsafeArchiveError(ValueError):
    pass


def open_safe_zip(data: bytes, *, name: str = "<zip>") -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UnsafeArchiveError(f"{name}: not a valid zip container") from exc
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise UnsafeArchiveError(f"{name}: {len(infos)} entries exceeds limit {MAX_ENTRIES}")
    total = 0
    for i in infos:
        if i.filename.startswith(("/", "\\")) or ".." in i.filename.replace("\\", "/").split("/"):
            raise UnsafeArchiveError(f"{name}: unsafe entry path {i.filename!r}")
        if i.file_size > MAX_ENTRY_BYTES:
            raise UnsafeArchiveError(f"{name}: entry {i.filename!r} is {i.file_size} bytes")
        if i.compress_size and i.file_size / i.compress_size > MAX_RATIO:
            raise UnsafeArchiveError(
                f"{name}: entry {i.filename!r} has a suspicious compression ratio"
            )
        total += i.file_size
        if total > MAX_TOTAL_UNCOMPRESSED:
            raise UnsafeArchiveError(
                f"{name}: archive expands beyond {MAX_TOTAL_UNCOMPRESSED} bytes"
            )
    return zf


def read_entry(zf: zipfile.ZipFile, entry: str, limit: int = MAX_ENTRY_BYTES) -> bytes:
    """Read at most ``limit`` bytes: the declared size in the header can lie."""
    with zf.open(entry) as fh:
        data = fh.read(limit + 1)
    if len(data) > limit:
        raise UnsafeArchiveError(f"entry {entry!r} exceeds {limit} bytes when inflated")
    return data
