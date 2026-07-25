-- materialized: table
-- description: Monthly gross/net revenue, returns and growth, with the partial month flagged.

WITH monthly AS (
    SELECT
        d.year_month,
        bool_or(d.is_partial_month)                                     AS is_partial_month,
        round(sum(CASE WHEN f.line_revenue > 0 THEN f.line_revenue ELSE 0 END), 2)
                                                                        AS gross_revenue,
        round(sum(CASE WHEN f.line_revenue < 0 THEN f.line_revenue ELSE 0 END), 2)
                                                                        AS returns,
        round(sum(f.line_revenue), 2)                                   AS net_revenue,
        count(DISTINCT f.invoice_no)                                    AS orders,
        count(DISTINCT f.customer_key) FILTER (WHERE f.customer_key <> -1) AS customers
    FROM {{ ref('fct_sales') }} f
    JOIN {{ ref('dim_date') }} d USING (date_key)
    WHERE f.line_type = 'product'
    GROUP BY d.year_month
)

SELECT
    *,
    round(-100.0 * returns / nullif(gross_revenue, 0), 2)               AS return_rate_pct,
    round(net_revenue / nullif(orders, 0), 2)                           AS avg_order_value,
    -- Month-over-month growth. The partial month is still computed but stays
    -- flagged, so a reader cannot mistake a truncated month for a collapse.
    round(100.0 * (net_revenue - lag(net_revenue) OVER (ORDER BY year_month))
          / nullif(lag(net_revenue) OVER (ORDER BY year_month), 0), 1)  AS mom_growth_pct,
    round(avg(net_revenue) OVER (ORDER BY year_month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2)
                                                                        AS net_revenue_3m_avg
FROM monthly
ORDER BY year_month
