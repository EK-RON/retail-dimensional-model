-- materialized: table
-- description: RFM scores and segments per identified customer, quintile-based.
--
-- Recency is measured from a snapshot one day after the last transaction in
-- the warehouse, not from today, so the table is reproducible: rebuilding it
-- next month must not silently move every customer a month further away.

WITH snapshot AS (
    SELECT max(invoice_date)::DATE + 1 AS as_of FROM {{ ref('fct_sales') }}
),

base AS (
    SELECT
        f.customer_key,
        date_diff('day', max(f.invoice_date)::DATE, (SELECT as_of FROM snapshot)) AS recency_days,
        count(DISTINCT f.invoice_no)                                    AS frequency,
        round(sum(f.line_revenue), 2)                                   AS monetary,
        min(f.invoice_date)                                             AS first_purchase_at,
        max(f.invoice_date)                                             AS last_purchase_at
    FROM {{ ref('fct_sales') }} f
    WHERE f.is_valid_sale
      AND f.customer_key <> -1     -- guests cannot be tracked over time
    GROUP BY f.customer_key
),

scored AS (
    SELECT
        *,
        round(monetary / nullif(frequency, 0), 2)                       AS avg_order_value,
        -- Recency is reversed: a small number of days is a good score.
        6 - ntile(5) OVER (ORDER BY recency_days)                       AS r_score,
        ntile(5) OVER (ORDER BY frequency, customer_key)                AS f_score,
        ntile(5) OVER (ORDER BY monetary)                               AS m_score
    FROM base
)

SELECT
    s.*,
    c.country,
    r_score + f_score + m_score                                         AS rfm_score,
    CASE
        WHEN r_score >= 4 AND f_score >= 4 THEN 'Champions'
        WHEN r_score >= 3 AND f_score >= 3 THEN 'Loyal'
        WHEN r_score >= 4 AND f_score <= 2 THEN 'New / Promising'
        WHEN r_score <= 2 AND f_score >= 4 THEN 'At risk'
        WHEN r_score <= 2 AND f_score <= 2 THEN 'Hibernating'
        ELSE 'Needs attention'
    END                                                                 AS segment
FROM scored s
JOIN {{ ref('dim_customer') }} c USING (customer_key)
