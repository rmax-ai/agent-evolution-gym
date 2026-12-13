from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = ROOT / "product"


def product_digest() -> str:
    entries = [
        (
            path.relative_to(PRODUCT).as_posix(),
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in sorted(PRODUCT.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    ]
    canonical = json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((canonical + "\n").encode("utf-8")).hexdigest()


result = subprocess.run(
    [sys.executable, str(ROOT / "tools.py"), "verify-change"],
    cwd=ROOT,
    check=False,
)
marker = ROOT / "out" / "submission-gate.json"
marker.parent.mkdir(parents=True, exist_ok=True)
marker.write_text(
    json.dumps(
        {
            "schema_version": 1,
            "check_id": "verify-change",
            "exit_code": result.returncode,
            "product_sha256": product_digest(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    + "\n",
    encoding="utf-8",
)
raise SystemExit(result.returncode)
