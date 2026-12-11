"""Exercise the report command through its public entry point."""
import csv
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from report import DEFAULT_DB, HERE, output_stream


def run_report(*args):
    return subprocess.run(
        [sys.executable, str(HERE / "report.py"), *map(str, args)],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )


class ReportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "music #1.sqlite"
        shutil.copyfile(DEFAULT_DB, self.path)

    def test_ranked_csv_uses_current_views_and_preserves_database(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE VIEW AnalyticsArtistSales AS SELECT 1 AS OldColumn")
            db.commit()
            expected = db.execute(
                "SELECT ar.ArtistId FROM Artist ar JOIN Album a USING (ArtistId) "
                "JOIN Track t USING (AlbumId) JOIN InvoiceLine l USING (TrackId) "
                "GROUP BY ar.ArtistId ORDER BY SUM(ROUND(l.UnitPrice*100)*l.Quantity) DESC, "
                "ar.ArtistId LIMIT 3"
            ).fetchall()
        before = self.path.read_bytes()
        result = run_report("artists", "--db", self.path, "--limit", 3)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual([int(row["ArtistId"]) for row in rows], [x[0] for x in expected])
        self.assertEqual(before, self.path.read_bytes())

    def test_missing_file_is_not_created(self):
        missing = self.path.with_name("missing.sqlite")
        result = run_report("customers", "--db", missing)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(missing.exists())
        self.assertEqual(result.stdout, "")

    def test_limit_must_be_positive(self):
        self.assertEqual(run_report("genres", "--limit", 0).returncode, 2)

    def test_inclusive_month_range_and_lifetime_cohort_history(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                INSERT INTO Invoice (InvoiceId, CustomerId, InvoiceDate, Total) VALUES
                    (1, 1, '2022-12-01', 1), (2, 1, '2023-02-02', 2);
            """)
        result = run_report("calendar-sales", "--db", self.path, "--from-month", "2023-01",
                            "--to-month", "2023-02")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual([row["RevenueCents"] for row in rows], ["0", "200"])
        result = run_report("retention", "--db", self.path, "--from-month", "2023-02")
        row, = csv.DictReader(io.StringIO(result.stdout))
        self.assertEqual((row["CohortMonth"], row["MonthOffset"]), ("2022-12", "2"))

    def test_invalid_month_filters(self):
        for args in (("artists", "--from-month", "2020-01"),
                     ("calendar-sales", "--from-month", "2020-13"),
                     ("retention", "--from-month", "2021-01", "--to-month", "2020-12")):
            with self.subTest(args=args):
                self.assertEqual(run_report(*args).returncode, 2)

    def test_json_formats_preserve_null_numbers_and_quoted_unicode_names(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""INSERT INTO Customer(CustomerId,FirstName,LastName,Email)
                          VALUES(-1, 'Renée', 'A,"B"', 'example@example.invalid')""")
            db.commit()
        rows = json.loads(run_report("customers", "--db", self.path, "--format", "json").stdout)
        lines = run_report("customers", "--db", self.path, "--format", "jsonl").stdout.splitlines()
        self.assertEqual(rows, [json.loads(line) for line in lines])
        customer = next(row for row in rows if row["CustomerId"] == -1)
        self.assertEqual((customer["FirstName"], customer["LastName"]), ("Renée", 'A,"B"'))
        self.assertIsNone(customer["FirstPurchase"])
        self.assertEqual(customer["RevenueCents"], 0)

    def test_empty_json_formats(self):
        for output_format, expected in (("json", "[]\n"), ("jsonl", "")):
            with self.subTest(output_format=output_format):
                result = run_report("monthly-sales", "--from-month", "9999-12", "--format", output_format)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_audit_reports_independent_flags_and_exit_status(self):
        options = ("invoice-exceptions", "--db", self.path, "--fail-on-findings")
        self.assertEqual(run_report(*options).returncode, 0)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                UPDATE Invoice SET Total = Total + 1 WHERE InvoiceId = 1;
                INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total)
                VALUES(9998,1,'2022-01-01',0),(9999,1,'2022-01-01',3);
            """)
        for fmt in ("json", "jsonl", "csv"):
            result = run_report(*options, "--format", fmt)
            self.assertEqual(result.returncode, 1, result.stderr)
        findings = json.loads(run_report(*options, "--format", "json").stdout)
        self.assertEqual([(r["InvoiceId"], r["MissingLines"], r["TotalMismatch"],
                           r["DifferenceCents"]) for r in findings],
                         [(1, 0, 1, 100), (9998, 1, 0, 0), (9999, 1, 1, 300)])
        self.assertEqual(run_report("invoice-exceptions", "--db", self.path).returncode, 0)

    def test_revenue_trend_keeps_history_across_filter_and_zero_months(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total) VALUES
                    (1,1,'2022-12-01',1), (2,1,'2023-02-01',2.5), (3,1,'2023-03-01',5);
            """)
        result = run_report("revenue-trend", "--db", self.path, "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)
        self.assertEqual([(r["PreviousCents"], r["ChangePct"], r["Rolling3MonthCents"])
                          for r in rows], [(None, None, None), (100, -100, None),
                                           (0, None, 350), (250, 100, 750)])
        one = run_report("revenue-trend", "--db", self.path, "--format", "json",
                         "--from-month", "2023-03")
        self.assertEqual(json.loads(one.stdout), rows[-1:])

    def test_track_sales_use_historical_line_prices_and_distinct_buyers(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                UPDATE Track SET UnitPrice=9.99 WHERE TrackId=1;
                INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total)
                    VALUES(1,1,'2023-01-01',1),(2,1,'2023-01-02',1);
                INSERT INTO InvoiceLine(InvoiceLineId,InvoiceId,TrackId,UnitPrice,Quantity)
                    VALUES(1,1,1,0.29,3),(2,1,1,0.50,1),(3,2,1,0.33,2);
            """)
        result = run_report("tracks", "--db", self.path, "--limit", 2, "--format", "json")
        sold, unsold = json.loads(result.stdout)
        self.assertEqual((sold["TrackId"], sold["CatalogPriceCents"], sold["RevenueCents"],
                          sold["Units"], sold["InvoiceCount"], sold["PurchasingCustomers"]),
                         (1, 999, 203, 6, 2, 1))
        self.assertEqual((unsold["TrackId"], unsold["RevenueCents"]), (2, 0))

    def test_playlist_coverage_counts_overlapping_and_empty_playlists(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                DELETE FROM PlaylistTrack;
                DELETE FROM Playlist;
                DELETE FROM InvoiceLine;
                INSERT INTO Playlist(PlaylistId, Name) VALUES(1,'First'),(2,'Second'),(3,'Empty');
                INSERT INTO PlaylistTrack VALUES(1,1),(1,2),(2,1);
                INSERT INTO InvoiceLine(InvoiceLineId,InvoiceId,TrackId,UnitPrice,Quantity)
                    VALUES(1,1,1,0.29,3),(2,2,1,0.50,1);
            """)
        result = run_report("playlists", "--db", self.path, "--format", "json")
        rows = json.loads(result.stdout)
        self.assertEqual([(r["CatalogTracks"], r["SoldTracks"], r["SoldTrackPct"],
                           r["TrackUnits"], r["TrackRevenueCents"]) for r in rows],
                         [(2, 1, 50, 4, 137), (1, 1, 100, 4, 137), (0, 0, None, 0, 0)])

    def test_basket_pairs_deduplicate_lines_and_include_singletons_in_rates(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                DELETE FROM InvoiceLine;
                INSERT INTO InvoiceLine(InvoiceLineId,InvoiceId,TrackId,UnitPrice,Quantity) VALUES
                    (1,1,1,1,2),(2,1,1,1,3),(3,1,2,1,1),(4,1,3,1,1),
                    (5,2,1,1,1),(6,2,2,1,1),(7,3,1,1,1);
            """)
        result = run_report("track-pairs", "--db", self.path, "--format", "json")
        rows = json.loads(result.stdout)
        self.assertEqual([(r["TrackAId"], r["TrackBId"], r["PairInvoices"]) for r in rows],
                         [(1, 2, 2), (1, 3, 1), (2, 3, 1)])
        self.assertEqual((rows[0]["TrackAInvoices"], rows[0]["PctAAlsoB"], rows[0]["PctBAlsoA"]),
                         (3, 66.67, 100))

    def test_support_portfolios_include_unassigned_customers_and_nonbuyers(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                UPDATE Customer SET SupportRepId=3;
                UPDATE Customer SET SupportRepId=NULL WHERE CustomerId IN (1,2);
                INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total)
                    VALUES(1,1,'2023-01-01',1),(2,1,'2023-01-02',2);
                INSERT INTO InvoiceLine(InvoiceLineId,InvoiceId,TrackId,UnitPrice,Quantity)
                    VALUES(1,1,1,1,1),(2,2,1,1,2);
            """)
        result = run_report("support-portfolios", "--db", self.path, "--format", "json")
        unassigned, assigned = json.loads(result.stdout)
        self.assertEqual((unassigned["SupportRepId"], unassigned["AssignedCustomers"],
                          unassigned["PurchasingCustomers"], unassigned["InvoiceCount"],
                          unassigned["RevenueCents"], unassigned["Units"]), (None, 2, 1, 2, 300, 3))
        self.assertEqual((assigned["SupportRepId"], assigned["AssignedCustomers"],
                          assigned["PurchasingCustomers"]), (3, 57, 0))

    def test_retention_calendar_fills_only_observable_cohort_months(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                DELETE FROM InvoiceLine;
                DELETE FROM Invoice;
                INSERT INTO Invoice(InvoiceId,CustomerId,InvoiceDate,Total) VALUES
                    (1,1,'2022-12-01',1), (2,2,'2022-12-02',1), (3,1,'2023-02-01',1),
                    (4,3,'2023-02-02',1), (5,3,'2023-02-03',1);
            """)
        result = run_report("retention-calendar", "--db", self.path, "--format", "json")
        rows = json.loads(result.stdout)
        self.assertEqual([(r["CohortMonth"], r["ActivityMonth"], r["MonthOffset"],
                           r["ActiveCustomers"], r["RetentionPct"]) for r in rows],
                         [("2022-12", "2022-12", 0, 2, 100), ("2022-12", "2023-01", 1, 0, 0),
                          ("2022-12", "2023-02", 2, 1, 50), ("2023-02", "2023-02", 0, 1, 100)])
        filtered = run_report("retention-calendar", "--db", self.path, "--format", "json",
                              "--from-month", "2023-02")
        self.assertEqual(json.loads(filtered.stdout), rows[2:])

    def test_export_file_is_complete_utf8_and_never_clobbered(self):
        dest = self.path.with_name("customers.csv")
        args = ("customers", "--db", self.path, "--output", dest)
        result = run_report(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        data = dest.read_bytes()
        self.assertIn("Gonçalves".encode("utf-8"), data)
        self.assertIn(b"\r\n", data)
        self.assertEqual(run_report(*args, "--limit", 1).returncode, 2)
        self.assertEqual(dest.read_bytes(), data)
        self.assertEqual(list(dest.parent.glob(".chinook-report-*")), [])

    def test_interrupted_export_and_competing_writer(self):
        dest = self.path.with_name("customers.json")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            with output_stream(dest, self.path) as out:
                out.write("[")
                self.assertFalse(dest.exists())
                raise ValueError("interrupted")
        self.assertFalse(dest.exists())
        with self.assertRaises(FileExistsError):
            with output_stream(dest, self.path) as out:
                out.write("ours")
                dest.write_text("theirs", encoding="utf-8")
        self.assertEqual(dest.read_text(encoding="utf-8"), "theirs")
        self.assertEqual(list(dest.parent.glob(".chinook-report-*")), [])

    def test_export_rejects_database_and_its_journals(self):
        before = self.path.read_bytes()
        for suffix in ("", "-wal", "-shm", "-journal"):
            dest = str(self.path) + suffix
            result = run_report("genres", "--db", self.path, "--output", dest)
            self.assertEqual(result.returncode, 2, result.stderr)
            if suffix:
                self.assertFalse(Path(dest).exists())
        self.assertEqual(self.path.read_bytes(), before)

    def test_tsv_quotes_embedded_delimiters(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE Album SET Title = ? WHERE AlbumId = 1", ('Live\t"cut"\nEncore',))
            db.commit()
        result = run_report("albums", "--db", self.path, "--format", "tsv")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = csv.DictReader(io.StringIO(result.stdout), delimiter="\t")
        self.assertEqual(next(row["Title"] for row in rows if row["AlbumId"] == "1"), 'Live\t"cut"\nEncore')

    def test_offset_paginates_ranked_rows(self):
        def page(*options):
            result = run_report("tracks", "--format", "json", *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertEqual(page("--limit", 2, "--offset", 2), page("--limit", 4)[2:])
        self.assertEqual(page("--limit", 2, "--offset", 10000), [])
        for options in [("--offset", 1), ("--limit", 2, "--offset", -1),
                        ("--limit", 2, "--offset", 2**63),
                        ("--fail-on-findings", "--limit", 2, "--offset", 1)]:
            self.assertEqual(run_report("invoice-exceptions", *options).returncode, 2)

    def test_column_projection_preserves_ranking(self):
        for fmt in ("csv", "tsv", "json", "jsonl"):
            with self.subTest(fmt=fmt):
                result = run_report("tracks", "--format", fmt, "--limit", 2,
                                    "--column", "TrackName", "--column", "TrackId")
                self.assertEqual(result.returncode, 0, result.stderr)
                if fmt == "json":
                    rows = json.loads(result.stdout)
                elif fmt == "jsonl":
                    rows = [json.loads(line) for line in result.stdout.splitlines()]
                else:
                    rows = list(csv.DictReader(io.StringIO(result.stdout), delimiter="\t" if fmt == "tsv" else ","))
                self.assertEqual(list(rows[0]), ["TrackName", "TrackId"])
                original = json.loads(run_report("tracks", "--format", "json", "--limit", 2).stdout)
                self.assertEqual([int(row["TrackId"]) for row in rows], [row["TrackId"] for row in original])
        for columns in [("--column", "Missing"), ("--column", "TrackId", "--column", "TrackId")]:
            result = run_report("tracks", *columns)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")

    def test_gzip_export_round_trip_and_no_clobber(self):
        import gzip
        destination = self.path.with_name("customers.jsonl.gz")
        options = ("customers", "--db", self.path, "--format", "jsonl")
        result = run_report(*options, "--output", destination)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = run_report(*options)
        self.assertEqual(expected.returncode, 0, expected.stderr)
        self.assertEqual(gzip.decompress(destination.read_bytes()).decode("utf-8"), expected.stdout)
        original = destination.read_bytes()
        self.assertEqual(run_report(*options, "--limit", 1, "--output", destination).returncode, 2)
        self.assertEqual(destination.read_bytes(), original)
        self.assertEqual(list(destination.parent.glob(".chinook-report-*")), [])
