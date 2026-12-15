# TSM Historical Data

Snapshots TradeSkillMaster's public pricing CSVs for WoW **Forever** (US) every
6 hours and keeps them as private GitHub Actions artifacts (36-day retention)
for pulling into a local DuckDB database for analysis. Design and decisions:
[PLAN.md](PLAN.md).

Pricing data from TradeSkillMaster — https://tradeskillmaster.com. Bundles are
private; TSM's terms forbid republishing the data in bulk.

## Layout

| Folder | What |
| --- | --- |
| `collector/` | Snapshot pipeline run by GitHub Actions (`tsm_snapshot.py`, stdlib only) and its AuTest tests |
| `database/` | `tsmdb` package: pulls bundle artifacts into a local archive and DuckDB database; `connect()` for analysis |
| `analysis/` | Analysis projects, one folder each under `analysis/projects/` (notebook + README with the question and its rules) |
| `reference/` | Hand-maintained game data the TSM files lack: `items.json` (what each item is, who makes or uses it, levels, recipes) |

## What a run does

Runs at 05:17, 11:17, 17:17, 23:17 UTC and on every push to `main`.

1. `fetch-previous` finds the newest `tsm-forever-us-*` artifact and extracts
   its `manifest.json`.
2. `snapshot` downloads 8 realm files + the region file (plus the optional
   `NEUTRAL_TMP` placeholder), logs the first 5 lines of each, and compares
   checksums against the previous manifest.
3. If any downloaded file is new or changed, it writes a bundle and the
   workflow uploads it as an artifact.

The run is marked **failed** (GitHub emails you) if any required file is
missing or the previous-bundle lookup failed — after uploading whatever it got.

## Bundle layout

`tsm-forever-us-YYYYMMDDTHHMMSSZ.tar.xz` (UTC), flat:

```
manifest.json
realm_normal-horde_items.csv
realm_normal-alliance_items.csv
realm_pvp-horde_items.csv
realm_pvp-alliance_items.csv
realm_roleplay-horde_items.csv
realm_roleplay-alliance_items.csv
realm_roleplay-pvp-horde_items.csv
realm_roleplay-pvp-alliance_items.csv
region_items.csv
```

`manifest.json` maps each filename to the SHA-256 of its raw bytes. A missing
required file is listed with 64 zeros and is not in the tar. Sale-rate columns
(`saleRate`, `soldPerDay`, `avgSalePrice`) are only in `region_items.csv`.

## Local database

`tsmdb update` downloads every bundle artifact not yet in the local archive,
then loads every archived bundle not yet in the database. Run it at least every
few weeks: artifacts expire 36 days after upload.

### Setup (once)

1. Create a fine-grained personal access token on GitHub (Settings → Developer
   settings → Fine-grained tokens):
   - Repository access: *Only select repositories* → `Undertoe/tsm_historical_data`
   - Permissions: **Actions: Read-only** (Metadata: Read-only is added automatically)
2. Copy `.env.example` to `.env` (never committed) and set `TSM_DATA_DIR` (a
   folder outside the repo) and `GITHUB_TOKEN` (the PAT). A real environment
   variable of the same name overrides `.env`.
3. Create the venv (Python 3.12+) and install:

   ```sh
   python -m venv .venv
   .venv/Scripts/pip install -e "database[test]" -r analysis/requirements.txt   # Windows
   .venv/bin/pip install -e "database[test]" -r analysis/requirements.txt       # macOS/Linux
   .venv/Scripts/nbstripout --install   # strip notebook outputs on commit (bin/ on macOS/Linux)
   ```

### Update

```sh
.venv/Scripts/tsmdb update            # download new bundles, load new bundles
.venv/Scripts/tsmdb update --no-download   # load from the archive only (no token needed)
.venv/Scripts/tsmdb update --rebuild  # delete tsm.duckdb and reload everything from the archive
```

In Claude Code, `/tsm-update` runs it and reports. A failed download or load
is skipped, reported, and retried on the next run (exit code 1). Close
notebooks using the database before updating: DuckDB allows one writer.

### Data dir

```
$TSM_DATA_DIR/
  bundles/<bundle>.tar.xz      raw bundles, kept forever: the source of truth
  bundles/<bundle>.meta.json   GitHub artifact metadata for that bundle
  tsm.duckdb                   built from bundles/; safe to delete and rebuild
  analysis.duckdb              your own tables; never touched by update
```

### Tables and views (`tsm.duckdb`)

- `realm_prices_v` — one row per item per realm scan, timed by TSM's
  `updated_at`: `updated_at`, `observed_at`, `realm`, `realm_type`, `faction`,
  `item_id`, `name`, `market_value`, `min_buyout`, `recent`, `historical`.
- `region_prices_v` — region-wide, timed by **`observed_at`** (first bundle
  that carried the file): `observed_at`, `updated_at`, `item_id`, `name`,
  `market_value`, `historical`, `avg_sale_price`, `sale_rate`, `sold_per_day`.
  TSM republishes the region file during the day without changing `updatedAt`,
  so `updated_at` there only marks the daily batch.
- `scans_v` — every scan with `first_bundle` and `observed_at`.
- Underlying tables: `scans` (one row per distinct upstream file, keyed by
  file + sha256, timed by TSM's `updatedAt`), `realm_prices`, `region_prices`,
  `items` (latest non-empty name), `bundles`, `bundle_files` (which bundle
  carried which scan; NULL scan = missing upstream or skipped file).

Prices are copper and stored exactly as published (`0` stays `0`). Timestamps
are `TIMESTAMPTZ`; `connect()` displays them in UTC.

### Analysis

```python
import tsmdb
con = tsmdb.connect()   # analysis.duckdb (writable) + tsm.duckdb (read-only)
df = con.sql("SELECT * FROM realm_prices_v WHERE item_id = 2589").df()   # or .pl()
con.execute("CREATE TABLE my_features AS ...")   # goes into analysis.duckdb
```

Only one process can open `analysis.duckdb` for writing; use
`tsmdb.connect(analysis_read_only=True)` for a second notebook.

### Tests

```sh
.venv/Scripts/pytest database
```

## Downloading bundles by hand

GitHub wraps each artifact in a `.zip`; the `.tar.xz` is inside.

```sh
gh run download --repo Undertoe/tsm_historical_data --pattern 'tsm-forever-us-*' --dir bundles
```

## Local run (collector)

Needs only Python 3.10+. Writes a bundle to `out/` without touching GitHub:

```sh
python3 collector/tsm_snapshot.py snapshot --out out
```

Add `--previous DIR` to compare against a previous manifest (a directory with
`manifest.json` and `status.json` as written by `fetch-previous`).

## Tests (collector)

Functional tests use [AuTest](https://pypi.org/project/autest/) against a local
HTTP server serving `collector/tests/fixtures/site`. They run on every pull request, along with the database tests.

```sh
python3 -m venv .venv && .venv/bin/pip install -r collector/requirements-dev.txt
.venv/bin/autest -D collector/tests --sandbox /tmp/autest-sandbox
```

On macOS the first run may show a firewall prompt for Python; the test server
only listens on `127.0.0.1`.
