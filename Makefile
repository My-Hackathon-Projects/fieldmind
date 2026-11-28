HOST ?= 0.0.0.0
PORT ?= 8443
CERTS ?= certs

.PHONY: run scan

run:
	uvicorn server.main:app --host $(HOST) --port $(PORT) \
		--ssl-keyfile $(CERTS)/key.pem --ssl-certfile $(CERTS)/cert.pem --workers 1

scan:
	pip-audit
	bandit -r server -ll
	gitleaks detect --no-git -v
