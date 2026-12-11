# SQLite analytics examples

Install these optional views after creating a Chinook SQLite database. The views do not change the source data or generated schema.

```sh
sqlite3 Chinook.sqlite < ChinookDatabase/DataSources/Chinook_Sqlite.sql
sqlite3 Chinook.sqlite < analytics/sqlite_views.sql
sqlite3 -header -column Chinook.sqlite 'SELECT * FROM AnalyticsMonthlySales ORDER BY SalesMonth;'
python3 -m unittest discover -s analytics -p 'test_*.py' -v
```

| View | Grain | Revenue basis |
| --- | --- | --- |
| AnalyticsInvoiceReconciliation | one row per invoice | invoice total vs. sum of lines |
| AnalyticsCustomerLifetime | one row per customer, including non-buyers | invoice totals |
| AnalyticsMonthlySales | one row per recorded month | invoice totals |
| AnalyticsGenreSales | one row per genre represented in the track catalog, including null genres | line prices × quantities |

Amounts are integer cents, assuming the sample dataset's two-decimal prices; divide by 100.0 for display. Invoice totals and line revenue are intentionally distinct measures. If edited data no longer reconciles, genre sales may not sum to invoice revenue. Months without invoices are not materialized; dates should follow Chinook's ISO-style timestamp format. A genre without catalog tracks is not represented. These are SQLite-specific examples, not replacements for the generated multi-engine scripts.

## Run a report without installing views

From the repository root, run `python3 analytics/report.py --help` for the report names. Run `python3 analytics/report.py customers --limit 10` for the highest-spending customers. Every report has a stable row order. The optional `--db` argument selects an existing SQLite file.

Monthly reports accept inclusive `--from-month YYYY-MM` and `--to-month YYYY-MM` filters. Either end can be omitted. On the retention report these filter activity month, so acquisition dates and cohort sizes still reflect the full history.

Use `--format json` for an array of records or `--format jsonl` for one record per line. Both formats retain numbers and nulls and stream rows as the query returns them. CSV is the default and writes a header even for empty results.

## Questions to explore

```sql
-- Highest-spending customers (stable tie-break).
SELECT CustomerId, FirstName, LastName, RevenueCents / 100.0 AS Revenue
FROM AnalyticsCustomerLifetime
ORDER BY RevenueCents DESC, CustomerId LIMIT 10;

-- Audit discrepancies, including invoices with no lines.
SELECT * FROM AnalyticsInvoiceReconciliation
WHERE DifferenceCents <> 0 OR LineCount = 0;

-- Catalog conversion by genre.
SELECT GenreName, SoldTracks, CatalogTracks,
       ROUND(100.0 * SoldTracks / NULLIF(CatalogTracks,0), 2) AS SoldPct
FROM AnalyticsGenreSales ORDER BY SoldPct DESC, GenreId;

-- Revenue change vs. preceding recorded month (not necessarily calendar-adjacent).
WITH monthly AS (
    SELECT SalesMonth, RevenueCents,
           LAG(RevenueCents) OVER (ORDER BY SalesMonth) AS PreviousCents
    FROM AnalyticsMonthlySales
)
SELECT SalesMonth, RevenueCents / 100.0 AS Revenue,
       ROUND(100.0 * (RevenueCents - PreviousCents) / NULLIF(PreviousCents,0), 2) AS ChangePct
FROM monthly ORDER BY SalesMonth;
```

Installation is repeatable. To update view definitions in a modified copy, drop all installed Analytics views first, then rerun the SQL. The tests use fresh in-memory databases for both SQLite primary-key variants.

## Customer retention

`AnalyticsCustomerRetention` groups customers by their first invoice month and counts distinct active customers in each observed later month. Month offset zero is the acquisition month; multiple invoices do not inflate retention. Months with no activity are omitted rather than represented by zero. Query `SELECT * FROM AnalyticsCustomerRetention ORDER BY CohortMonth, MonthOffset;`. Drop this view too when replacing analytics definitions.

## Calendar-aligned revenue

`AnalyticsCalendarSales` fills missing months within the observed range with zero counts and zero revenue. It excludes invalid dates and returns no rows when there are no valid dates. Use it instead of `AnalyticsMonthlySales` in a LAG query for consecutive calendar-month comparisons. Percentage change from zero revenue is undefined (use NULLIF). The source database is unchanged.

## Artist performance

`AnalyticsArtistSales` reports album and track counts, tracks with invoice lines, units sold and line-item revenue in cents for each artist, including artists without albums or sales. Tracks without an album are excluded because they cannot be attributed to an artist. For best sellers, run `SELECT * FROM AnalyticsArtistSales ORDER BY RevenueCents DESC, ArtistId LIMIT 10;`. The aggregation does not multiply catalog counts when a track is purchased repeatedly.

## Billing geography

`AnalyticsBillingCountrySales` aggregates invoice revenue in cents, units, invoice counts, distinct purchasing customers and invoices with mismatched line totals by billing country. Blank and missing billing countries share a NULL group. It uses the invoice's historical address rather than the customer's current profile. Customer counts are distinct within each country and should not be summed to obtain a global distinct count.

## New versus returning customers

`AnalyticsMonthlyCustomerMix` distinguishes first-purchase-month customers from customers acquired in an earlier month, counting each active customer once per month. Empty months have zero customer counts and a NULL returning percentage. Only valid invoice months participate; acquisition is based on the earliest recorded purchase, not necessarily the customer's true first-ever purchase.

## Invoice audit

