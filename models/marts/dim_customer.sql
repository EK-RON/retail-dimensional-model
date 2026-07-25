-- materialized: table
-- description: Customer dimension including an explicit unknown member for guest orders.
--
-- 25% of source rows carry no customer id. Rather than losing those facts to a
-- failed join, the dimension carries a surrogate key -1 "Guest / unidentified".
-- Every fact row then joins to exactly one dimension row, and an inner join
-- can never silently drop a quarter of the revenue.

WITH identified AS (
    SELECT
        customer_id,
        min(invoice_date)                                   AS first_purchase_at,
        max(invoice_date)                                   AS last_purchase_at,
        count(DISTINCT invoice_no)                          AS lifetime_orders,
        round(sum(line_revenue), 2)                         AS lifetime_revenue,
        mode(country)                                       AS country
    FROM {{ ref('stg_transactions') }}
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
)

SELECT
    CAST(customer_id AS INTEGER)                            AS customer_key,
    customer_id,
    country,
    first_purchase_at,
    last_purchase_at,
    date_diff('day', first_purchase_at, last_purchase_at)   AS tenure_days,
    lifetime_orders,
    lifetime_revenue,
    lifetime_orders > 1                                     AS is_repeat_customer,
    FALSE                                                   AS is_guest
FROM identified

UNION ALL

SELECT
    -1, NULL, 'Unknown', NULL, NULL, NULL, 0, 0.0, FALSE, TRUE
