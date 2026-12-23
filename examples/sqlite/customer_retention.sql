-- SQLite: monthly cohort retention using distinct purchasing customers.
-- Month zero is the customer's first observed purchase, not signup.
WITH purchases AS (
  SELECT DISTINCT CustomerId, strftime('%Y-%m', InvoiceDate) AS month
  FROM Invoice WHERE InvoiceDate IS NOT NULL
), cohorts AS (
  SELECT CustomerId, MIN(month) AS cohort FROM purchases GROUP BY CustomerId
), sizes AS (
  SELECT cohort, COUNT(*) AS customers FROM cohorts GROUP BY cohort
), activity AS (
  SELECT c.cohort,
         (CAST(substr(p.month,1,4) AS INTEGER)-CAST(substr(c.cohort,1,4) AS INTEGER))*12
         + CAST(substr(p.month,6,2) AS INTEGER)-CAST(substr(c.cohort,6,2) AS INTEGER) AS month_offset,
         COUNT(*) AS active
  FROM purchases p JOIN cohorts c USING(CustomerId)
  GROUP BY c.cohort, month_offset
)
SELECT a.cohort, a.month_offset, a.active, s.customers,
       ROUND(100.0*a.active/s.customers,2) AS retention_pct
FROM activity a JOIN sizes s USING(cohort)
ORDER BY a.cohort, a.month_offset;
-- Missing months have no observed purchasers; incomplete final months may be censored.
