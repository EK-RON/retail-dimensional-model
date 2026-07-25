"""Build the entire warehouse against a synthetic source, then assert every
declared data quality expectation holds.

This is the test that makes CI meaningful. It needs no network, no 23 MB
workbook and no cached artefacts: it writes twenty-odd rows that contain one
of every shape the real data has — a rename duplicate, a cancellation, a guest
order, postage, a voucher, a staff note, a price change — and runs the real
models over them.

If a model breaks, this fails in two seconds instead of failing in a dashboard
next quarter.
"""

from __future__ import annotations

import duckdb
import pytest

from src import build, config, quality

# (invoice_no, stock_code, description, quantity, invoice_date, unit_price,
#  customer_id, country)
FIXTURE_ROWS = [
    # --- customer 1: three orders across three months, one product repriced ---
    ("536365", "85123A", "WHITE HANGING HEART", 6, "2011-01-04 08:26:00", 2.55, 17850.0, "United Kingdom"),
    ("536365", "22423", "REGENCY CAKESTAND", 2, "2011-01-04 08:26:00", 12.75, 17850.0, "United Kingdom"),
    ("536380", "85123A", "WHITE HANGING HEART", 4, "2011-02-08 10:15:00", 2.95, 17850.0, "United Kingdom"),
    ("536401", "22423", "REGENCY CAKESTAND", 3, "2011-03-15 14:02:00", 13.50, 17850.0, "United Kingdom"),

    # --- exact duplicate: same event written twice ---
    ("536366", "71053", "WHITE METAL LANTERN", 3, "2011-01-05 09:10:00", 3.39, 17851.0, "United Kingdom"),
    ("536366", "71053", "WHITE METAL LANTERN", 3, "2011-01-05 09:10:00", 3.39, 17851.0, "United Kingdom"),

    # --- rename duplicate: same event, two catalogue names (survives DISTINCT *) ---
    ("536367", "23203", "JUMBO BAG VINTAGE DOILY", 10, "2011-01-06 11:00:00", 1.79, 17851.0, "United Kingdom"),
    ("536367", "23203", "JUMBO BAG DOILEY PATTERNS", 10, "2011-01-06 11:00:00", 1.79, 17851.0, "United Kingdom"),

    # --- cancellation of an earlier line ---
    ("C536368", "85123A", "WHITE HANGING HEART", -6, "2011-01-07 10:00:00", 2.55, 17850.0, "United Kingdom"),

    # --- guest orders: no customer id ---
    ("536369", "84406B", "CREAM CUPID HEARTS", 8, "2011-02-10 11:00:00", 2.75, None, "France"),
    ("536370", "84406B", "CREAM CUPID HEARTS", 5, "2011-03-11 11:30:00", 2.75, None, "France"),

    # --- non-product lines ---
    ("536371", "POST", "POSTAGE", 1, "2011-02-10 11:00:00", 18.00, 12583.0, "France"),
    ("536372", "gift_0001_20", "Dotcomgiftshop Gift Voucher", 1, "2011-02-11 12:00:00", 16.67, None, "United Kingdom"),
    ("536373", "BANK CHARGES", "Bank Charges", 1, "2011-02-12 09:00:00", 15.00, None, "United Kingdom"),
    ("536374", "D", "Discount", 1, "2011-02-12 09:05:00", -5.00, 17852.0, "United Kingdom"),
    ("536375", "CRUK", "CRUK Commission", 1, "2011-03-01 09:00:00", 12.00, None, "United Kingdom"),

    # --- staff stock corrections ---
    ("536376", "22423", "damaged", -12, "2011-02-13 13:00:00", 0.00, None, "United Kingdom"),
    ("536377", "84879", "check", -3, "2011-02-13 13:05:00", 0.00, None, "United Kingdom"),

    # --- a product name that contains a note word but is a real product ---
    ("536378", "22086", "FAUX FUR CHOCOLATE THROW", 2, "2011-02-14 15:00:00", 8.50, 17852.0, "Germany"),

    # --- missing description, recoverable from the stock code ---
    ("536379", "85123A", None, 4, "2011-02-15 16:00:00", 2.95, 17853.0, "United Kingdom"),

    # --- missing description, unrecoverable ---
    ("536381", "ZZZZZ", None, 2, "2011-03-16 16:05:00", 1.00, 17853.0, "United Kingdom"),

    # --- zero-price giveaway and a wholesale order ---
    ("536382", "22086", "FAUX FUR CHOCOLATE THROW", 5, "2011-03-17 10:00:00", 0.00, 17854.0, "United Kingdom"),
    ("536383", "22423", "REGENCY CAKESTAND", 4000, "2011-03-18 10:00:00", 10.95, 17855.0, "Netherlands"),

    # --- second customer returning in a later month, for cohort retention ---
    ("536384", "71053", "WHITE METAL LANTERN", 2, "2011-03-19 10:00:00", 3.39, 17851.0, "United Kingdom"),
]


