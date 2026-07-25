-- materialized: table
-- description: Product ranking with revenue share, Pareto position and price volatility.

WITH product_sales AS (
    SELECT
        p.product_key,
        p.stock_code,
        p.description,
        p.price_band,
        round(sum(f.line_revenue), 2)                                   AS net_revenue,
        sum(CASE WHEN f.quantity > 0 THEN f.quantity ELSE 0 END)        AS units_sold,
        count(DISTINCT f.invoice_no)                                    AS orders,
        count(DISTINCT f.customer_key)                                  AS buyers
    FROM {{ ref('fct_sales') }} f
    JOIN {{ ref('dim_product') }} p USING (product_key)
    WHERE f.line_type = 'product'
    GROUP BY p.product_key, p.stock_code, p.description, p.price_band
),

price_changes AS (
    SELECT
        stock_code,
        count(*)                                                        AS n_price_versions,
        round(min(unit_price), 2)                                       AS lowest_price,
        round(max(unit_price), 2)                                       AS highest_price
    FROM {{ ref('dim_product_price_scd2') }}
    GROUP BY stock_code
)

SELECT
    s.*,
    coalesce(c.n_price_versions, 0)                                     AS n_price_versions,
    c.lowest_price,
    c.highest_price,
    rank() OVER (ORDER BY s.net_revenue DESC)                           AS revenue_rank,
    round(100.0 * s.net_revenue / sum(s.net_revenue) OVER (), 3)        AS revenue_share_pct,
    round(100.0 * sum(s.net_revenue) OVER (ORDER BY s.net_revenue DESC
          ROWS UNBOUNDED PRECEDING) / sum(s.net_revenue) OVER (), 2)    AS cumulative_share_pct
FROM product_sales s
LEFT JOIN price_changes c USING (stock_code)
ORDER BY revenue_rank
