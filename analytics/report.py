"""Run a Chinook analytics report using only the Python standard library."""
import argparse
import csv
import gzip
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from typing import NamedTuple


HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE.parent / "ChinookDatabase" / "DataSources" / "Chinook_Sqlite.sqlite"


class Report(NamedTuple):
    view: str
    order_by: str
    month: str = ""


REPORTS = {
    "revenue-concentration": Report("AnalyticsRevenueConcentration", "RevenueCents DESC"),
    "second-purchases": Report("AnalyticsSecondPurchases", "CustomerId", "FirstMonth"),
    "year-over-year": Report("AnalyticsYearOverYearSales", "SalesMonth", "SalesMonth"),
    "price-variance": Report("AnalyticsTrackPriceVariance", "TrackId"),
    "order-values": Report("AnalyticsMonthlyOrderValues", "SalesMonth", "SalesMonth"),
    "purchase-intervals": Report("AnalyticsPurchaseIntervals", "CustomerId, PurchaseDay", "PurchaseMonth"),
    "basket-sizes": Report("AnalyticsBasketSizes", "DistinctTracks"),
    "media-types": Report("AnalyticsMediaTypeSales", "RevenueCents DESC, MediaTypeId"),
    "albums": Report("AnalyticsAlbumSales", "RevenueCents DESC, AlbumId"),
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


def row_offset(value):
    number = int(value)
    if not 0 <= number <= 2**63 - 1:
        raise argparse.ArgumentTypeError("expected a nonnegative SQLite integer")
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
    projection = "*"
    if args.column:
        metadata = db.execute(f"SELECT * FROM {report.view} LIMIT 0").description
        available = {column[0] for column in metadata}
        if len(set(args.column)) != len(args.column):
            raise ValueError("each --column must be unique")
        for name in args.column:
            if name not in available:
                raise ValueError(f"unknown column {name!r}; choose from {', '.join(sorted(available))}")
        projection = ", ".join('"' + name.replace('"', '""') + '"' for name in args.column)
    sql = f"SELECT {projection} FROM {report.view}"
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
        if args.offset:
            sql += " OFFSET ?"
            params.append(args.offset)
    return db.execute(sql, params)


def write_rows(rows, output, format_name):
    columns = [column[0] for column in rows.description]
    if format_name in ("csv", "tsv"):
        writer = csv.writer(output, delimiter="\t" if format_name == "tsv" else ",")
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


@contextmanager
def output_stream(destination, database):
    if destination is None:
        yield sys.stdout
        return

    database = database.resolve()
    reserved = {Path(str(database) + suffix) for suffix in ("", "-wal", "-shm", "-journal")}
    if destination.resolve() in reserved:
        raise ValueError("the database and its journal files cannot be export destinations")

    # Linking the completed sibling file also rejects a competing writer atomically.
    temp = tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".chinook-report-",
                                       mode="wb", delete=False)
    try:
        with temp:
            if destination.suffix.lower() == ".gz":
                with gzip.GzipFile(filename="", fileobj=temp, mode="wb", mtime=0) as compressed:
                    with io.TextIOWrapper(compressed, encoding="utf-8", newline="") as output:
                        yield output
            else:
                with io.TextIOWrapper(temp, encoding="utf-8", newline="") as output:
                    yield output
        os.link(temp.name, destination)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", choices=sorted(REPORTS))
    parser.add_argument("--db", type=Path, default=DEFAULT_DB,
                        help="Chinook SQLite database (default: bundled sample)")
    parser.add_argument("--output", type=Path, help="publish the export to a new file (.gz for gzip compression)")
    parser.add_argument("--format", choices=("csv", "tsv", "json", "jsonl"), default="csv",
                        help="output format (default: csv)")
    parser.add_argument("--limit", type=positive_int, help="maximum rows to return")
    parser.add_argument("--column", action="append", help="export a named column (repeat in desired order)")
    parser.add_argument("--offset", type=row_offset, default=0, help="rows to skip before --limit")
    parser.add_argument("--from-month", type=calendar_month, help="first activity month (YYYY-MM)")
    parser.add_argument("--to-month", type=calendar_month, help="last activity month (YYYY-MM)")
    parser.add_argument("--fail-on-findings", action="store_true",
                        help="exit 1 if invoice-exceptions finds any rows")
    args = parser.parse_args(argv)
    if args.offset and (args.limit is None or args.fail_on_findings):
        parser.error("a nonzero --offset requires --limit and cannot be used with --fail-on-findings")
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
            rows = select_rows(db, args)
            with output_stream(args.output, args.db) as output:
                count = write_rows(rows, output, args.format)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f"report failed: {error}\n")
    return 1 if args.fail_on_findings and count else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="")
    sys.exit(main())
