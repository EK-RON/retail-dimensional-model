# Retail Dimensional Model

A star schema over 542,000 real e-commerce transactions, built on **DuckDB** with a
**63-test data quality contract** — and a ~150-line transformation runner written from
scratch instead of installing dbt.

```bash
pip install -r requirements.txt
python -m src.pipeline      # land source, build 13 models, run 63 tests
pytest                      # 89 tests, no network, under a second
```

The dataset is the same UK giftware retailer analysed in
[`online-retail-eda`](https://github.com/EK-RON/online-retail-eda) — same pinned
checksum, same bytes. That project asked *what is in this data*. This one asks *how do you
model it so a hundred people can query it without each of them re-deriving what "revenue"
means*.

---

## The model

```mermaid
erDiagram
    dim_date       ||--o{ fct_sales  : date_key
    dim_customer   ||--o{ fct_sales  : customer_key
    dim_product    ||--o{ fct_sales  : product_key
    dim_country    ||--o{ fct_sales  : country_key
    dim_date       ||--o{ fct_orders : date_key
    dim_customer   ||--o{ fct_orders : customer_key
    dim_country    ||--o{ fct_orders : country_key
    dim_product    ||--o{ dim_product_price_scd2 : stock_code
```

| Model | Grain | Rows |
|---|---|---:|
| `stg_transactions` | one invoice line, cleaned and classified | 536,639 |
| `stg_invoices` | one invoice | 25,900 |
| `dim_date` | one calendar day | 374 |
| `dim_customer` | one customer, plus an unknown member | 4,373 |
| `dim_product` | one stock code | 4,015 |
| `dim_country` | one country | 38 |
| `dim_product_price_scd2` | one product price version (Type 2) | 92,311 |
| `fct_sales` | one invoice line | 536,639 |
| `fct_orders` | one invoice | 25,900 |
| `agg_monthly_revenue` / `agg_customer_rfm` / `agg_cohort_retention` / `agg_product_performance` | analytics | — |

Two fact tables at two grains, deliberately. Average basket value computed from the line
grain averages *lines*, not baskets — a fan trap that a single fact table invites and a
reconciliation test catches (`order_fact_revenue_matches_line_grain`).

---

## Four modelling decisions worth defending

### 1. The unknown member

A quarter of source rows have no customer id. Most tutorials drop them, losing £1.7M of
revenue. Here `dim_customer` carries a surrogate key **-1, "Guest / unidentified"**, and
every guest fact points at it.

The payoff is structural: `fct_sales` joined to `dim_customer` with an **inner join**
returns exactly as many rows as `fct_sales` alone. It is impossible to silently lose a
quarter of the business to a join. A test asserts precisely that.

### 2. Type 2 on price, not Type 1

Prices move during the year. A Type 1 dimension overwrites them, so last December's order
gets valued at this December's price and every historical margin is wrong. The SCD2 model
does change-data-capture on daily prices, keeps only the rows where the price actually
changed, and closes each version with the next one's start date minus a day.

The invariant that defines a Type 2 dimension — *for any product and any date, at most one
version is valid* — is asserted as a self-join test, not as a comment.

### 3. The partial month lives in the dimension

The extract stops on **9 December 2011**. That month therefore shows a 28% return rate
against a 1–3% baseline: nine days of sales carrying a full month of returns against earlier
orders. Rather than dropping the month or writing a warning in a README nobody reads,
`dim_date.is_partial_month` marks it, and every model that trends by month can filter on it.

### 4. Deduplication keys on the business key, not on every column

This one came from a failing test. The first version of `stg_transactions` used
`SELECT DISTINCT *`, and the `no_exact_duplicate_rows` expectation still failed on two rows:

| invoice | stock code | description | qty | price |
|---|---|---|---:|---:|
| 575335 | 23203 | JUMBO BAG DOILEY PATTERNS | 300 | 1.79 |
| 575335 | 23203 | JUMBO BAG VINTAGE DOILY | 300 | 1.79 |

Same invoice, same product, same minute, same price — two catalogue names. Stock code 23203
carries four names in the source, including a typo and one row that simply says "mailout".
`DISTINCT *` cannot see these because the description differs, but the description is an
attribute of the *product*, not part of the transaction's identity. Deduplication now keys
on the business key and the two rows collapse.

That is two rows out of 541,909. It is also the difference between a test suite that
decorates a project and one that changes it.

---

## The data quality contract

63 expectations declared in [`tests/schema_tests.yml`](tests/schema_tests.yml) and compiled
to SQL by [`src/quality.py`](src/quality.py). Every test reduces to the same shape — *a query
that returns failing rows; zero rows is a pass* — which is why the whole engine is about a
hundred lines.

| Type | Example |
|---|---|
| `not_null`, `unique` | every surrogate key |
| `accepted_values` | `line_type` is one of nine values, `segment` one of six |
| `relationships` | every `fct_sales.customer_key` exists in `dim_customer` |
| `assertion` | SCD2 validity windows never overlap; the calendar has no gaps |
| `reconciliation` | fact revenue equals staging revenue to the penny |

The reconciliations are the ones that matter. A broken join does not raise an exception — it
returns a smaller number, and somebody presents that number. Six reconciliation tests tie
every layer back to the one below it, ending at the source row count.

Latest run: [`reports/02_data_quality.md`](reports/02_data_quality.md).

---

## Why write a runner instead of using dbt

dbt is the right tool in production. Writing the useful 5% of it makes the mechanics
explicit, and the mechanics are what gets asked about:

```sql
-- materialized: table
-- description: Transaction fact at invoice-line grain.
SELECT ... FROM {{ ref('stg_transactions') }} JOIN {{ ref('dim_product') }} USING (...)
```

[`src/build.py`](src/build.py) discovers models, parses `ref()` and `source()`, builds the
dependency graph, topologically sorts it (Kahn's algorithm), and materialises each model as a
table or a view. Models declare dependencies by *referring to each other* — not by being named
`01_`, `02_`, `03_` — so inserting a model into the middle of the DAG renames nothing. A cycle
is a build error with the offending models named, not a runtime surprise.

The lineage diagram in [`reports/01_build_report.md`](reports/01_build_report.md) is generated
from those same `ref()` calls, so it cannot drift from the code.

---

## What the warehouse says

| | |
|---|---|
| Net product revenue | £9.75M across 25,900 orders |
| Peak month | November 2011, £1.42M net — roughly double the spring |
| Champions (RFM) | 26% of customers, **67% of revenue**, 9.9 orders each |
| Home market | UK, 84.7% of revenue |
| Concentration risk | Netherlands and EIRE reach the top three on **single-digit customer counts** |

`dim_country.is_single_account_market` flags the last one automatically. Those are wholesale
accounts, not markets, and losing one is a material revenue event that a country bar chart
would never reveal.

Full output: [`reports/03_analysis.md`](reports/03_analysis.md).

The SQL RFM implementation independently reproduces the Python one from the upstream EDA
project — 1,116 Champions here against 1,114 there, the difference being `ntile` versus
`qcut` tie-breaking on equal frequencies. Two implementations, two languages, agreeing to
within 0.2% is a stronger correctness argument than either alone.

---

## Repository layout

```
models/
  staging/     stg_transactions, stg_invoices     — make the source honest
  marts/       dim_*, fct_*                       — the star schema
  analytics/   agg_*                              — business questions
src/
  build.py     the transformation runner (ref/source, DAG, materialisation)
  quality.py   YAML expectations compiled to SQL
  source.py    checksum-pinned landing of the raw extract
  pipeline.py  CLI: land, build, test, report
tests/
  schema_tests.yml   63 declared data quality expectations
  test_build.py      the runner's own unit tests
  test_models.py     full DAG built over ~25 synthetic rows
reports/       generated build report, test results, analysis
```

`pytest` runs in **0.6 seconds with no network**: `test_models.py` writes twenty-odd rows
containing one of every shape the real data has — rename duplicate, cancellation, guest
order, postage, voucher, staff note, price change — and runs the real models over them.
That is what makes the CI badge mean something.

---

## Running it

```bash
python -m src.pipeline           # ~5s once the extract is cached, ~90s cold
python -m src.pipeline --force   # re-download and re-parse the source workbook
python -m src.pipeline --no-tests
pytest                           # 89 tests
```

Query the result with any DuckDB client:

```sql
SELECT c.segment, count(*) AS customers, round(sum(c.monetary)) AS revenue
FROM agg_customer_rfm c GROUP BY 1 ORDER BY revenue DESC;
```

The pipeline **exits non-zero when a data quality test fails**, so it can be wired into a
scheduler without further ceremony.

---

## Limitations

- **`dim_product_price_scd2` conflates channel with time.** The largest "price changes" —
  spreads above 1,000% on some products — are wholesale versus single-unit pricing on the
  same day, not repricing over time. The source has no channel column to separate them.
  Modelling price as a Type 2 dimension is still correct; the volatility figures it produces
  should not be read as a repricing history without that caveat.
- **The staff-note classifier is a keyword heuristic** with a 30-character guard. It is
  measured and tested against known cases, but never validated against a labelled sample.
- **The build is full-refresh.** At 542k rows that is the right trade — incremental
  materialisation adds state that can drift, for a build that already finishes in five
  seconds. It would be the wrong trade at 542 million.
- **No surrogate key on `dim_customer`.** The natural key is already a stable integer, so a
  separate surrogate would add a join without adding independence. A conformed warehouse
  spanning several source systems would need one.

## Data

"Online Retail", D. Chen (2015), UCI Machine Learning Repository,
[doi.org/10.24432/C5BW33](https://doi.org/10.24432/C5BW33), CC BY 4.0. The exact file is
pinned by SHA-256 in `src/config.py` — the same checksum as the upstream EDA project.
