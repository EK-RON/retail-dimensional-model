-- materialized: table
-- description: Order fact at invoice grain, for basket and order-frequency questions.
--
-- Grain: one row per invoice. A separate fact table rather than a view over
-- fct_sales, because "average basket value" computed from the line grain is a
-- classic fan-trap: it averages lines, not baskets.

SELECT
    row_number() OVER (ORDER BY i.ordered_at, i.invoice_no) AS order_key,
    CAST(strftime(i.ordered_at, '%Y%m%d') AS INTEGER)       AS date_key,
    coalesce(i.customer_id, -1)                             AS customer_key,
    c.country_key,
    i.invoice_no,
    i.ordered_at,
    i.n_lines,
    i.n_distinct_products,
    i.total_units,
    i.invoice_revenue,
    i.product_revenue,
    i.shipping_revenue,
    i.is_cancellation,
    i.is_guest,
    CASE WHEN i.product_revenue > 0 AND i.n_distinct_products > 0
         THEN round(i.product_revenue / i.n_distinct_products, 2) END AS revenue_per_product
FROM {{ ref('stg_invoices') }} i
LEFT JOIN {{ ref('dim_country') }} c ON c.country = i.country
