from __future__ import annotations

import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPOSITORY / "tests" / "agents_md_ablation"))

from schema import write_schemas  # noqa: E402

if __name__ == "__main__":
    write_schemas(Path(__file__).resolve().parents[2])
