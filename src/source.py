"""Land the source extract into DuckDB.

This is the only place raw data enters the warehouse. It does no cleaning:
staging models do that in SQL, where it can be reviewed and tested like any
other transformation.
"""

from __future__ import annotations

import hashlib
import logging

import duckdb
import pandas as pd
import requests

from src import config

logger = logging.getLogger(__name__)
CHUNK = 1 << 20


def _sha256(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(force: bool = False):
    config.RAW_DIR.mkdir(parents=True, exist_ok=True)
    target = config.RAW_XLSX
    if target.exists() and not force and _sha256(target) == config.SOURCE_SHA256:
        logger.info("Source extract already present and verified")
        return target

    logger.info("Downloading source extract")
    response = requests.get(config.SOURCE_URL, stream=True, timeout=120)
    response.raise_for_status()
    with open(target, "wb") as fh:
        for chunk in response.iter_content(CHUNK):
            fh.write(chunk)

    actual = _sha256(target)
    if actual != config.SOURCE_SHA256:
        raise RuntimeError(f"Checksum mismatch: expected {config.SOURCE_SHA256}, got {actual}")
    return target


def to_parquet(force: bool = False):
    """Convert the workbook once; Parquet keeps types and loads in milliseconds."""
    if config.RAW_PARQUET.exists() and not force:
        return config.RAW_PARQUET
    path = download(force=force)
    logger.info("Parsing workbook (~1 minute)")
    frame = pd.read_excel(path, dtype={"InvoiceNo": str, "StockCode": str})
    # One row has a numeric description (a stock code typed into the name
    # field), which makes the column mixed-type and breaks the Parquet writer.
    # Landing is not the place to judge that value, only to give it a type.
    frame["Description"] = frame["Description"].astype("string")
    frame.to_parquet(config.RAW_PARQUET, index=False)
    logger.info("Landed %s rows as Parquet", f"{len(frame):,}")
    return config.RAW_PARQUET


def land(con: duckdb.DuckDBPyConnection, force: bool = False) -> int:
    """Create the raw landing table inside the warehouse."""
    parquet = to_parquet(force=force)
    con.execute(f"""
        CREATE OR REPLACE TABLE {config.RAW_TABLE} AS
        SELECT
            "InvoiceNo"   AS invoice_no,
            "StockCode"   AS stock_code,
            "Description" AS description,
            "Quantity"    AS quantity,
            "InvoiceDate" AS invoice_date,
            "UnitPrice"   AS unit_price,
            "CustomerID"  AS customer_id,
            "Country"     AS country
        FROM read_parquet('{parquet.as_posix()}')
    """)
    rows = con.sql(f"SELECT count(*) FROM {config.RAW_TABLE}").fetchone()[0]
    logger.info("Landed %s rows into %s", f"{rows:,}", config.RAW_TABLE)
    return rows
