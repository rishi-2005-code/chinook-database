-- SQLite: report invoices whose stored totals disagree with line extensions.
-- A half-cent tolerance handles floating point noise; values are sample data.
SELECT i.InvoiceId, i.Total AS stored_total,
       ROUND(COALESCE(SUM(l.UnitPrice * l.Quantity), 0), 2) AS line_total,
       COUNT(l.InvoiceLineId) AS line_count
FROM Invoice i LEFT JOIN InvoiceLine l ON i.InvoiceId = l.InvoiceId
GROUP BY i.InvoiceId, i.Total
HAVING COUNT(l.InvoiceLineId) = 0
    OR ABS(i.Total - COALESCE(SUM(l.UnitPrice * l.Quantity), 0)) >= 0.005
ORDER BY i.InvoiceId;
