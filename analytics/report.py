"""Run a Chinook analytics report using only the Python standard library."""
import argparse
import csv
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import NamedTuple


HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE.parent / "ChinookDatabase" / "DataSources" / "Chinook_Sqlite.sqlite"


class Report(NamedTuple):
    view: str
    order_by: str


REPORTS = {
    "artists": Report("AnalyticsArtistSales", "RevenueCents DESC, ArtistId"),
    "billing-countries": Report("AnalyticsBillingCountrySales", "RevenueCents DESC, BillingCountry"),
    "calendar-sales": Report("AnalyticsCalendarSales", "SalesMonth"),
    "customer-mix": Report("AnalyticsMonthlyCustomerMix", "SalesMonth"),
    "customers": Report("AnalyticsCustomerLifetime", "RevenueCents DESC, CustomerId"),
    "genres": Report("AnalyticsGenreSales", "RevenueCents DESC, GenreId"),
    "invoices": Report("AnalyticsInvoiceReconciliation", "InvoiceId"),
    "monthly-sales": Report("AnalyticsMonthlySales", "SalesMonth"),
    "retention": Report("AnalyticsCustomerRetention", "CohortMonth, MonthOffset"),
}


def positive_int(value):
    number = int(value)
    if number < 1 or number > 2**63 - 1:
        raise argparse.ArgumentTypeError("expected a positive SQLite integer")
    return number


def open_reports(db):
    # Temporary views shadow earlier installed versions on this connection only.
    source = (HERE / "sqlite_views.sql").read_text(encoding="utf-8")
    db.executescript(re.sub(r"(?im)^CREATE VIEW ", "CREATE TEMP VIEW ", source))
    db.execute("PRAGMA query_only = ON")


def select_rows(db, args):
    report = REPORTS[args.report]
    sql = f"SELECT * FROM {report.view} ORDER BY {report.order_by}"
    if args.limit is None:
        return db.execute(sql)
    return db.execute(sql + " LIMIT ?", (args.limit,))


def write_rows(rows, output):
    writer = csv.writer(output)
    writer.writerow([column[0] for column in rows.description])
    writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", choices=sorted(REPORTS))
    parser.add_argument("--db", type=Path, default=DEFAULT_DB,
                        help="Chinook SQLite database (default: bundled sample)")
    parser.add_argument("--limit", type=positive_int, help="maximum rows to return")
    args = parser.parse_args(argv)
    try:
        uri = args.db.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            open_reports(db)
            write_rows(select_rows(db, args), sys.stdout)
    except (OSError, sqlite3.Error) as error:
        parser.exit(2, f"report failed: {error}\n")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(newline="")
    sys.exit(main())
