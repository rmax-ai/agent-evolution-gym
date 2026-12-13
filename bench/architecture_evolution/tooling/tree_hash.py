"""Stable tree hashing shared by the verifier and the acceptance gate."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def tree_sha256(root: Path) -> str:
    root = root.resolve()
    digest = hashlib.sha256()
    entries: list[tuple[str, Path]] = []
    for directory, dirnames, filenames in os.walk(root):
        current = Path(directory)
        relative_directory = current.relative_to(root)
        if relative_directory == Path(".verify"):
            dirnames[:] = []
            continue
        dirnames[:] = sorted(name for name in dirnames if name != "__pycache__")
        for name in filenames:
            path = current / name
            if name.endswith(".pyc") or not path.is_file():
                continue
            entries.append((path.relative_to(root).as_posix(), path))
    for relative, path in sorted(entries):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 16), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()
