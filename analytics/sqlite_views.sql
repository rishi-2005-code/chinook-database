-- Optional analytics views for Chinook SQLite 1.4.x.
-- Run after creating the base schema; no sample rows or generated files change.
-- Amounts use integer cents (Chinook prices have two decimal places).
BEGIN;
CREATE VIEW IF NOT EXISTS AnalyticsInvoiceReconciliation AS
WITH line_totals AS (
    SELECT InvoiceId, COUNT(*) AS LineCount, SUM(Quantity) AS Units,
           SUM(CAST(ROUND(UnitPrice * 100) AS INTEGER) * Quantity) AS LineCents
    FROM InvoiceLine GROUP BY InvoiceId
)
SELECT i.InvoiceId, i.CustomerId, i.InvoiceDate,
       CAST(ROUND(i.Total * 100) AS INTEGER) AS InvoiceCents,
       COALESCE(l.LineCents, 0) AS LineCents,
       CAST(ROUND(i.Total * 100) AS INTEGER) - COALESCE(l.LineCents, 0) AS DifferenceCents,
       COALESCE(l.LineCount, 0) AS LineCount, COALESCE(l.Units, 0) AS Units
FROM Invoice i LEFT JOIN line_totals l ON l.InvoiceId = i.InvoiceId;

CREATE VIEW IF NOT EXISTS AnalyticsCustomerLifetime AS
SELECT c.CustomerId, c.FirstName, c.LastName, c.Country,
       COUNT(i.InvoiceId) AS InvoiceCount,
       COALESCE(SUM(i.InvoiceCents), 0) AS RevenueCents,
       COALESCE(SUM(i.Units), 0) AS Units,
       MIN(i.InvoiceDate) AS FirstPurchase,
       MAX(i.InvoiceDate) AS LastPurchase
FROM Customer c LEFT JOIN AnalyticsInvoiceReconciliation i ON c.CustomerId = i.CustomerId
GROUP BY c.CustomerId, c.FirstName, c.LastName, c.Country;

CREATE VIEW IF NOT EXISTS AnalyticsMonthlySales AS
SELECT strftime('%Y-%m', InvoiceDate) AS SalesMonth,
       COUNT(*) AS InvoiceCount, COUNT(DISTINCT CustomerId) AS CustomerCount,
       SUM(InvoiceCents) AS RevenueCents, SUM(Units) AS Units
FROM AnalyticsInvoiceReconciliation
GROUP BY strftime('%Y-%m', InvoiceDate);

CREATE VIEW IF NOT EXISTS AnalyticsGenreSales AS
SELECT t.GenreId, COALESCE(g.Name, '(Unclassified)') AS GenreName,
       COUNT(DISTINCT t.TrackId) AS CatalogTracks,
       COUNT(DISTINCT CASE WHEN l.InvoiceLineId IS NOT NULL THEN t.TrackId END) AS SoldTracks,
       COALESCE(SUM(l.Quantity), 0) AS Units,
       COALESCE(SUM(CAST(ROUND(l.UnitPrice * 100) AS INTEGER) * l.Quantity), 0) AS RevenueCents
FROM Track t
LEFT JOIN Genre g ON g.GenreId = t.GenreId
LEFT JOIN InvoiceLine l ON l.TrackId = t.TrackId
GROUP BY t.GenreId, g.Name;
-- One row per acquisition cohort and observed activity month.
CREATE VIEW IF NOT EXISTS AnalyticsCustomerRetention AS
WITH activity AS (
    SELECT DISTINCT CustomerId, strftime('%Y-%m', InvoiceDate) AS ActivityMonth
    FROM Invoice WHERE strftime('%Y-%m', InvoiceDate) IS NOT NULL
), acquisition AS (
    SELECT CustomerId, MIN(ActivityMonth) AS CohortMonth FROM activity GROUP BY CustomerId
), sizes AS (
    SELECT CohortMonth, COUNT(*) AS CohortSize FROM acquisition GROUP BY CohortMonth
)
SELECT a.CohortMonth, t.ActivityMonth,
       (CAST(substr(t.ActivityMonth,1,4) AS INTEGER)-CAST(substr(a.CohortMonth,1,4) AS INTEGER))*12
       + CAST(substr(t.ActivityMonth,6,2) AS INTEGER)-CAST(substr(a.CohortMonth,6,2) AS INTEGER) AS MonthOffset,
       s.CohortSize, COUNT(*) AS ActiveCustomers,
       ROUND(100.0 * COUNT(*) / s.CohortSize, 2) AS RetentionPct
