SHELL := /bin/bash
PY := .venv/bin/python
NODE_BIN := $(CURDIR)/.tools/node-v22.23.5-linux-x64/bin
export PATH := $(NODE_BIN):$(CURDIR)/.venv/bin:$(PATH)
.PHONY: bootstrap tools db api worker web test contracts contracts-roundtrip migrations-compat workload-tests requirements-check check ci web-ci compose down sandbox
bootstrap:
	python3 -m venv .venv
	$(PY) -m pip install -r requirements.lock
	./tools/install-local-tools.sh
	cd apps/web && npm ci
tools:
	./tools/install-local-tools.sh
sandbox:
	$(PY) -m infra.sandbox.build
db:
	@$(PY) -c 'import psycopg; psycopg.connect("postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe").close()' 2>/dev/null || ./tools/compose -f infra/compose.yaml up -d --wait postgres
	$(PY) -m services.api.seed
api:
	$(PY) -m uvicorn services.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
worker:
	$(PY) -m services.api.worker
web:
	cd apps/web && npm run dev -- --host 127.0.0.1
contracts:
	$(PY) tools/contracts.py --check --validate
contracts-roundtrip: contracts
	$(PY) contracts/checks/run.py --output .data/contract-checks/languages.json
migrations-compat:
	$(PY) contracts/checks/migrations.py --output .data/contract-checks/migrations.json
workload-tests:
	$(PY) -m pytest -q infra/gpu/test_text_load.py
requirements-check:
	$(PY) tests/verification/requirements/current_matrix.py --check
	$(PY) -m pytest -q tests/verification/requirements/test_current_matrix.py
test:
	$(PY) -m pytest -q
check: contracts test
	cd apps/web && npm run build && npm test -- --run
ci: check contracts-roundtrip migrations-compat workload-tests
web-ci: check migrations-compat workload-tests
compose:
	./tools/compose -f infra/compose.yaml --profile durable up -d --build
down:
	./tools/compose -f infra/compose.yaml --profile durable down

# Isolated clone/development workflow; these do not use make db's shared stack.
CPU_NAME ?= local
.PHONY: cpu-bootstrap cpu-init cpu-build cpu-decoder-build cpu-broker cpu-up cpu-health cpu-down
cpu-bootstrap:
	python3.12 tools/cpu_dev.py bootstrap
cpu-init:
	$(PY) tools/cpu_dev.py init --name $(CPU_NAME)
cpu-build:
	$(PY) tools/cpu_dev.py build --name $(CPU_NAME)
cpu-up:
	$(PY) tools/cpu_dev.py up --name $(CPU_NAME)
cpu-health:
	$(PY) tools/cpu_dev.py health --name $(CPU_NAME)
cpu-down:
	$(PY) tools/cpu_dev.py down --name $(CPU_NAME)
cpu-decoder-build:
	$(PY) tools/cpu_dev.py decoder-build --name $(CPU_NAME)
cpu-broker:
	$(PY) tools/cpu_dev.py broker --name $(CPU_NAME)
