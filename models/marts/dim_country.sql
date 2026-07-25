-- materialized: table
-- description: Country dimension with a home-market flag and account concentration.

WITH per_country AS (
    SELECT
        country,
        count(DISTINCT customer_id)                         AS n_customers,
        count(DISTINCT invoice_no)                          AS n_orders,
        round(sum(CASE WHEN line_type = 'product' THEN line_revenue ELSE 0 END), 2)
                                                            AS net_revenue
    FROM {{ ref('stg_transactions') }}
    GROUP BY country
)

SELECT
    row_number() OVER (ORDER BY country)                    AS country_key,
    country,
    country = 'United Kingdom'                              AS is_home_market,
    country IN ('Unspecified', 'European Community')        AS is_unresolved,
    n_customers,
    n_orders,
    net_revenue,
    round(100.0 * net_revenue / sum(net_revenue) OVER (), 2) AS revenue_share_pct,
    -- Markets carried by a handful of accounts are concentration risk, not
    -- markets. The flag makes that visible in every country breakdown.
    n_customers BETWEEN 1 AND 9                             AS is_single_account_market
FROM per_country
