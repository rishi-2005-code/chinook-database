"""Verify optional analytics against both generated Chinook SQLite variants."""
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "ChinookDatabase" / "DataSources"
ANALYTICS = (ROOT / "analytics" / "sqlite_views.sql").read_text(encoding="utf-8")
VARIANTS = ("Chinook_Sqlite.sql", "Chinook_Sqlite_AutoIncrementPKs.sql")

class AnalyticsTests(unittest.TestCase):
    def databases(self):
        for variant in VARIANTS:
            with self.subTest(variant=variant):
                db = sqlite3.connect(":memory:")
                try:
                    db.executescript((DATA / variant).read_text(encoding="utf-8-sig"))
                    db.execute("PRAGMA foreign_keys=ON")
                    db.executescript(ANALYTICS)
                    yield db
                finally:
                    db.close()

    def one(self, db, query, params=()):
        return db.execute(query,params).fetchone()[0]

    def test_revenue_conservation(self):
        for db in self.databases():
            expected = self.one(db,"SELECT SUM(CAST(ROUND(Total*100) AS INTEGER)) FROM Invoice")
            self.assertGreater(expected,0)
            for view in ("AnalyticsCustomerLifetime","AnalyticsMonthlySales","AnalyticsGenreSales"):
                self.assertEqual(self.one(db,f"SELECT SUM(RevenueCents) FROM {view}"),expected,view)
            self.assertEqual(self.one(db,"SELECT COUNT(*) FROM AnalyticsInvoiceReconciliation WHERE DifferenceCents<>0"),0)

    def test_counts_not_multiplied_by_joins(self):
        for db in self.databases():
            self.assertEqual(self.one(db,"SELECT COUNT(*) FROM AnalyticsCustomerLifetime"),self.one(db,"SELECT COUNT(*) FROM Customer"))
            self.assertEqual(self.one(db,"SELECT SUM(InvoiceCount) FROM AnalyticsCustomerLifetime"),self.one(db,"SELECT COUNT(*) FROM Invoice"))
            self.assertEqual(self.one(db,"SELECT SUM(InvoiceCount) FROM AnalyticsMonthlySales"),self.one(db,"SELECT COUNT(*) FROM Invoice"))
            self.assertEqual(self.one(db,"SELECT SUM(CatalogTracks) FROM AnalyticsGenreSales"),self.one(db,"SELECT COUNT(*) FROM Track"))
            expected = self.one(db,"SELECT SUM(Quantity) FROM InvoiceLine")
            for view in ("AnalyticsCustomerLifetime","AnalyticsMonthlySales","AnalyticsGenreSales"):
                self.assertEqual(self.one(db,f"SELECT SUM(Units) FROM {view}"),expected,view)

    def test_customer_without_purchases(self):
        for db in self.databases():
            db.execute("INSERT INTO Customer(CustomerId,FirstName,LastName,Email) VALUES(9999,'Zero','Purchases','test@example.invalid')")
            row = db.execute("SELECT InvoiceCount,RevenueCents,Units,FirstPurchase,LastPurchase FROM AnalyticsCustomerLifetime WHERE CustomerId=9999").fetchone()
            self.assertEqual(row,(0,0,0,None,None))

    def test_empty_and_mismatched_invoice(self):
        for db in self.databases():
            customer = self.one(db,"SELECT MIN(CustomerId) FROM Customer")
            track = self.one(db,"SELECT MIN(TrackId) FROM Track")
            db.execute("INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total) VALUES(9999,?,'2030-01-01 00:00:00',1.00)",(customer,))
            self.assertEqual(db.execute("SELECT LineCount,LineCents,DifferenceCents FROM AnalyticsInvoiceReconciliation WHERE InvoiceId=9999").fetchone(),(0,0,100))
            db.execute("INSERT INTO InvoiceLine(InvoiceLineId,InvoiceId,TrackId,UnitPrice,Quantity) VALUES(9999,9999,?,0.29,3)",(track,))
            self.assertEqual(db.execute("SELECT Units,LineCents,DifferenceCents FROM AnalyticsInvoiceReconciliation WHERE InvoiceId=9999").fetchone(),(3,87,13))

    def test_null_genre_and_unsold_track(self):
        for db in self.databases():
            media = self.one(db,"SELECT MIN(MediaTypeId) FROM MediaType")
            db.execute("INSERT INTO Track(TrackId,Name,MediaTypeId,Milliseconds,UnitPrice) VALUES(9999,'Unclassified test',?,1000,0.99)",(media,))
            self.assertEqual(self.one(db,"SELECT CatalogTracks FROM AnalyticsGenreSales WHERE GenreId IS NULL"),self.one(db,"SELECT COUNT(*) FROM Track WHERE GenreId IS NULL"))
            self.assertEqual(self.one(db,"SELECT GenreName FROM AnalyticsGenreSales WHERE GenreId IS NULL"),"(Unclassified)")
            self.assertLess(self.one(db,"SELECT SoldTracks FROM AnalyticsGenreSales WHERE GenreId IS NULL"),self.one(db,"SELECT CatalogTracks FROM AnalyticsGenreSales WHERE GenreId IS NULL"))

    def test_cohort_retention(self):
        for db in self.databases():
            self.assertEqual(self.one(db,"SELECT COUNT(*) FROM AnalyticsCustomerRetention WHERE MonthOffset<0 OR ActiveCustomers>CohortSize"),0)
            self.assertEqual(self.one(db,"SELECT COUNT(*) FROM AnalyticsCustomerRetention WHERE MonthOffset=0 AND RetentionPct<>100"),0)
            self.assertEqual(self.one(db,"SELECT SUM(CohortSize) FROM AnalyticsCustomerRetention WHERE MonthOffset=0"),self.one(db,"SELECT COUNT(DISTINCT CustomerId) FROM Invoice"))

    def test_cohort_deduplicates_repeat_invoices_and_handles_year_boundary(self):
        for db in self.databases():
            db.execute("INSERT INTO Customer(CustomerId,FirstName,LastName,Email) VALUES(9999,'Cohort','Test','cohort@example.invalid')")
            db.executemany("INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total) VALUES(?,9999,?,0)",[(9998,'2030-12-01'),(9999,'2031-01-01'),(10000,'2031-01-05')])
            rows=db.execute("SELECT MonthOffset,ActiveCustomers,RetentionPct FROM AnalyticsCustomerRetention WHERE CohortMonth='2030-12' ORDER BY MonthOffset").fetchall()
            self.assertEqual(rows,[(0,1,100.0),(1,1,100.0)])

    def test_calendar_sales_conserves_valid_dated_revenue(self):
        for db in self.databases():
            self.assertEqual(self.one(db,"SELECT SUM(RevenueCents) FROM AnalyticsCalendarSales"),
                             self.one(db,"SELECT SUM(RevenueCents) FROM AnalyticsMonthlySales WHERE SalesMonth IS NOT NULL"))

    def test_calendar_sales_fills_missing_month(self):
        for db in self.databases():
            customer = self.one(db,"SELECT MIN(CustomerId) FROM Customer")
            db.executemany("INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total) VALUES(?,?,?,?)",
                           [(9998,customer,'2030-12-01',1.25),(9999,customer,'2031-02-01',2.50)])
            rows=db.execute("SELECT SalesMonth,InvoiceCount,CustomerCount,RevenueCents,Units FROM AnalyticsCalendarSales WHERE SalesMonth BETWEEN '2030-12' AND '2031-02' ORDER BY SalesMonth").fetchall()
            self.assertEqual(rows,[('2030-12',1,1,125,0),('2031-01',0,0,0,0),('2031-02',1,1,250,0)])

    def test_calendar_sales_empty_database(self):
        for db in self.databases():
            db.execute("DELETE FROM InvoiceLine")
            db.execute("DELETE FROM Invoice")
            self.assertEqual(self.one(db,"SELECT COUNT(*) FROM AnalyticsCalendarSales"),0)

    def test_artist_sales_totals(self):
        for db in self.databases():
            self.assertEqual(self.one(db,"SELECT COUNT(*) FROM AnalyticsArtistSales"),self.one(db,"SELECT COUNT(*) FROM Artist"))
            self.assertEqual(self.one(db,"SELECT SUM(CatalogTracks) FROM AnalyticsArtistSales"),self.one(db,"SELECT COUNT(*) FROM Track JOIN Album USING(AlbumId)"))
            self.assertEqual(self.one(db,"SELECT SUM(RevenueCents) FROM AnalyticsArtistSales"),
                             self.one(db,"SELECT SUM(CAST(ROUND(l.UnitPrice*100) AS INTEGER)*l.Quantity) FROM InvoiceLine l JOIN Track t ON t.TrackId=l.TrackId JOIN Album a ON a.AlbumId=t.AlbumId"))

    def test_artist_sales_empty_catalog_and_repeated_track_purchases(self):
        for db in self.databases():
            db.execute("INSERT INTO Artist(ArtistId,Name) VALUES(9999,'Empty artist')")
            self.assertEqual(db.execute("SELECT Albums,CatalogTracks,SoldTracks,Units,RevenueCents FROM AnalyticsArtistSales WHERE ArtistId=9999").fetchone(),(0,0,0,0,0))
            track,artist=db.execute("SELECT t.TrackId,a.ArtistId FROM Track t JOIN Album a USING(AlbumId) JOIN InvoiceLine l ON l.TrackId=t.TrackId LIMIT 1").fetchone()
            before=db.execute("SELECT CatalogTracks,SoldTracks,Units,RevenueCents FROM AnalyticsArtistSales WHERE ArtistId=?",(artist,)).fetchone()
            invoice=self.one(db,"SELECT MIN(InvoiceId) FROM Invoice")
            db.execute("INSERT INTO InvoiceLine(InvoiceLineId,InvoiceId,TrackId,UnitPrice,Quantity) VALUES(9999,?,?,1.25,3)",(invoice,track))
            after=db.execute("SELECT CatalogTracks,SoldTracks,Units,RevenueCents FROM AnalyticsArtistSales WHERE ArtistId=?",(artist,)).fetchone()
            self.assertEqual(after,(before[0],before[1],before[2]+3,before[3]+375))

    def test_billing_country_revenue_conservation(self):
        for db in self.databases():
            for column in ("RevenueCents","Units","InvoiceCount"):
                expected = self.one(db,f"SELECT SUM({column}) FROM AnalyticsMonthlySales")
                self.assertEqual(self.one(db,f"SELECT SUM({column}) FROM AnalyticsBillingCountrySales"),expected)

    def test_billing_country_uses_invoice_not_customer_and_groups_missing(self):
        for db in self.databases():
            customer=self.one(db,"SELECT MIN(CustomerId) FROM Customer")
            db.executemany("INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total,BillingCountry) VALUES(?,?,?,?,?)",
                [(9996,customer,'2030-01-01',1.25,'Test territory'),
                 (9997,customer,'2030-01-02',2.50,' Test territory '),
                 (9998,customer,'2030-01-03',0,None),
                 (9999,customer,'2030-01-04',0,' ')])
            self.assertEqual(db.execute("SELECT InvoiceCount,CustomerCount,RevenueCents,MismatchedInvoices FROM AnalyticsBillingCountrySales WHERE BillingCountry='Test territory'").fetchone(),(2,1,375,2))
            self.assertEqual(self.one(db,"SELECT InvoiceCount FROM AnalyticsBillingCountrySales WHERE BillingCountry IS NULL"),
                             self.one(db,"SELECT COUNT(*) FROM Invoice WHERE NULLIF(TRIM(BillingCountry),'') IS NULL"))

    def test_customer_mix_counts(self):
        for db in self.databases():
            self.assertEqual(self.one(db,"SELECT COUNT(*) FROM AnalyticsMonthlyCustomerMix WHERE NewCustomers+ReturningCustomers<>ActiveCustomers"),0)
            self.assertEqual(self.one(db,"SELECT SUM(NewCustomers) FROM AnalyticsMonthlyCustomerMix"),self.one(db,"SELECT COUNT(DISTINCT CustomerId) FROM Invoice WHERE strftime('%Y-%m',InvoiceDate) IS NOT NULL"))

    def test_customer_mix_repeat_and_gap(self):
        for db in self.databases():
            db.execute("INSERT INTO Customer(CustomerId,FirstName,LastName,Email) VALUES(9999,'Mix','Test','mix@example.invalid')")
            db.executemany("INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total) VALUES(?,9999,?,0)",
                [(9997,'2030-12-01'),(9998,'2031-02-01'),(9999,'2031-02-02')])
            rows=db.execute("SELECT SalesMonth,NewCustomers,ReturningCustomers,ActiveCustomers,ReturningPct FROM AnalyticsMonthlyCustomerMix WHERE SalesMonth BETWEEN '2030-12' AND '2031-02' ORDER BY SalesMonth").fetchall()
            self.assertEqual(rows,[('2030-12',1,0,1,0.0),('2031-01',0,0,0,None),('2031-02',0,1,1,100.0)])

    def test_albums(self):
        for db in self.databases():
            db.execute("INSERT INTO Album (AlbumId, Title, ArtistId) VALUES (9999, 'Empty album', 1)")
            row = db.execute("SELECT CatalogTracks, SoldTracks, Units, RevenueCents "
                             "FROM AnalyticsAlbumSales WHERE AlbumId = 9999").fetchone()
            self.assertEqual(row, (0, 0, 0, 0))
            expected = self.one(db, "SELECT COUNT(*) FROM Track WHERE AlbumId IS NOT NULL")
            self.assertEqual(self.one(db, "SELECT SUM(CatalogTracks) FROM AnalyticsAlbumSales"), expected)

    def test_media_types(self):
        for db in self.databases():
            db.execute("INSERT INTO MediaType (MediaTypeId, Name) VALUES (9999, 'Test format')")
            self.assertEqual(db.execute("SELECT CatalogTracks, CatalogMilliseconds, Units, RevenueCents "
                                        "FROM AnalyticsMediaTypeSales WHERE MediaTypeId=9999").fetchone(),
                             (0, 0, 0, 0))
            self.assertEqual(self.one(db, "SELECT SUM(CatalogMilliseconds) FROM AnalyticsMediaTypeSales"),
                             self.one(db, "SELECT SUM(Milliseconds) FROM Track"))
            self.assertEqual(self.one(db, "SELECT SUM(Units) FROM AnalyticsMediaTypeSales"),
                             self.one(db, "SELECT SUM(Quantity) FROM InvoiceLine"))

    def test_basket_sizes(self):
        for db in self.databases():
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                INSERT INTO Invoice (InvoiceId, CustomerId, InvoiceDate, Total)
                VALUES (1, 1, '2020-02-01', 3), (2, 1, '2020-02-01', 0);
                INSERT INTO InvoiceLine (InvoiceLineId, InvoiceId, TrackId, UnitPrice, Quantity)
                VALUES (1, 1, 1, 1, 2), (2, 1, 1, 1, 1);
            """)
            self.assertEqual(db.execute("SELECT * FROM AnalyticsBasketSizes ORDER BY DistinctTracks").fetchall(),
                             [(0, 1, 0, 0), (1, 1, 3, 300)])

    def test_purchase_intervals(self):
        for db in self.databases():
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                INSERT INTO Invoice (InvoiceId, CustomerId, InvoiceDate, Total) VALUES
                    (1, 1, '2020-02-28 22:00', 1), (2, 1, '2020-02-28 23:00', 1),
                    (3, 1, '2020-03-01', 1), (4, 2, '2020-03-01', 1), (5, 1, 'unknown', 1);
            """)
            rows = db.execute("SELECT CustomerId, PreviousDay, DaysSincePurchase "
                              "FROM AnalyticsPurchaseIntervals ORDER BY CustomerId, PurchaseDay").fetchall()
            self.assertEqual(rows, [(1, None, None), (1, '2020-02-28', 2), (2, None, None)])

    def test_order_values(self):
        for db in self.databases():
            db.executemany("INSERT INTO Invoice (InvoiceId, CustomerId, InvoiceDate, Total) "
                           "VALUES (?, 1, ?, ?)", [(9001, '2030-01-01', 1), (9002, '2030-01-02', 1.01),
                                                   (9003, '2030-02-01', 1), (9004, '2030-02-01', 2),
                                                   (9005, '2030-02-01', 12)])
            rows = db.execute("SELECT MedianCents, MeanCents FROM AnalyticsMonthlyOrderValues "
                              "WHERE SalesMonth >= '2030-01' ORDER BY SalesMonth").fetchall()
            self.assertEqual(rows, [(100.5, 100.5), (200, 500)])

    def test_price_variance(self):
        for db in self.databases():
            db.executescript("""
                DELETE FROM InvoiceLine;
                UPDATE Track SET UnitPrice = 1.10 WHERE TrackId = 1;
                INSERT INTO InvoiceLine (InvoiceLineId, InvoiceId, TrackId, UnitPrice, Quantity)
                VALUES (1, 1, 1, 1, 3), (2, 1, 1, 1.25, 2), (3, 1, 1, 1.10, 8);
            """)
            self.assertEqual(db.execute("SELECT TrackId, DifferentlyPricedLines, AffectedUnits, "
                                        "NetVarianceCents FROM AnalyticsTrackPriceVariance").fetchall(),
                             [(1, 2, 5, 0)])

    def test_year_over_year(self):
        for db in self.databases():
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                INSERT INTO Invoice (InvoiceId, CustomerId, InvoiceDate, Total) VALUES
                    (1, 1, '2019-02-01', 2), (2, 1, '2020-02-29', 3), (3, 1, '2020-03-01', 5);
            """)
            rows = db.execute("SELECT SalesMonth, PriorYearCents, ChangeCents, ChangePct "
                              "FROM AnalyticsYearOverYearSales "
                              "WHERE SalesMonth IN ('2019-02','2020-02','2020-03') ORDER BY SalesMonth").fetchall()
            self.assertEqual(rows, [('2019-02', None, None, None), ('2020-02', 200, 100, 50.0),
                                    ('2020-03', 0, 500, None)])

    def test_second_purchases(self):
        for db in self.databases():
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                INSERT INTO Invoice (InvoiceId, CustomerId, InvoiceDate, Total) VALUES
                    (1, 1, '2020-01-01', 1), (2, 2, '2020-01-01', 1),
                    (3, 1, '2020-01-01', 1), (4, 1, '2020-02-01', 1);
            """)
            rows = db.execute("SELECT CustomerId, SecondInvoiceId, DaysToSecondInvoice "
                              "FROM AnalyticsSecondPurchases ORDER BY CustomerId").fetchall()
            self.assertEqual(rows, [(1, 3, 0), (2, None, None)])

    def test_revenue_concentration(self):
        for db in self.databases():
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                INSERT INTO Invoice (InvoiceId, CustomerId, InvoiceDate, Total) VALUES
                    (1, 1, '2020-01-01', 1), (2, 2, '2020-01-01', 2),
                    (3, 1, '2020-02-01', 1), (4, 3, '2020-01-01', 1);
            """)
            rows = db.execute("SELECT * FROM AnalyticsRevenueConcentration ORDER BY RevenueCents DESC").fetchall()
            self.assertEqual(rows, [(200, 2, 2, 400, 80.0), (100, 1, 3, 500, 100.0)])
            db.execute("UPDATE Invoice SET Total=0")
            self.assertIsNone(self.one(db, "SELECT CumulativeRevenuePct FROM AnalyticsRevenueConcentration"))

    def test_idempotent_install(self):
        for db in self.databases():
            before = self.one(db,"SELECT SUM(RevenueCents) FROM AnalyticsCustomerLifetime")
            db.executescript(ANALYTICS)
            self.assertEqual(self.one(db,"SELECT SUM(RevenueCents) FROM AnalyticsCustomerLifetime"),before)

if __name__ == "__main__":
    unittest.main()
