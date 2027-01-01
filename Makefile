.PHONY: setup demo web test lint docs clean
# dbt does not support Python 3.15 yet, so pick a version that works. Override: make setup PYTHON=...
PYTHON ?= $(shell command -v python3.13 || command -v python3.14 || command -v python3.12 || command -v python3.11 || echo python3)
setup:
	@$(PYTHON) -c 'import sys; sys.exit(not (3, 11) <= sys.version_info < (3, 15))' || \
		(echo "Needs Python 3.11 to 3.14. Found: $$($(PYTHON) --version)"; exit 1)
	$(PYTHON) -m venv .venv && .venv/bin/pip install -q -r requirements.txt
	@echo "Now run: source .venv/bin/activate"
demo:
	python -m scout demo
web:
	python -m scout web
test:
	python -m pytest -q
lint:
	python -m ruff check .
docs:
	SCOUT_DB="$(CURDIR)/output/demo.duckdb" dbt docs generate --project-dir dbt --profiles-dir dbt
	SCOUT_DB="$(CURDIR)/output/demo.duckdb" dbt docs serve --project-dir dbt --profiles-dir dbt
clean:
	rm -rf output dbt/target dbt/logs *.duckdb
