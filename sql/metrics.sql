-- The two outcome rates deliberately use different denominators.
CREATE TEMP VIEW outcome AS
SELECT f.*,
    dep_del15 IS NOT NULL AS delay_known,
    cancelled = 0 AND dep_del15 IS NULL AS delay_missing,
    dep_del15 IS 1 AS late_15,
    CASE
        WHEN hour < 6 THEN '00:00-05:59'
        WHEN hour < 10 THEN '06:00-09:59'
        WHEN hour < 16 THEN '10:00-15:59'
        WHEN hour < 20 THEN '16:00-19:59'
        ELSE '20:00-23:59'
    END AS window
FROM flights AS f;

CREATE TEMP VIEW airport_totals AS
SELECT origin, COUNT(*) AS scheduled, SUM(cancelled) AS cancelled,
    SUM(delay_known) AS delay_known, SUM(delay_missing) AS delay_missing,
    SUM(late_15) AS late_15
FROM outcome GROUP BY origin;

CREATE TEMP VIEW hourly_totals AS
WITH RECURSIVE
    weekdays(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM weekdays WHERE n < 7),
    hours(n) AS (SELECT 0 UNION ALL SELECT n+1 FROM hours WHERE n < 23),
    airports(code) AS (VALUES ('EWR'), ('JFK'), ('LGA')),
    rollup AS (
        SELECT origin, weekday, hour, COUNT(*) AS scheduled, SUM(cancelled) AS cancelled,
            SUM(delay_known) AS delay_known, SUM(delay_missing) AS delay_missing,
            SUM(late_15) AS late_15
        FROM outcome GROUP BY origin, weekday, hour
    )
SELECT a.code AS origin, d.n AS weekday, h.n AS hour,
    COALESCE(r.scheduled, 0) AS scheduled, COALESCE(r.cancelled, 0) AS cancelled,
    COALESCE(r.delay_known, 0) AS delay_known, COALESCE(r.delay_missing, 0) AS delay_missing,
    COALESCE(r.late_15, 0) AS late_15
FROM airports a CROSS JOIN weekdays d CROSS JOIN hours h
LEFT JOIN rollup r ON r.origin = a.code AND r.weekday = d.n AND r.hour = h.n;

CREATE TEMP VIEW window_totals AS
SELECT origin, window, COUNT(*) AS scheduled, SUM(cancelled) AS cancelled,
    SUM(delay_known) AS delay_known, SUM(delay_missing) AS delay_missing,
    SUM(late_15) AS late_15
FROM outcome GROUP BY origin, window;

CREATE TEMP VIEW monthly_window_totals AS
SELECT origin, SUBSTR(flight_date, 1, 7) AS month, window,
    COUNT(*) AS scheduled, SUM(cancelled) AS cancelled, SUM(delay_known) AS delay_known,
    SUM(delay_missing) AS delay_missing, SUM(late_15) AS late_15
FROM outcome GROUP BY origin, month, window;
