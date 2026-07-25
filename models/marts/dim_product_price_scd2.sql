-- materialized: table
-- description: Type 2 slowly changing dimension tracking every product price change.
--
-- Prices in this catalogue move during the year. A Type 1 dimension would
-- overwrite them and make historical margin analysis impossible: last
-- December's order would be valued at this December's price.
--
-- The technique: order each product's daily prices, keep only the rows where
-- the price actually changed (a "change data capture" step), then close each
-- version off with the next version's start date.

WITH daily_price AS (
    SELECT
        stock_code,
        invoice_date::DATE      AS price_date,
        mode(unit_price)        AS unit_price
    FROM {{ ref('stg_transactions') }}
    WHERE line_type = 'product'
      AND unit_price > 0
      AND NOT is_cancellation
    GROUP BY stock_code, invoice_date::DATE
),

changes AS (
    SELECT
        stock_code,
        price_date,
        unit_price,
        lag(unit_price) OVER (PARTITION BY stock_code ORDER BY price_date) AS previous_price
    FROM daily_price
),

versions AS (
    SELECT stock_code, price_date AS valid_from, unit_price
    FROM changes
    WHERE previous_price IS NULL OR previous_price <> unit_price
)

SELECT
    row_number() OVER (ORDER BY stock_code, valid_from)     AS price_version_key,
    stock_code,
    unit_price,
    valid_from,
    -- Open-ended current version, closed previous versions.
    coalesce(
        lead(valid_from) OVER (PARTITION BY stock_code ORDER BY valid_from) - INTERVAL 1 DAY,
        DATE '9999-12-31'
    )::DATE                                                 AS valid_to,
    lead(valid_from) OVER (PARTITION BY stock_code ORDER BY valid_from) IS NULL
                                                            AS is_current,
    row_number() OVER (PARTITION BY stock_code ORDER BY valid_from) AS version_number
FROM versions
