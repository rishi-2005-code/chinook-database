#!/usr/bin/env bash
set -euo pipefail

# Verify Chinook SQLite SQL scripts and prebuilt SQLite database files using sqlite3.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
DATA_DIR="${REPO_ROOT}/ChinookDatabase/DataSources"

if ! command -v sqlite3 >/dev/null 2>&1; then
  echo "Error: sqlite3 is required but not installed or not on PATH." >&2
  exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

check_db() {
  local label="$1"
  local db_path="$2"

  echo "Checking ${label}..."

  local fk_issues
  fk_issues="$(sqlite3 "${db_path}" "PRAGMA foreign_keys = ON; PRAGMA foreign_key_check;")"
  if [ -n "${fk_issues}" ]; then
    echo "Error: foreign key check failed for ${label}:" >&2
    echo "${fk_issues}" >&2
    exit 1
  fi

  local counts
  counts="$(sqlite3 "${db_path}" "
    SELECT 'Genre=' || COUNT(*) FROM Genre;
    SELECT 'MediaType=' || COUNT(*) FROM MediaType;
    SELECT 'Artist=' || COUNT(*) FROM Artist;
    SELECT 'Album=' || COUNT(*) FROM Album;
    SELECT 'Track=' || COUNT(*) FROM Track;
    SELECT 'Employee=' || COUNT(*) FROM Employee;
    SELECT 'Customer=' || COUNT(*) FROM Customer;
    SELECT 'Invoice=' || COUNT(*) FROM Invoice;
    SELECT 'InvoiceLine=' || COUNT(*) FROM InvoiceLine;
    SELECT 'Playlist=' || COUNT(*) FROM Playlist;
    SELECT 'PlaylistTrack=' || COUNT(*) FROM PlaylistTrack;
  ")"

  local expected_counts
  expected_counts="Genre=25
MediaType=5
Artist=275
Album=347
Track=3503
Employee=8
Customer=59
Invoice=412
InvoiceLine=2240
Playlist=18
PlaylistTrack=8715"

  if [ "${counts}" != "${expected_counts}" ]; then
    echo "Error: unexpected table row counts in ${label}:" >&2
    echo "${counts}" >&2
    exit 1
  fi

  local orphan_invoices
  orphan_invoices="$(sqlite3 "${db_path}" "SELECT COUNT(*) FROM Invoice WHERE InvoiceId NOT IN (SELECT InvoiceId FROM InvoiceLine);")"
  if [ "${orphan_invoices}" != "0" ]; then
    echo "Error: found ${orphan_invoices} invoice(s) without invoice lines in ${label}." >&2
    exit 1
  fi

  local mismatched_totals
  mismatched_totals="$(sqlite3 "${db_path}" "
    SELECT COUNT(*) FROM (
      SELECT i.InvoiceId
      FROM InvoiceLine il
      INNER JOIN Invoice i ON il.InvoiceId = i.InvoiceId
      GROUP BY i.InvoiceId, i.Total
      HAVING ABS(ROUND(SUM(il.UnitPrice * il.Quantity), 2) - i.Total) > 0.001
    );
  ")"
  if [ "${mismatched_totals}" != "0" ]; then
    echo "Error: found ${mismatched_totals} invoice total mismatch(es) in ${label}." >&2
    exit 1
  fi

  local unicode_customer
  unicode_customer="$(sqlite3 "${db_path}" "SELECT FirstName || ' ' || LastName || ' | ' || City FROM Customer WHERE CustomerId = 1;")"
  if [ "${unicode_customer}" != "Luís Gonçalves | São José dos Campos" ]; then
    echo "Error: unexpected Unicode customer data in ${label}: ${unicode_customer}" >&2
    exit 1
  fi
}

# 1. Build fresh databases from the generated SQL scripts and verify them.
sqlite3 "${TMP_DIR}/Chinook_Sqlite.sqlite" < "${DATA_DIR}/Chinook_Sqlite.sql"
check_db "Chinook_Sqlite.sql (fresh build)" "${TMP_DIR}/Chinook_Sqlite.sqlite"

sqlite3 "${TMP_DIR}/Chinook_Sqlite_AutoIncrementPKs.sqlite" < "${DATA_DIR}/Chinook_Sqlite_AutoIncrementPKs.sql"
check_db "Chinook_Sqlite_AutoIncrementPKs.sql (fresh build)" "${TMP_DIR}/Chinook_Sqlite_AutoIncrementPKs.sqlite"

# 2. Verify the prebuilt SQLite database files in the repository.
check_db "Chinook_Sqlite.sqlite (prebuilt)" "${DATA_DIR}/Chinook_Sqlite.sqlite"
check_db "Chinook_Sqlite_AutoIncrementPKs.sqlite (prebuilt)" "${DATA_DIR}/Chinook_Sqlite_AutoIncrementPKs.sqlite"

echo "All SQLite scripts and prebuilt databases passed verification."
