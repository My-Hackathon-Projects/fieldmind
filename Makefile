HOST ?= 0.0.0.0
PORT ?= 8443
CERTS ?= certs
PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

.PHONY: run lint test scan

run:
	uvicorn server.main:app --host $(HOST) --port $(PORT) \
		--ssl-keyfile $(CERTS)/key.pem --ssl-certfile $(CERTS)/cert.pem --workers 1

lint:
	$(PY) -m ruff check .

test:
	$(PY) -m pytest -q

scan:
	pip-audit
	bandit -r server -ll
	gitleaks detect --no-git -v
