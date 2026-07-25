-- materialized: table
-- description: Monthly acquisition cohorts by months-since-first-purchase, in percent.

WITH first_order AS (
    SELECT
        customer_key,
        date_trunc('month', min(invoice_date))                          AS cohort_month
    FROM {{ ref('fct_sales') }}
    WHERE is_valid_sale AND customer_key <> -1
    GROUP BY customer_key
),

activity AS (
    SELECT DISTINCT
        f.customer_key,
        o.cohort_month,
        date_trunc('month', f.invoice_date)                             AS active_month
    FROM {{ ref('fct_sales') }} f
    JOIN first_order o USING (customer_key)
    WHERE f.is_valid_sale AND f.customer_key <> -1
),

counted AS (
    SELECT
        cohort_month,
        date_diff('month', cohort_month, active_month)                  AS month_index,
        count(DISTINCT customer_key)                                    AS active_customers
    FROM activity
    GROUP BY cohort_month, month_index
)

SELECT
    strftime(cohort_month, '%Y-%m')                                     AS cohort,
    month_index,
    active_customers,
    first_value(active_customers) OVER (
        PARTITION BY cohort_month ORDER BY month_index
    )                                                                   AS cohort_size,
    round(100.0 * active_customers / first_value(active_customers) OVER (
        PARTITION BY cohort_month ORDER BY month_index
    ), 1)                                                               AS retention_pct
FROM counted
ORDER BY cohort, month_index