FROM activity t JOIN acquisition a ON a.CustomerId=t.CustomerId
JOIN sizes s ON s.CohortMonth=a.CohortMonth
GROUP BY a.CohortMonth,t.ActivityMonth,s.CohortSize;
-- Calendar-aligned sales with zero-activity months within the observed range.
CREATE VIEW IF NOT EXISTS AnalyticsCalendarSales AS
WITH RECURSIVE bounds AS (
    SELECT MIN(SalesMonth) AS FirstMonth, MAX(SalesMonth) AS LastMonth
    FROM AnalyticsMonthlySales WHERE SalesMonth IS NOT NULL
), months(SalesMonth) AS (
    SELECT FirstMonth FROM bounds WHERE FirstMonth IS NOT NULL
    UNION ALL
    SELECT strftime('%Y-%m', date(m.SalesMonth || '-01', '+1 month'))
    FROM months m CROSS JOIN bounds b WHERE m.SalesMonth < b.LastMonth
)
SELECT m.SalesMonth, COALESCE(s.InvoiceCount,0) AS InvoiceCount,
       COALESCE(s.CustomerCount,0) AS CustomerCount,
       COALESCE(s.RevenueCents,0) AS RevenueCents, COALESCE(s.Units,0) AS Units
FROM months m LEFT JOIN AnalyticsMonthlySales s ON s.SalesMonth=m.SalesMonth;
-- Artist catalog and sales: count each track once, including unsold artists.
CREATE VIEW IF NOT EXISTS AnalyticsArtistSales AS
WITH track_sales AS (
    SELECT TrackId, SUM(Quantity) AS Units,
           SUM(CAST(ROUND(UnitPrice*100) AS INTEGER)*Quantity) AS RevenueCents
    FROM InvoiceLine GROUP BY TrackId
)
SELECT ar.ArtistId, ar.Name AS ArtistName,
       COUNT(DISTINCT al.AlbumId) AS Albums,
       COUNT(t.TrackId) AS CatalogTracks,
       COUNT(s.TrackId) AS SoldTracks,
       COALESCE(SUM(s.Units),0) AS Units,
       COALESCE(SUM(s.RevenueCents),0) AS RevenueCents
FROM Artist ar
LEFT JOIN Album al ON al.ArtistId=ar.ArtistId
LEFT JOIN Track t ON t.AlbumId=al.AlbumId
LEFT JOIN track_sales s ON s.TrackId=t.TrackId
GROUP BY ar.ArtistId, ar.Name;
-- Billing geography uses invoice addresses rather than mutable customer profiles.
CREATE VIEW IF NOT EXISTS AnalyticsBillingCountrySales AS
SELECT NULLIF(TRIM(i.BillingCountry),'') AS BillingCountry,
       COUNT(*) AS InvoiceCount,
       COUNT(DISTINCT i.CustomerId) AS CustomerCount,
       SUM(r.InvoiceCents) AS RevenueCents,
       SUM(r.Units) AS Units,
       SUM(CASE WHEN r.DifferenceCents <> 0 THEN 1 ELSE 0 END) AS MismatchedInvoices
FROM Invoice i JOIN AnalyticsInvoiceReconciliation r ON r.InvoiceId=i.InvoiceId
GROUP BY NULLIF(TRIM(i.BillingCountry),'');
-- Distinguish newly acquired customers from returning customers each month.
CREATE VIEW IF NOT EXISTS AnalyticsMonthlyCustomerMix AS
WITH activity AS (
    SELECT DISTINCT CustomerId, strftime('%Y-%m', InvoiceDate) AS SalesMonth
    FROM Invoice WHERE strftime('%Y-%m', InvoiceDate) IS NOT NULL
), acquisition AS (
    SELECT CustomerId, MIN(SalesMonth) AS FirstMonth
    FROM activity GROUP BY CustomerId
), mix AS (
    SELECT a.SalesMonth,
           SUM(CASE WHEN a.SalesMonth=c.FirstMonth THEN 1 ELSE 0 END) AS NewCustomers,
           SUM(CASE WHEN a.SalesMonth>c.FirstMonth THEN 1 ELSE 0 END) AS ReturningCustomers
    FROM activity a JOIN acquisition c ON a.CustomerId=c.CustomerId
    GROUP BY a.SalesMonth
)
SELECT s.SalesMonth,
       COALESCE(m.NewCustomers,0) AS NewCustomers,
       COALESCE(m.ReturningCustomers,0) AS ReturningCustomers,
       s.CustomerCount AS ActiveCustomers,
       CASE WHEN s.CustomerCount>0 THEN ROUND(100.0*m.ReturningCustomers/s.CustomerCount,2) END AS ReturningPct