@pytest.fixture(scope="module")
def warehouse():
    """An in-memory warehouse built from the synthetic source."""
    con = duckdb.connect(":memory:")
    con.execute(f"""
        CREATE TABLE {config.RAW_TABLE} (
            invoice_no VARCHAR, stock_code VARCHAR, description VARCHAR,
            quantity BIGINT, invoice_date TIMESTAMP, unit_price DOUBLE,
            customer_id DOUBLE, country VARCHAR
        )
    """)
    con.executemany(
        f"INSERT INTO {config.RAW_TABLE} VALUES (?, ?, ?, ?, ?, ?, ?, ?)", FIXTURE_ROWS
    )
    build.build(con)
    yield con
    con.close()


# --------------------------------------------------------------------------- #
# Every declared expectation, as an individual test case
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("case", quality.load_cases(), ids=lambda c: c.id)
def test_data_quality_expectation(warehouse, case):
    result = quality.run_case(warehouse, case)
    assert result.passed, f"{case.id}: {result.failing_rows} failing rows\n{result.detail}"


# --------------------------------------------------------------------------- #
# Model behaviour on known inputs
# --------------------------------------------------------------------------- #
def scalar(con, sql):
    return con.sql(sql).fetchone()[0]


def test_exact_and_rename_duplicates_are_both_removed(warehouse):
    """25 source rows, two of which are duplicates of different kinds."""
    assert scalar(warehouse, f"SELECT count(*) FROM {config.RAW_TABLE}") == len(FIXTURE_ROWS)
    assert scalar(warehouse, "SELECT count(*) FROM stg_transactions") == len(FIXTURE_ROWS) - 2


def test_line_types_are_classified(warehouse):
    types = dict(warehouse.sql("""
        SELECT stock_code, any_value(line_type) FROM stg_transactions GROUP BY stock_code
    """).fetchall())
    assert types["POST"] == "shipping"
    assert types["gift_0001_20"] == "voucher"
    assert types["BANK CHARGES"] == "fee"
    assert types["D"] == "discount"
    assert types["CRUK"] == "donation"
    assert types["85123A"] == "product"


def test_product_name_containing_a_note_word_stays_a_product(warehouse):
    assert scalar(warehouse, """
        SELECT any_value(line_type) FROM stg_transactions
        WHERE description = 'FAUX FUR CHOCOLATE THROW'
    """) == "product"


def test_staff_notes_are_adjustments(warehouse):
    assert scalar(warehouse, """
        SELECT count(*) FROM stg_transactions
        WHERE lower(description) IN ('damaged', 'check') AND line_type <> 'adjustment'
    """) == 0


def test_missing_description_is_recovered_from_stock_code(warehouse):
    assert scalar(warehouse, """
        SELECT any_value(description) FROM stg_transactions
        WHERE invoice_no = '536379'
    """) == "WHITE HANGING HEART"


