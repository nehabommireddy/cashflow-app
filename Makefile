# Demo build. Everything runs from the repo root.
#
#   make demo    install what is missing, then start the API (danger dataset loaded) and the web app
#   make dev     same, with hot reload
#   make test    endpoint tests plus the team's existing tests
#   make check   rerun the demo data story checks against the real forecast

PY ?= python3
VENV := .venv
BIN := $(VENV)/bin
API_PORT ?= 8000
WEB_PORT ?= 3000
DATASET ?= danger

# The root .gitignore belongs to the team, so keep Python from writing __pycache__.
export PYTHONDONTWRITEBYTECODE = 1
export API_URL = http://localhost:$(API_PORT)

WEB_SOURCES := $(shell find web/app web/components web/lib web/fixtures -type f 2>/dev/null) \
	web/next.config.ts web/package.json

.PHONY: demo dev setup api test check clean

setup: $(VENV)/.installed web/node_modules/.installed

$(VENV)/.installed: src/api/requirements.txt
	@$(PY) -m venv $(VENV)
	@printf '*\n' > $(VENV)/.gitignore
	@$(BIN)/pip install --quiet --upgrade pip
	@$(BIN)/pip install --quiet -r src/api/requirements.txt
	@touch $@

web/node_modules/.installed: web/package-lock.json
	@cd web && npm ci --no-audit --no-fund
	@touch $@

web/.next/BUILD_ID: web/node_modules/.installed $(WEB_SOURCES)
	@cd web && npm run build

demo: setup web/.next/BUILD_ID
	@./src/api/run-demo.sh start

dev: setup
	@./src/api/run-demo.sh dev

api: setup
	@DEMO_DATASET=$(DATASET) $(BIN)/uvicorn src.api.main:app --port $(API_PORT)

test: setup
	@$(BIN)/python -m pytest -p no:cacheprovider src/api/tests -q
	@$(BIN)/python -m unittest discover -s tests; s=$$?; if [ $$s -eq 5 ]; then echo "The team tests folder has no tests yet."; elif [ $$s -ne 0 ]; then exit $$s; fi

check: setup
	@$(BIN)/python data/demo/verify.py

clean:
	@rm -rf $(VENV) web/node_modules web/.next
