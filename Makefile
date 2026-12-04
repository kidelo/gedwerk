.PHONY: help bootstrap install install-dev reinstall test lint format format-check typecheck check dist publish publish-test clean

VENV := .venv
PY   := $(VENV)/bin/python

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

bootstrap: ## Create the venv (works without ensurepip) and install everything
	python3 -m venv --without-pip $(VENV)
	python3 -m pip --python $(PY) install -r requirements.txt
	python3 -m pip --python $(PY) install -r requirements-dev.txt
	python3 -m pip --python $(PY) install .

install: ## Install runtime deps into the venv
	python3 -m pip --python $(PY) install -r requirements.txt

reinstall: ## Refresh the gedwerk package in .venv
	@if [ -x $(VENV)/bin/python ]; then python3 -m pip --python $(VENV)/bin/python install --no-deps .; fi

install-dev: ## Install runtime + dev deps into the venv
	python3 -m pip --python $(PY) install -r requirements.txt -r requirements-dev.txt

test: ## Run the pytest suite
	$(PY) -m pytest -q

lint: ## Run ruff checks
	$(PY) -m ruff check .

format: ## Apply ruff formatting
	$(PY) -m ruff format .

format-check: ## Verify formatting (no writes)
	$(PY) -m ruff format --check .

typecheck: ## Run mypy on the package
	$(PY) -m mypy gedwerk

check: test lint format-check typecheck ## Run the full verification suite

dist: ## Build a wheel + sdist
	python3 -m pip --python $(PY) install build
	$(PY) -m build

publish: ## Upload dist/ to PyPI (TWINE_USERNAME/TWINE_PASSWORD required)
	$(PY) -m pip --quiet install twine
	$(PY) -m twine check dist/*
	$(PY) -m twine upload $(ARGS) dist/*

publish-test: ## Upload dist/ to TestPyPI (e.g. make publish-test ARGS=--dry-run)
	$(PY) -m pip --quiet install twine
	$(PY) -m twine upload --to-repository testpypi $(ARGS) dist/*

clean: ## Remove caches, build output, egg-info and scratch artifacts
	rm -rf build dist .pytest_cache .mypy_cache .ruff_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf gedwerk.egg-info
	rm -rf .scratch
