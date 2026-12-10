## Chinook Database

Chinook is a sample database available for SQL Server, Oracle, MySQL, etc. It can be created by running a single SQL script. Chinook database is an alternative to the Northwind database, being ideal for demos and testing ORM tools targeting single and multiple database servers.

### Supported Database Servers

* DB2
* MySQL
* Oracle
* PostgreSQL
* SQL Server
* SQLite

### Download
SQL scripts for each supported database engine and prebuilt SQLite databases are available in [`ChinookDatabase/DataSources`](ChinookDatabase/DataSources):

* Standard primary key scripts: `Chinook_<Engine>.sql`
* Auto-increment / identity primary key variants: `Chinook_<Engine>_AutoIncrementPKs.sql`
* PostgreSQL `SERIAL` primary key variant: `Chinook_PostgreSql_SerialPKs.sql`
* Prebuilt SQLite databases: `Chinook_Sqlite.sqlite` and `Chinook_Sqlite_AutoIncrementPKs.sqlite`

_Update: Check out the [Netflix Sample Database](https://github.com/lerocha/netflixdb), a sample database with movies and TV shows based on the data from the Netflix Engagement Report and the Netflix Global Top 10 weekly list._

### Data Model

The Chinook data model represents a digital media store across 11 tables:

* **Catalog:** `Artist`, `Album`, `Track`, `Genre`, `MediaType`
* **Playlists:** `Playlist`, `PlaylistTrack`
* **Operations & Sales:** `Employee`, `Customer`, `Invoice`, `InvoiceLine`

<img width="836" alt="image" src="https://github.com/lerocha/chinook-database/assets/135025/cea7a05a-5c36-40cd-84c7-488307a123f4">

### Sample Data

Media-related data was created from a real iTunes library, and all SQL scripts are generated from [`ChinookData.json`](ChinookDatabase/DataSources/ChinookData.json) and the schema in [`ChinookDataSet.xsd`](ChinookDatabase/DataSources/ChinookDataSet.xsd).
Customer and employee information was manually created using fictitious names, addresses that can be located on Google maps, and other well-formatted data (phone, fax, email, etc.).
Sales information is auto-generated using random data for a four-year period.

### Why the name Chinook?

The name of this sample database was based on the Northwind database. Chinooks are winds in the interior West of North America, where the Canadian Prairies and Great Plains meet various mountain ranges. Chinooks are most prevalent over southern Alberta in Canada. Chinook is a good name choice for a database that intends to be an alternative to Northwind.

### Quick Start (SQLite)

You can open the prebuilt database directly or generate a fresh local database using `sqlite3` (no .NET SDK or Docker required):

```bash
# Create a fresh SQLite database from the SQL script
sqlite3 Chinook.sqlite < ChinookDatabase/DataSources/Chinook_Sqlite.sql

# Verify the SQLite scripts and prebuilt databases (counts, foreign keys, invoice totals, Unicode data)
./scripts/verify-sqlite.sh
```

### Optional SQLite analytics

Run the reports with Python 3.8+ and SQLite 3.25+ from the repository root. Output is CSV with a header. The command opens the bundled sample read-only and uses connection-local views. Pass `--db path/to/music.sqlite` to use another Chinook database.

```bash
python3 analytics/report.py artists --limit 10
python3 analytics/report.py track-pairs --limit 5 --format json
python3 analytics/report.py invoice-exceptions --fail-on-findings
python3 analytics/report.py --help
```

Explore sales using the [analytics views and examples](analytics/README.md): customer lifetime value, monthly revenue, genre performance and invoice reconciliation. The regression suite tests both generated SQLite primary-key variants, including zero-purchase customers and mismatched invoice totals. GitHub Actions verifies generated and packaged SQLite databases alongside the analytics tests.

### Development

System Requirements:
* [.NET 8](https://dotnet.microsoft.com/en-us/download/dotnet/8.0)
* [dotnet-t4](https://www.nuget.org/packages/dotnet-t4/) (command-line tool for processing T4 templates): `dotnet tool install --global dotnet-t4`

Notes:
* You only need the `dotnet` and `dotnet-t4` tools to build and generate the scripts in any OS (macOS, Linux, or Windows).
* If you need an IDE, you can use [Visual Studio Code](https://code.visualstudio.com) and install the recommended plugins. Alternatively, you can also use JetBrains Rider or Visual Studio Community Edition (Windows only).
* The SQL scripts are auto-generated using [Text Template Transformation](https://learn.microsoft.com/en-us/visualstudio/modeling/code-generation-and-t4-text-templates?view=vs-2022).
* The `ChinookDataSet.xsd` file contains the schema definition, `ChinookData.json` contains the data, and the `*.tt` files are the text templates that are used to generate all SQL scripts.

Build, auto-generate the SQL scripts, and testing:
```bash
# Build and generate the SQL scripts.
dotnet build

# Start the local databases to test the generated scripts.
docker compose up -d

# Run all the tests.
dotnet test
```