FROM AnalyticsCalendarSales s LEFT JOIN mix m ON m.SalesMonth=s.SalesMonth;
CREATE VIEW IF NOT EXISTS AnalyticsInvoiceExceptions AS
SELECT InvoiceId, CustomerId, InvoiceDate, InvoiceCents, LineCents, DifferenceCents,
       LineCount = 0 AS MissingLines,
       DifferenceCents <> 0 AS TotalMismatch
FROM AnalyticsInvoiceReconciliation
WHERE LineCount = 0 OR DifferenceCents <> 0;
CREATE VIEW IF NOT EXISTS AnalyticsRevenueTrend AS
WITH history AS (
    SELECT SalesMonth, RevenueCents,
           LAG(RevenueCents) OVER (ORDER BY SalesMonth) AS PreviousCents,
           COUNT(*) OVER trailing AS MonthsInWindow,
           SUM(RevenueCents) OVER trailing AS TrailingCents
    FROM AnalyticsCalendarSales
    WINDOW trailing AS (ORDER BY SalesMonth ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
)
SELECT SalesMonth, RevenueCents, PreviousCents,
       RevenueCents - PreviousCents AS ChangeCents,
       ROUND(100.0 * (RevenueCents - PreviousCents) / NULLIF(PreviousCents, 0), 2) AS ChangePct,
       CASE WHEN MonthsInWindow = 3 THEN TrailingCents END AS Rolling3MonthCents
FROM history;
CREATE VIEW IF NOT EXISTS AnalyticsTrackSales AS
WITH sales AS (
    SELECT l.TrackId, COUNT(DISTINCT l.InvoiceId) AS InvoiceCount,
           COUNT(DISTINCT i.CustomerId) AS PurchasingCustomers, SUM(l.Quantity) AS Units,
           SUM(CAST(ROUND(l.UnitPrice * 100) AS INTEGER) * l.Quantity) AS RevenueCents
    FROM InvoiceLine l JOIN Invoice i USING (InvoiceId)
    GROUP BY l.TrackId
)
SELECT t.TrackId, t.Name AS TrackName, t.AlbumId, t.GenreId,
       CAST(ROUND(t.UnitPrice * 100) AS INTEGER) AS CatalogPriceCents,
       COALESCE(s.InvoiceCount, 0) AS InvoiceCount,
       COALESCE(s.PurchasingCustomers, 0) AS PurchasingCustomers,
       COALESCE(s.Units, 0) AS Units, COALESCE(s.RevenueCents, 0) AS RevenueCents
FROM Track t LEFT JOIN sales s USING (TrackId);
CREATE VIEW IF NOT EXISTS AnalyticsPlaylistCoverage AS
SELECT p.PlaylistId, p.Name AS PlaylistName, COUNT(t.TrackId) AS CatalogTracks,
       COUNT(CASE WHEN t.InvoiceCount > 0 THEN 1 END) AS SoldTracks,
       ROUND(100.0 * COUNT(CASE WHEN t.InvoiceCount > 0 THEN 1 END)
                   / NULLIF(COUNT(t.TrackId), 0), 2) AS SoldTrackPct,
       COALESCE(SUM(t.Units), 0) AS TrackUnits,
       COALESCE(SUM(t.RevenueCents), 0) AS TrackRevenueCents
FROM Playlist p
LEFT JOIN PlaylistTrack pt ON pt.PlaylistId = p.PlaylistId
LEFT JOIN AnalyticsTrackSales t ON t.TrackId = pt.TrackId
GROUP BY p.PlaylistId, p.Name;
CREATE VIEW IF NOT EXISTS AnalyticsTrackPairs AS
WITH basket AS (
    SELECT DISTINCT InvoiceId, TrackId FROM InvoiceLine
), frequency AS (
    SELECT TrackId, COUNT(*) AS Invoices FROM basket GROUP BY TrackId
), pairs AS (
    SELECT a.TrackId AS TrackAId, b.TrackId AS TrackBId, COUNT(*) AS PairInvoices
    FROM basket a JOIN basket b ON b.InvoiceId = a.InvoiceId AND b.TrackId > a.TrackId
    GROUP BY a.TrackId, b.TrackId
)
SELECT p.TrackAId, a.Name AS TrackAName, p.TrackBId, b.Name AS TrackBName,
       p.PairInvoices, fa.Invoices AS TrackAInvoices, fb.Invoices AS TrackBInvoices,
       ROUND(100.0 * p.PairInvoices / fa.Invoices, 2) AS PctAAlsoB,
       ROUND(100.0 * p.PairInvoices / fb.Invoices, 2) AS PctBAlsoA
FROM pairs p JOIN Track a ON a.TrackId = p.TrackAId JOIN Track b ON b.TrackId = p.TrackBId
JOIN frequency fa ON fa.TrackId = p.TrackAId JOIN frequency fb ON fb.TrackId = p.TrackBId;
CREATE VIEW IF NOT EXISTS AnalyticsSupportPortfolios AS
SELECT c.SupportRepId, e.FirstName AS RepFirstName, e.LastName AS RepLastName,
       COUNT(*) AS AssignedCustomers,
       COUNT(CASE WHEN s.InvoiceCount > 0 THEN 1 END) AS PurchasingCustomers,
       SUM(s.InvoiceCount) AS InvoiceCount, SUM(s.RevenueCents) AS RevenueCents,
       SUM(s.Units) AS Units
FROM Customer c JOIN AnalyticsCustomerLifetime s USING (CustomerId)
LEFT JOIN Employee e ON e.EmployeeId = c.SupportRepId
GROUP BY c.SupportRepId, e.FirstName, e.LastName;
CREATE VIEW IF NOT EXISTS AnalyticsRetentionCalendar AS
WITH cohorts AS (
    SELECT CohortMonth, CohortSize FROM AnalyticsCustomerRetention WHERE MonthOffset = 0
)
SELECT c.CohortMonth, m.SalesMonth AS ActivityMonth,
       ROW_NUMBER() OVER (PARTITION BY c.CohortMonth ORDER BY m.SalesMonth) - 1 AS MonthOffset,
       c.CohortSize, COALESCE(r.ActiveCustomers, 0) AS ActiveCustomers,
       COALESCE(r.RetentionPct, 0.0) AS RetentionPct
FROM cohorts c JOIN AnalyticsCalendarSales m ON m.SalesMonth >= c.CohortMonth
LEFT JOIN AnalyticsCustomerRetention r
       ON r.CohortMonth = c.CohortMonth AND r.ActivityMonth = m.SalesMonth;
CREATE VIEW IF NOT EXISTS AnalyticsAlbumSales AS
SELECT a.AlbumId, a.Title, a.ArtistId, COUNT(t.TrackId) AS CatalogTracks,
       COUNT(CASE WHEN t.InvoiceCount > 0 THEN 1 END) AS SoldTracks,
       COALESCE(SUM(t.Units), 0) AS Units, COALESCE(SUM(t.RevenueCents), 0) AS RevenueCents
FROM Album a LEFT JOIN AnalyticsTrackSales t USING (AlbumId)
GROUP BY a.AlbumId, a.Title, a.ArtistId;
CREATE VIEW IF NOT EXISTS AnalyticsMediaTypeSales AS
SELECT m.MediaTypeId, m.Name AS MediaTypeName, COUNT(t.TrackId) AS CatalogTracks,
       COALESCE(SUM(t.Milliseconds), 0) AS CatalogMilliseconds,
       COALESCE(SUM(s.Units), 0) AS Units, COALESCE(SUM(s.RevenueCents), 0) AS RevenueCents
FROM MediaType m LEFT JOIN Track t USING (MediaTypeId)
LEFT JOIN AnalyticsTrackSales s USING (TrackId)
GROUP BY m.MediaTypeId, m.Name;
CREATE VIEW IF NOT EXISTS AnalyticsBasketSizes AS
WITH baskets AS (
    SELECT i.InvoiceId, COUNT(DISTINCT l.TrackId) AS DistinctTracks
    FROM Invoice i LEFT JOIN InvoiceLine l USING (InvoiceId)
    GROUP BY i.InvoiceId
)
SELECT b.DistinctTracks, COUNT(*) AS InvoiceCount, SUM(r.Units) AS Units,
       SUM(r.InvoiceCents) AS RevenueCents
FROM baskets b JOIN AnalyticsInvoiceReconciliation r USING (InvoiceId)
GROUP BY b.DistinctTracks;
CREATE VIEW IF NOT EXISTS AnalyticsPurchaseIntervals AS
WITH days AS (
    SELECT DISTINCT CustomerId, date(InvoiceDate) AS PurchaseDay
    FROM Invoice WHERE date(InvoiceDate) IS NOT NULL
), history AS (
    SELECT CustomerId, PurchaseDay,
           LAG(PurchaseDay) OVER (PARTITION BY CustomerId ORDER BY PurchaseDay) AS PreviousDay
    FROM days
)
SELECT CustomerId, PurchaseDay, substr(PurchaseDay, 1, 7) AS PurchaseMonth, PreviousDay,
       CAST(julianday(PurchaseDay) - julianday(PreviousDay) AS INTEGER) AS DaysSincePurchase
FROM history;
CREATE VIEW IF NOT EXISTS AnalyticsMonthlyOrderValues AS
WITH orders AS (
    SELECT strftime('%Y-%m', InvoiceDate) AS SalesMonth, InvoiceCents
    FROM AnalyticsInvoiceReconciliation WHERE strftime('%Y-%m', InvoiceDate) IS NOT NULL
), ranked AS (
    SELECT SalesMonth, InvoiceCents,
           ROW_NUMBER() OVER (PARTITION BY SalesMonth ORDER BY InvoiceCents) AS Position,
           COUNT(*) OVER (PARTITION BY SalesMonth) AS OrdersInMonth
    FROM orders
)
SELECT SalesMonth, COUNT(*) AS InvoiceCount, MIN(InvoiceCents) AS MinCents,
       AVG(CASE WHEN Position BETWEEN (OrdersInMonth + 1) / 2 AND (OrdersInMonth + 2) / 2
                THEN InvoiceCents END) AS MedianCents,
       MAX(InvoiceCents) AS MaxCents, ROUND(AVG(InvoiceCents), 2) AS MeanCents
FROM ranked GROUP BY SalesMonth;
CREATE VIEW IF NOT EXISTS AnalyticsTrackPriceVariance AS
SELECT t.TrackId, t.Name AS TrackName, COUNT(*) AS DifferentlyPricedLines,
       SUM(l.Quantity) AS AffectedUnits,
       SUM((CAST(ROUND(l.UnitPrice * 100) AS INTEGER)
          - CAST(ROUND(t.UnitPrice * 100) AS INTEGER)) * l.Quantity) AS NetVarianceCents
FROM InvoiceLine l JOIN Track t USING (TrackId)
WHERE ROUND(l.UnitPrice * 100) <> ROUND(t.UnitPrice * 100)
GROUP BY t.TrackId, t.Name;
CREATE VIEW IF NOT EXISTS AnalyticsYearOverYearSales AS
WITH history AS (
    SELECT SalesMonth, RevenueCents,
           LAG(RevenueCents, 12) OVER (ORDER BY SalesMonth) AS PriorYearCents
    FROM AnalyticsCalendarSales
)
SELECT SalesMonth, RevenueCents, PriorYearCents, RevenueCents - PriorYearCents AS ChangeCents,
       ROUND(100.0 * (RevenueCents - PriorYearCents) / NULLIF(PriorYearCents, 0), 2) AS ChangePct
FROM history;
CREATE VIEW IF NOT EXISTS AnalyticsSecondPurchases AS
WITH purchases AS (
    SELECT CustomerId, InvoiceId, date(InvoiceDate) AS PurchaseDay,
           ROW_NUMBER() OVER (PARTITION BY CustomerId ORDER BY julianday(InvoiceDate), InvoiceId) AS Sequence
    FROM Invoice WHERE julianday(InvoiceDate) IS NOT NULL
), first_two AS (
    SELECT CustomerId, MIN(PurchaseDay) AS FirstDay,
           MAX(CASE WHEN Sequence = 2 THEN PurchaseDay END) AS SecondDay,
           MAX(CASE WHEN Sequence = 2 THEN InvoiceId END) AS SecondInvoiceId
    FROM purchases WHERE Sequence <= 2 GROUP BY CustomerId
)
SELECT CustomerId, FirstDay, substr(FirstDay, 1, 7) AS FirstMonth, SecondDay, SecondInvoiceId,
       CAST(julianday(SecondDay) - julianday(FirstDay) AS INTEGER) AS DaysToSecondInvoice
FROM first_two;
CREATE VIEW IF NOT EXISTS AnalyticsRevenueConcentration AS
WITH tiers AS (
    SELECT RevenueCents, COUNT(*) AS CustomersAtTier, SUM(RevenueCents) AS TierCents
    FROM AnalyticsCustomerLifetime WHERE InvoiceCount > 0 GROUP BY RevenueCents
), running AS (
    SELECT RevenueCents, CustomersAtTier,
           SUM(CustomersAtTier) OVER (ORDER BY RevenueCents DESC) AS CumulativeCustomers,
           SUM(TierCents) OVER (ORDER BY RevenueCents DESC) AS CumulativeCents,
           SUM(TierCents) OVER () AS TotalCents
    FROM tiers
)
SELECT RevenueCents, CustomersAtTier, CumulativeCustomers, CumulativeCents,
       ROUND(100.0 * CumulativeCents / NULLIF(TotalCents, 0), 2) AS CumulativeRevenuePct
FROM running;
COMMIT;
