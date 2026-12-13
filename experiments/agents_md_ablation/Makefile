PYTHON ?= uv run python3

.PHONY: architecture-check swarm-plan verify-change test consumer-test lint build demo freeze reproduce verify real schema

architecture-check:
	$(PYTHON) tools.py architecture-check

swarm-plan:
	$(PYTHON) tools.py swarm-plan

verify-change:
	$(PYTHON) tools.py verify-change

test:
	$(PYTHON) -m unittest discover -s product/tests -v

consumer-test:
	$(PYTHON) -m unittest discover -s product/tests -p 'test_business_invariants.py' -v

lint:
	uv run ruff check tools.py product

build:
	$(PYTHON) -m compileall -q tools.py product

demo:
	$(PYTHON) -m product.cli init --db out/rental.sqlite
	$(PYTHON) -m product.cli seed --db out/rental.sqlite
	$(PYTHON) -m product.cli quote --db out/rental.sqlite --product-id van-1 --starts-at 2026-12-14 --ends-at 2026-12-15 --policy-version v1

freeze:
	$(PYTHON) tests/agents_md_ablation/runner.py freeze

schema:
	$(PYTHON) tests/agents_md_ablation/generate_schemas.py

reproduce:
	$(PYTHON) tests/agents_md_ablation/runner.py reproduce

verify:
	$(PYTHON) tests/agents_md_ablation/runner.py verify

real:
	$(PYTHON) tests/agents_md_ablation/runner.py real
