.PHONY: help install build test all clean query

help:
	@echo "install  install dependencies"
	@echo "build    land the source and build every model, then test the data"
	@echo "test     run the unit and model test suite (no network)"
	@echo "query    open a DuckDB shell against the built warehouse"
	@echo "all      install, test, build"

install:
	pip install -r requirements.txt

build:
	python -m src.pipeline

test:
	python -m pytest -q

query:
	python -c "import duckdb; from src import config; duckdb.connect(str(config.DUCKDB_PATH)).sql('SHOW TABLES').show()"

clean:
	rm -rf warehouse/*.duckdb reports/*.md

all: install test build
