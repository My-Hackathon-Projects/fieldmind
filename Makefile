PORT ?= 8443
CERTS ?= certs
PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
PYTEST_ARGS ?=
CI_MARKERS = not models and not e2e
EVAL_ARGS ?=
METRICS = results/metrics.json
REGRESSION_OUT ?= $(or $(TMPDIR),/tmp)/fieldmind-metrics.json
# A free port of your own for the problem model server that make flags starts.
FLAGS_PORT ?= 8090
DATASET = bengsoon/volve_daily_drilling_report
DATASET_REVISION = f0cbe11bfebb23f007b57a52cb903d9075db777c
DISTIL ?= $(if $(wildcard tools/bin/distil),tools/bin/distil,distil)
CONVERT_PY ?= tools/.venv-convert/bin/python
LLAMA_SRC ?= tools/llama.cpp-src
RETRY_WAIT_S ?= 10
DOWNLOAD_ATTEMPTS ?= 3
OFFLINE_ENV = HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HOME=$(CURDIR)/.cache/huggingface
# FM_HOST_IP may be set in .env, which only the settings module reads.
PAIRING_IP = $(shell $(PY) -c "from server.settings import settings; print(settings.host_ip)")
RUN_HOST = $(or $(HOST),$(PAIRING_IP),127.0.0.1)
SERVE_HOST = $(or $(HOST),$(PAIRING_IP),127.0.0.1)
COMPILE = $(PY) -m piptools compile -q --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url

.PHONY: install install-build lock raw-data data db flags baselines evaluate glossary gguf provenance run serve serve-eval lint typecheck test lint-web scan check-requirements e2e e2e-browser check-regression phone-gguf

install:
	$(PY) -m pip install --require-hashes -r requirements.txt -r requirements-dev.txt

install-build:
	$(PY) -m pip install --require-hashes -r requirements.txt -r requirements-build.txt

lock:
	$(COMPILE) -o requirements.txt requirements.in
	$(COMPILE) -o requirements-dev.txt requirements-dev.in
	$(COMPILE) -o requirements-build.txt requirements-build.in

raw-data:
	$(PY) -m huggingface_hub.cli.hf download $(DATASET) --repo-type dataset \
		--revision $(DATASET_REVISION) --local-dir data/raw/volve_ddr

data:
	$(PY) -m pipeline.data.prepare

db:
	$(PY) -m pipeline.data.load_chdb

flags:
	$(PY) -m pipeline.evaluation.flags --port $(FLAGS_PORT)

baselines:
	$(PY) -m pipeline.evaluation.baseline_report

evaluate:
	$(PY) -m pipeline.evaluation.report $(EVAL_ARGS)

# make evaluate into a scratch file, which must equal the committed results.
check-regression:
	$(PY) -m pipeline.evaluation.report $(EVAL_ARGS) --out $(REGRESSION_OUT) > /dev/null
	diff -u $(METRICS) $(REGRESSION_OUT)
	@echo "make evaluate reproduces $(METRICS) with no diff"

glossary:
	$(PY) -m pipeline.data.glossary

gguf:
	@test -n "$(TASK)" -a -n "$(SLM)" || { echo "usage: make gguf TASK=activity|problem SLM=<slm-id>"; exit 2; }
	@ok=; for attempt in $$(seq $(DOWNLOAD_ATTEMPTS)); do \
		$(DISTIL) slm download --destination models/$(TASK) $(SLM) && { ok=1; break; }; \
		echo "download attempt $$attempt failed, retrying"; sleep $(RETRY_WAIT_S); done; \
	test -n "$$ok" || { echo "model download failed $(DOWNLOAD_ATTEMPTS) times"; exit 1; }
	$(PY) -m pipeline.inference.unpack models/$(TASK)/model.tar models/$(TASK)
	$(PY) -m pipeline.inference.merge_lora models/$(TASK) models/$(TASK)/merged
	$(CONVERT_PY) $(LLAMA_SRC)/convert_hf_to_gguf.py models/$(TASK)/merged \
		--outfile models/fm-$(TASK)-f16.gguf --outtype f16
	llama-quantize models/fm-$(TASK)-f16.gguf models/fm-$(TASK)-q8_0.gguf Q8_0

# The phone's 4-bit copies of both classifiers, from the full-precision files make gguf leaves.
phone-gguf:
	for task in activity problem; do \
		llama-quantize models/fm-$$task-f16.gguf models/fm-$$task-phone-q4_k_m.gguf Q4_K_M || exit 1; done

provenance:
	$(PY) -m pipeline.requirements.provenance build $(if $(REBUILD_DIR),--rebuild-dir $(REBUILD_DIR))

run:
	$(PY) -m uvicorn server.app:app --host $(RUN_HOST) --port $(PORT) \
		--ssl-keyfile $(CERTS)/key.pem --ssl-certfile $(CERTS)/cert.pem --workers 1

serve:
	$(OFFLINE_ENV) $(PY) -m server.serve --host $(SERVE_HOST)

serve-eval:
	$(OFFLINE_ENV) $(PY) -m server.serve --host $(SERVE_HOST) --eval

lint:
	$(PY) -m ruff check .

typecheck:
	$(PY) -m mypy

# npm writes this file on every install, so it is older than the lock file only when the
# installed packages are stale.
node_modules/.package-lock.json: package.json package-lock.json
	npm ci

lint-web: node_modules/.package-lock.json
	npx eslint web

test:
	$(PY) -m pytest -q $(PYTEST_ARGS)

.PHONY: coverage
coverage:
	$(PY) -m pytest -q -m "$(CI_MARKERS)" --cov=server --cov=pipeline --cov-report=term-missing $(PYTEST_ARGS)

scan:
	$(PY) -m pip_audit --disable-pip -r requirements.txt -r requirements-dev.txt -r requirements-build.txt
	$(PY) -m bandit -r server -ll
	gitleaks git -v
	npm audit

check-requirements:
	$(PY) -m pipeline.requirements

# Both suites: the app in Chromium and WebKit (test_browser.py) and every endpoint (test_offline.py).
e2e:
	$(OFFLINE_ENV) $(PY) -m pytest -q -m e2e tests/e2e $(PYTEST_ARGS)

e2e-browser:
	$(OFFLINE_ENV) $(PY) -m pytest -q -m e2e tests/e2e/test_browser.py $(PYTEST_ARGS)
