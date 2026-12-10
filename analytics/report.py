"""Run a Chinook analytics report using only the Python standard library."""
import argparse
import csv
import json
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
    month: str = ""


REPORTS = {
    "retention-calendar": Report("AnalyticsRetentionCalendar", "CohortMonth, MonthOffset", "ActivityMonth"),
    "support-portfolios": Report("AnalyticsSupportPortfolios", "RevenueCents DESC, SupportRepId"),
    "track-pairs": Report("AnalyticsTrackPairs", "PairInvoices DESC, TrackAId, TrackBId"),
    "playlists": Report("AnalyticsPlaylistCoverage", "TrackRevenueCents DESC, PlaylistId"),
    "tracks": Report("AnalyticsTrackSales", "RevenueCents DESC, TrackId"),
    "revenue-trend": Report("AnalyticsRevenueTrend", "SalesMonth", "SalesMonth"),
    "invoice-exceptions": Report("AnalyticsInvoiceExceptions", "InvoiceId"),
    "artists": Report("AnalyticsArtistSales", "RevenueCents DESC, ArtistId"),
    "billing-countries": Report("AnalyticsBillingCountrySales", "RevenueCents DESC, BillingCountry"),
    "calendar-sales": Report("AnalyticsCalendarSales", "SalesMonth", "SalesMonth"),
    "customer-mix": Report("AnalyticsMonthlyCustomerMix", "SalesMonth", "SalesMonth"),
    "customers": Report("AnalyticsCustomerLifetime", "RevenueCents DESC, CustomerId"),
    "genres": Report("AnalyticsGenreSales", "RevenueCents DESC, GenreId"),
    "invoices": Report("AnalyticsInvoiceReconciliation", "InvoiceId"),
    "monthly-sales": Report("AnalyticsMonthlySales", "SalesMonth", "SalesMonth"),
    "retention": Report("AnalyticsCustomerRetention", "CohortMonth, MonthOffset", "ActivityMonth"),
}


def positive_int(value):
    number = int(value)
    if number < 1 or number > 2**63 - 1:
        raise argparse.ArgumentTypeError("expected a positive SQLite integer")
    return number


def calendar_month(value):
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value):
        raise argparse.ArgumentTypeError("use YYYY-MM with a month between 01 and 12")
    return value


def open_reports(db):
    # Temporary views shadow earlier installed versions on this connection only.
    source = (HERE / "sqlite_views.sql").read_text(encoding="utf-8")
    db.executescript(re.sub(r"(?im)^CREATE VIEW ", "CREATE TEMP VIEW ", source))
    db.execute("PRAGMA query_only = ON")


def select_rows(db, args):
    report = REPORTS[args.report]
    sql = f"SELECT * FROM {report.view}"
    filters = []
    params = []
    for operator, value in ((">=", args.from_month), ("<=", args.to_month)):
        if value is not None:
            filters.append(f"{report.month} {operator} ?")
            params.append(value)
    if filters:
        sql += " WHERE " + " AND ".join(filters)
    sql += f" ORDER BY {report.order_by}"
    if args.limit is not None:
        sql += " LIMIT ?"
        params.append(args.limit)
    return db.execute(sql, params)


def write_rows(rows, output, format_name):
    columns = [column[0] for column in rows.description]
    if format_name == "csv":
        writer = csv.writer(output)
        writer.writerow(columns)
        count = 0
        for row in rows:
            writer.writerow(row)
            count += 1
        return count

    if format_name == "json":
        output.write("[")
    count = 0
    for row in rows:
        if format_name == "json" and count:
            output.write(",")
        json.dump(dict(zip(columns, row)), output, ensure_ascii=False, allow_nan=False)
        count += 1
        if format_name == "jsonl":
            output.write("\n")
    if format_name == "json":
        output.write("]\n")
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", choices=sorted(REPORTS))
    parser.add_argument("--db", type=Path, default=DEFAULT_DB,
                        help="Chinook SQLite database (default: bundled sample)")
    parser.add_argument("--format", choices=("csv", "json", "jsonl"), default="csv",
                        help="output format (default: csv)")
    parser.add_argument("--limit", type=positive_int, help="maximum rows to return")
    parser.add_argument("--from-month", type=calendar_month, help="first activity month (YYYY-MM)")
    parser.add_argument("--to-month", type=calendar_month, help="last activity month (YYYY-MM)")
    parser.add_argument("--fail-on-findings", action="store_true",
                        help="exit 1 if invoice-exceptions finds any rows")
    args = parser.parse_args(argv)
    if args.fail_on_findings and args.report != "invoice-exceptions":
        parser.error("--fail-on-findings requires invoice-exceptions")
    if (args.from_month or args.to_month) and not REPORTS[args.report].month:
        parser.error("this report has no activity month to filter")
    if args.from_month and args.to_month and args.to_month < args.from_month:
        parser.error("--to-month precedes --from-month")
    try:
        uri = args.db.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            open_reports(db)
            count = write_rows(select_rows(db, args), sys.stdout, args.format)
    except (OSError, sqlite3.Error) as error:
        parser.exit(2, f"report failed: {error}\n")
    return 1 if args.fail_on_findings and count else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="")
    sys.exit(main())
