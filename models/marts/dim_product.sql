-- materialized: table
-- description: Product dimension keyed on stock code, with catalogue lifecycle attributes.
--
-- The description is deliberately NOT the key. The same product appears under
-- slightly different names across the source; the stock code is what the
-- business actually transacts on.

WITH product_lines AS (
    SELECT *
    FROM {{ ref('stg_transactions') }}
    WHERE line_type = 'product'
),

aggregated AS (
    SELECT
        stock_code,
        mode(description)                                   AS description,
        count(DISTINCT description)                         AS n_name_variants,
        min(invoice_date)                                   AS first_sold_at,
        max(invoice_date)                                   AS last_sold_at,
        count(DISTINCT invoice_no)                          AS times_ordered,
        sum(CASE WHEN quantity > 0 THEN quantity ELSE 0 END) AS units_sold,
        sum(CASE WHEN quantity < 0 THEN -quantity ELSE 0 END) AS units_returned,
        round(sum(line_revenue), 2)                         AS net_revenue,
        round(median(CASE WHEN unit_price > 0 THEN unit_price END), 2) AS median_price
    FROM product_lines
    GROUP BY stock_code
)

SELECT
    row_number() OVER (ORDER BY stock_code)                 AS product_key,
    stock_code,
    description,
    n_name_variants,
    median_price,
    CASE
        WHEN median_price < 1  THEN 'budget'
        WHEN median_price < 5  THEN 'standard'
        WHEN median_price < 15 THEN 'premium'
        ELSE 'high value'
    END                                                     AS price_band,
    first_sold_at,
    last_sold_at,
    times_ordered,
    units_sold,
    units_returned,
    CASE WHEN units_sold > 0
         THEN round(100.0 * units_returned / units_sold, 2) END AS return_rate_pct,
    net_revenue
FROM aggregated
