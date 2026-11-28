HOST ?= 0.0.0.0
PORT ?= 8443
CERTS ?= certs
PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
PYTEST_ARGS ?=
DATASET = bengsoon/volve_daily_drilling_report
COMPILE = $(PY) -m piptools compile -q --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url

.PHONY: install install-build lock raw-data data baselines glossary run lint typecheck test scan

install:
	$(PY) -m pip install --require-hashes -r requirements.txt -r requirements-dev.txt

install-build:
	$(PY) -m pip install --require-hashes -r requirements.txt -r requirements-build.txt

lock:
	$(COMPILE) -o requirements.txt requirements.in
	$(COMPILE) -o requirements-dev.txt requirements-dev.in
	$(COMPILE) -o requirements-build.txt requirements-build.in

raw-data:
	$(PY) -m huggingface_hub.cli.hf download $(DATASET) --repo-type dataset --local-dir data/raw/volve_ddr

data:
	$(PY) -m pipeline.prepare

baselines:
	$(PY) -m pipeline.baseline_report

glossary:
	$(PY) -m pipeline.glossary

run:
	$(PY) -m uvicorn server.main:app --host $(HOST) --port $(PORT) \
		--ssl-keyfile $(CERTS)/key.pem --ssl-certfile $(CERTS)/cert.pem --workers 1

lint:
	$(PY) -m ruff check .

typecheck:
	$(PY) -m mypy

test:
	$(PY) -m pytest -q $(PYTEST_ARGS)

scan:
	$(PY) -m pip_audit -r requirements.txt
	$(PY) -m bandit -r server -ll
	gitleaks git -v
