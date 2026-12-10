"""Compare each full CLI export with the installed SQL views on a fresh build."""
import csv
import hashlib
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from report import DEFAULT_DB, HERE, REPORTS
from test_report import run_report


class DistributionTests(unittest.TestCase):
    def test_every_report_matches_installed_sql_on_all_distributions(self):
        with tempfile.TemporaryDirectory() as tmp:
            databases = []
            for stem in ("Chinook_Sqlite", "Chinook_Sqlite_AutoIncrementPKs"):
                source = DEFAULT_DB.parent / (stem + ".sql")
                built = Path(tmp) / (stem + ".sqlite")
                with closing(sqlite3.connect(built)) as db:
                    db.executescript(source.read_text(encoding="utf-8-sig"))
                databases.extend([("generated", built), ("packaged", source.with_suffix(".sqlite"))])

            with closing(sqlite3.connect(databases[0][1])) as reference:
                reference.executescript((HERE / "sqlite_views.sql").read_text(encoding="utf-8"))
                installed = reference.execute(
                    "SELECT name FROM sqlite_master WHERE type='view' AND name LIKE 'Analytics%'"
                )
                self.assertEqual({row[0] for row in installed}, {r.view for r in REPORTS.values()})
                for name, report in REPORTS.items():
                    rows = reference.execute(f"SELECT * FROM {report.view} ORDER BY {report.order_by}")
                    expected = io.StringIO(newline="")
                    writer = csv.writer(expected, lineterminator="\n")
                    writer.writerow([column[0] for column in rows.description])
                    writer.writerows(rows)
                    digest = hashlib.sha256(expected.getvalue().encode("utf-8")).hexdigest()
                    for kind, path in databases:
                        with self.subTest(report=name, kind=kind, database=path.name):
                            result = run_report(name, "--db", path)
                            self.assertEqual(result.returncode, 0, result.stderr)
                            actual = hashlib.sha256(result.stdout.encode("utf-8")).hexdigest()
                            self.assertEqual(actual, digest)
