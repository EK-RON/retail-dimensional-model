-- materialized: table
-- description: Transaction fact at invoice-line grain, the star schema's centre.
--
-- Grain: one row per invoice line. Stated explicitly because the grain is the
-- single most important decision in a fact table, and every later question
-- ("can I count orders here?") is answered by it.
--
-- Degenerate dimension: invoice_no lives on the fact rather than in a
-- dimension of its own, because an invoice has no attributes that are not
-- already derivable from its lines.

SELECT
    row_number() OVER (ORDER BY t.invoice_date, t.invoice_no, t.stock_code) AS sales_key,

    -- Foreign keys
    CAST(strftime(t.invoice_date, '%Y%m%d') AS INTEGER)     AS date_key,
    coalesce(t.customer_id, -1)                             AS customer_key,
    p.product_key,
    c.country_key,

    -- Degenerate dimension
    t.invoice_no,
    t.stock_code,

    -- Measures
    t.quantity,
    t.unit_price,
    t.line_revenue,

    -- Flags carried onto the fact so filters do not need to re-derive them
    t.line_type,
    t.is_cancellation,
    t.is_guest,
    t.is_free,
    t.invoice_date,

    -- The one definition of a sale, shared by every downstream model
    (t.line_type = 'product'
     AND NOT t.is_cancellation
     AND t.quantity > 0
     AND t.unit_price > 0)                                  AS is_valid_sale
FROM {{ ref('stg_transactions') }} t
LEFT JOIN {{ ref('dim_product') }} p ON p.stock_code = t.stock_code
LEFT JOIN {{ ref('dim_country') }} c ON c.country    = t.country
