.PHONY: lint format typecheck test verify sync

# Keep uv's offline lock/cache writes inside the permitted worktree.
UV_CACHE_DIR ?= $(CURDIR)/bench/architecture_evolution/.verify/uv-cache
export UV_CACHE_DIR
TMPDIR := $(CURDIR)/bench/architecture_evolution/__pycache__/tmp
export TMPDIR

sync:
	uv sync

lint:
	uv run ruff check .

format:
	uv run ruff format .

typecheck:
	uv run ty check src

test:
	uv run pytest -q

# Full offline benchmark verification gate. The runner executes each check,
# prints its exact command, and writes the tree-pinned summary last.
verify:
	mkdir -p "$(TMPDIR)"
	uv run --no-sync python -m bench.architecture_evolution.tooling.verify