def test_unrecoverable_description_becomes_unknown(warehouse):
    assert scalar(warehouse, """
        SELECT any_value(description) FROM stg_transactions WHERE stock_code = 'ZZZZZ'
    """) == "UNKNOWN"


def test_guest_facts_join_to_the_unknown_member(warehouse):
    """The point of the unknown member: an inner join loses nothing."""
    all_rows = scalar(warehouse, "SELECT count(*) FROM fct_sales")
    joined = scalar(warehouse, """
        SELECT count(*) FROM fct_sales f JOIN dim_customer c USING (customer_key)
    """)
    assert joined == all_rows
    assert scalar(warehouse, "SELECT count(*) FROM fct_sales WHERE customer_key = -1") > 0


def test_calendar_covers_every_day_including_days_without_trade(warehouse):
    span = scalar(warehouse, """
        SELECT date_diff('day', min(invoice_date)::DATE, max(invoice_date)::DATE) + 1
        FROM stg_transactions
    """)
    assert scalar(warehouse, "SELECT count(*) FROM dim_date") == span
    assert span > scalar(warehouse, "SELECT count(DISTINCT invoice_date::DATE) FROM stg_transactions")


def test_scd2_captures_a_price_change(warehouse):
    """85123A moves from 2.55 to 2.95; the dimension must hold both versions."""
    versions = warehouse.sql("""
        SELECT unit_price, is_current FROM dim_product_price_scd2
        WHERE stock_code = '85123A' ORDER BY valid_from
    """).fetchall()
    assert [round(p, 2) for p, _ in versions] == [2.55, 2.95]
    assert [current for _, current in versions] == [False, True]


def test_scd2_windows_are_contiguous(warehouse):
    """Each closed version ends exactly one day before the next one starts."""
    gaps = scalar(warehouse, """
        SELECT count(*) FROM (
            SELECT valid_to,
                   lead(valid_from) OVER (PARTITION BY stock_code ORDER BY valid_from) AS next_from
            FROM dim_product_price_scd2
        ) WHERE next_from IS NOT NULL AND date_diff('day', valid_to, next_from) <> 1
    """)
    assert gaps == 0


def test_partial_month_flag_marks_only_the_last_month(warehouse):
    flagged = warehouse.sql("""
        SELECT DISTINCT year_month FROM dim_date WHERE is_partial_month
    """).fetchall()
    assert flagged == [("2011-03",)]


def test_order_grain_has_one_row_per_invoice(warehouse):
    assert scalar(warehouse, "SELECT count(*) FROM fct_orders") == scalar(
        warehouse, "SELECT count(DISTINCT invoice_no) FROM stg_transactions"
    )


def test_revenue_reconciles_across_grains(warehouse):
    """The fan-trap guard: line grain and order grain must sum to the same total."""
    lines = scalar(warehouse, "SELECT round(sum(line_revenue), 2) FROM fct_sales")
    orders = scalar(warehouse, "SELECT round(sum(invoice_revenue), 2) FROM fct_orders")
    assert abs(lines - orders) < 0.01


def test_rfm_excludes_guests_and_covers_everyone_else(warehouse):
    identified = scalar(warehouse, """
        SELECT count(DISTINCT customer_key) FROM fct_sales
        WHERE is_valid_sale AND customer_key <> -1
    """)
    assert scalar(warehouse, "SELECT count(*) FROM agg_customer_rfm") == identified


def test_build_is_idempotent(warehouse):
    """Re-running the build must not change a single row."""
    before = scalar(warehouse, "SELECT count(*) FROM fct_sales")
    revenue_before = scalar(warehouse, "SELECT round(sum(line_revenue), 2) FROM fct_sales")
    build.build(warehouse)
    assert scalar(warehouse, "SELECT count(*) FROM fct_sales") == before
    assert scalar(warehouse, "SELECT round(sum(line_revenue), 2) FROM fct_sales") == revenue_before
