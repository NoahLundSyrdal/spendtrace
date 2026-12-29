"""Open local JSONL streams without extracting archives to disk."""
from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

if sys.version_info >= (3, 14):
    from compression import zstd
else:
    from backports import zstd


def logical_path(path: Path) -> Path:
    return path.with_suffix("") if path.suffix == ".zst" else path


@contextmanager
def open_log(path: Path):
    if path.suffix != ".zst":
        with path.open(encoding="utf-8") as stream:
            yield stream
        return
    try:
        with zstd.open(path, "rt", encoding="utf-8") as stream:
            yield stream
    except (zstd.ZstdError, EOFError) as exc:
        raise ValueError(f"invalid or incomplete Zstandard log: {path}") from exc
