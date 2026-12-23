-- SQLite 3.25+: rank artists by invoiced track revenue.
-- Revenue excludes tax and is based on invoice line unit price, not catalog price.
WITH artist_revenue AS (
 SELECT a.ArtistId, a.Name, SUM(il.UnitPrice * il.Quantity) AS revenue
 FROM Artist a JOIN Album b ON b.ArtistId=a.ArtistId
 JOIN Track t ON t.AlbumId=b.AlbumId
 JOIN InvoiceLine il ON il.TrackId=t.TrackId
 GROUP BY a.ArtistId,a.Name
)
SELECT ArtistId, Name, ROUND(revenue,2) AS revenue,
       DENSE_RANK() OVER (ORDER BY revenue DESC) AS revenue_rank,
       ROUND(100.0*revenue/NULLIF(SUM(revenue) OVER (),0),2) AS share_pct
FROM artist_revenue ORDER BY revenue_rank, ArtistId;
