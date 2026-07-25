-- materialized: table
-- description: One row per invoice — the order grain, derived from the line grain.

SELECT
    invoice_no,
    min(invoice_date)                                   AS ordered_at,
    any_value(customer_id)                              AS customer_id,
    any_value(country)                                  AS country,
    bool_or(is_cancellation)                            AS is_cancellation,
    bool_or(is_guest)                                   AS is_guest,
    count(*)                                            AS n_lines,
    count(DISTINCT stock_code)                          AS n_distinct_products,
    sum(quantity)                                       AS total_units,
    round(sum(line_revenue), 2)                         AS invoice_revenue,
    round(sum(CASE WHEN line_type = 'product' THEN line_revenue ELSE 0 END), 2)
                                                        AS product_revenue,
    round(sum(CASE WHEN line_type = 'shipping' THEN line_revenue ELSE 0 END), 2)
                                                        AS shipping_revenue
FROM {{ ref('stg_transactions') }}
GROUP BY invoice_no