Run `python3 analytics/report.py invoice-exceptions --fail-on-findings` to check invoices for missing lines or mismatched totals. Both flags can apply. A positive difference means the invoice header exceeds the sum of its lines. The command emits the findings and exits with status 1 when the flag is set and any are present. Status 0 means the report succeeded and status 2 indicates a command or database error.

## Monthly revenue trends

`revenue-trend` includes the previous calendar month's invoice revenue, absolute and percentage change, and the trailing three-calendar-month total in cents. Missing months within the observed history count as zero. The rolling total starts in the third month, and growth from zero has a null percentage. Month filters preserve the history used in these calculations. This view requires SQLite 3.25 or newer for window functions.

## Track performance

Run `python3 analytics/report.py tracks --limit 20` for the 20 highest-grossing tracks. The report includes the current catalog price, distinct invoices, distinct purchasing customers and units sold. Revenue uses prices recorded on invoice lines. Unsold tracks appear with zero sales.

## Playlist coverage

`playlists` measures how many tracks in each playlist have sold and sums the historical sales of its member tracks. The same track can appear in several playlists, so totals overlap. Chinook records playlist membership and purchases separately and cannot attribute a purchase to a playlist. Empty playlists have zero tracks and a null coverage percentage.

## Tracks bought together

`track-pairs --limit 20` ranks unordered track pairs by the number of invoices containing both. A track appearing on several lines of one invoice counts once. For example, `PctAAlsoB` is the percentage of invoices containing track A that also contain B. Compare this percentage with `PairInvoices` to see how many baskets support the result.

## Support portfolios

`support-portfolios` groups customers by their currently assigned representative and includes a separate row for unassigned customers when present. It counts all assigned customers, purchasing customers, invoices, units and lifetime invoice revenue. Reassigning a customer moves their entire history to the new portfolio. Employees with no assigned customers have no portfolio row.

## Retention matrix

Use `retention-calendar` to build a cohort heat map. Each cohort has one row per calendar month from its acquisition through the latest valid invoice month anywhere in the database. Inactive months within that interval have zero active customers. Later months have no rows because the sample has no further observations. `retention` still returns only months with activity.

## Save an export

`python3 analytics/report.py artists --format json --output artists.json` publishes a complete UTF-8 export at a new path. Existing files are preserved, including when two exports race for the same name. The destination directory must exist and its filesystem must support hard links. Omit `--output` to stream to standard output.

## Verify report parity

Run `python3 -m unittest discover -s analytics -p 'test_*.py' -v` from the repository root. The suite compares the full ordered CSV output of every command with installed SQL views across both packaged databases and both databases rebuilt from their SQL scripts. Additional fixtures cover gaps in sales history, repeated lines, empty playlists and inconsistent invoices.

## Album performance

Use `python3 analytics/report.py albums --limit 10` to rank albums by historical line revenue. Each row counts catalog tracks and tracks with a sale. Empty albums remain visible. Tracks with no assigned album are excluded.

## Media formats

Use `python3 analytics/report.py media-types` to compare catalog size, total playing time in milliseconds, units purchased and line revenue across formats. Playing time counts each catalog track once.

## Basket size distribution

Run `python3 analytics/report.py basket-sizes` to see how many invoices contain each number of distinct tracks. Repeated lines and multiple units of the same track count as one selection. The zero-track bucket includes invoices with no lines, and revenue uses invoice totals.

## Days between purchases

Run `python3 analytics/report.py purchase-intervals --from-month 2010-01` to measure gaps between distinct purchase dates per customer. Each customer's first recorded day has a null interval. The preceding purchase can fall before the requested month range.

## Order value distribution

Run `python3 analytics/report.py order-values` for monthly minimum, median, mean and maximum invoice totals in cents. The median averages the two middle invoices in an even-sized month and can include half a cent. Only months with dated invoices appear.

## Historical and current prices

Use `python3 analytics/report.py price-variance` to find tracks sold at prices different from their current catalog price. Net variance multiplies each price difference by the units on that line. A zero net variance can include offsetting sales above and below today's price.

## Year-over-year revenue

Run `python3 analytics/report.py year-over-year` to compare each month with the same calendar month a year earlier. A missing month within the recorded history contributes zero revenue. A comparison outside the observed range yields null, as does percentage growth from zero.

## Second purchase conversion

Run `python3 analytics/report.py second-purchases --from-month 2010-01` to follow buyers acquired in or after a given month. The report identifies each buyer's second dated invoice and the calendar days it took. Same-day repeat invoices take zero days. A buyer with one dated invoice has a null second purchase.

## Customer revenue concentration

Use `python3 analytics/report.py revenue-concentration` to find how many purchasing customers account for a given share of invoice revenue. Customers with equal lifetime spend enter together. Each row gives the cumulative customer count and cumulative revenue percentage through that spending tier.

## Tab-separated exports

Run `python3 analytics/report.py albums --format tsv --output albums.tsv` for a tab-delimited export with column headers. Fields containing tabs, quotes or line breaks are quoted so a tabular reader can recover the original text.

## Page through results

Use `python3 analytics/report.py tracks --limit 20 --offset 20` for the second page of a stable ranking. Offsets count rows after all report filters. Keep the source database fixed between page requests. Audit exit checks require an offset of zero.

## Choose output columns

Use `python3 analytics/report.py tracks --column TrackName --column TrackId --limit 5` to export just the track names and IDs of the five highest-grossing tracks. Repeat `--column` in the desired order using names from the CSV header. The report keeps its original sorting and filtering.

## Compressed exports

Use `python3 analytics/report.py tracks --format jsonl --output tracks.jsonl.gz` to stream a compressed export to disk. The `.gz` suffix selects gzip for any output format. The completed export appears at the destination only after compression finishes. Existing files are preserved.
