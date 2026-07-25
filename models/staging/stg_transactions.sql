-- materialized: table
-- description: Cleaned, typed and classified transaction lines. One row per invoice line.
--
-- This is the staging layer's whole job: make the source honest. It removes
-- exact duplicates, gives every column a real type, recovers missing product
-- names, and classifies each line as a product sale or one of the many things
-- this retailer books through the same table (postage, fees, discounts,
-- vouchers, stock corrections).
--
-- Nothing here is a business decision about what to *report* — those live in
-- the marts. This layer only decides what the row *is*.

WITH deduplicated AS (
    -- Rows identical on all eight columns, timestamp included, cannot be two
    -- separate events. 5,268 of them; the only rows this project deletes.
    SELECT DISTINCT * FROM {{ source('raw') }}
),

typed AS (
    SELECT
        trim(invoice_no)                       AS invoice_no,
        trim(stock_code)                       AS stock_code,
        nullif(trim(description), '')          AS description,
        quantity,
        invoice_date,
        unit_price,
        -- A customer id is an identifier, not a number you do arithmetic on.
        -- It arrives as DOUBLE only because the source needed room for NULLs.
        try_cast(customer_id AS INTEGER)       AS customer_id,
        trim(country)                          AS country
    FROM deduplicated
),

-- The stock code is the real product key, so a missing name can be recovered
-- from any other line carrying the same code.
description_ranked AS (
    SELECT
        stock_code,
        description,
        row_number() OVER (
            PARTITION BY stock_code ORDER BY count(*) DESC, description
        ) AS rn
    FROM typed
    WHERE description IS NOT NULL
    GROUP BY stock_code, description
),

description_lookup AS (
    SELECT stock_code, description FROM description_ranked WHERE rn = 1
),

resolved AS (
    SELECT
        t.* EXCLUDE (description),
        coalesce(t.description, l.description, 'UNKNOWN') AS description,
        (t.description IS NULL AND l.description IS NOT NULL) AS description_imputed
    FROM typed t
    LEFT JOIN description_lookup l USING (stock_code)
)

SELECT
    invoice_no,
    stock_code,
    description,
    description_imputed,
    quantity,
    invoice_date,
    unit_price,
    customer_id,
    country,

    -- A `C` prefix marks a cancellation. Kept, never deleted: dropping them
    -- inflates revenue, ignoring them makes units sold wrong.
    starts_with(invoice_no, 'C')                       AS is_cancellation,
    customer_id IS NULL                                AS is_guest,
    unit_price = 0                                     AS is_free,
    unit_price < 0                                     AS is_negative_price,
    round(quantity * unit_price, 2)                    AS line_revenue,

    CASE
        WHEN stock_code IN ('POST', 'DOT', 'C2')            THEN 'shipping'
        WHEN stock_code IN ('BANK CHARGES', 'AMAZONFEE')    THEN 'fee'
        WHEN upper(stock_code) IN ('M', 'B')                THEN 'adjustment'
        WHEN stock_code = 'D'                               THEN 'discount'
        WHEN stock_code IN ('S', 'PADS')                    THEN 'sample'
        WHEN stock_code = 'CRUK'                            THEN 'donation'
        WHEN starts_with(stock_code, 'gift_')               THEN 'voucher'
        WHEN starts_with(stock_code, 'DCGS')                THEN 'internal'
        -- Short free-text descriptions are staff notes for stock corrections
        -- ('damaged', 'check', 'thrown away', '?'). The length guard stops
        -- real product names such as 'FAUX FUR CHOCOLATE THROW' matching.
        WHEN length(description) <= 30
             AND regexp_matches(
                 lower(description),
                 'check|damage|lost|smash|crush|wet|rusty|mould|mildew|thrown away|missing|'
                 || 'found|adjust|wrong|incorrect|mystery|unsaleable|destroyed|faulty|broken|'
                 || 'test|counted|manual|sample|ebay|dotcom|amazon|sold as|reverse|smudge|\?'
             )                                              THEN 'adjustment'
        ELSE 'product'
    END                                                 AS line_type
FROM resolved
