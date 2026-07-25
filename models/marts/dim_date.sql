-- materialized: table
-- description: Calendar dimension covering the transaction period, one row per day.
--
-- A generated calendar rather than SELECT DISTINCT on invoice dates: days with
-- no trading must still exist, otherwise a time series silently skips them and
-- every "average per day" is wrong.

WITH bounds AS (
    SELECT
        min(invoice_date::DATE) AS first_day,
        max(invoice_date::DATE) AS last_day
    FROM {{ ref('stg_transactions') }}
),

calendar AS (
    SELECT unnest(generate_series(
        (SELECT first_day FROM bounds),
        (SELECT last_day FROM bounds),
        INTERVAL 1 DAY
    ))::DATE AS date_day
)

SELECT
    CAST(strftime(date_day, '%Y%m%d') AS INTEGER)   AS date_key,
    date_day,
    year(date_day)                                  AS year,
    quarter(date_day)                               AS quarter,
    month(date_day)                                 AS month,
    monthname(date_day)                             AS month_name,
    strftime(date_day, '%Y-%m')                     AS year_month,
    week(date_day)                                  AS iso_week,
    dayofweek(date_day)                             AS day_of_week,
    dayname(date_day)                               AS day_name,
    dayofweek(date_day) IN (0, 6)                   AS is_weekend,
    -- The extract stops on 9 December 2011, so its final month holds nine days
    -- of sales against a full month of returns. Anything that trends by month
    -- must be able to exclude it, so the flag lives in the dimension rather
    -- than in a comment someone will miss.
    strftime(date_day, '%Y-%m') = (
        SELECT strftime(max(invoice_date), '%Y-%m') FROM {{ ref('stg_transactions') }}
    )                                               AS is_partial_month
FROM calendar
