"""Exercise the report command through its public entry point."""
import csv
import io
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from report import DEFAULT_DB, HERE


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
