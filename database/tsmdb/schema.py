"""DuckDB schema for tsm.duckdb.

tsm.duckdb holds only what the bundles say, so it can always be rebuilt from
the raw archive. Bump SCHEMA_VERSION whenever the tables, views or load rules
change; an existing database with another version must be rebuilt.
"""

from __future__ import annotations

import duckdb

SCHEMA_VERSION = 2

DDL = """
CREATE TABLE meta (
    key   VARCHAR PRIMARY KEY,
    value VARCHAR NOT NULL
);

-- One row per loaded bundle. Artifact fields come from <bundle>.meta.json.
CREATE TABLE bundles (
    bundle              VARCHAR PRIMARY KEY,   -- tsm-forever-us-YYYYMMDDTHHMMSSZ
    bundle_time         TIMESTAMPTZ NOT NULL,  -- snapshot workflow start (UTC)
    artifact_id         BIGINT,
    artifact_created_at TIMESTAMPTZ,
    artifact_expires_at TIMESTAMPTZ,
    workflow_run_id     BIGINT,
    loaded_at           TIMESTAMPTZ NOT NULL
);

CREATE SEQUENCE scan_ids START 1;

-- One row per distinct upstream file. The same file carried by several
-- bundles is stored once (identified by file + sha256).
CREATE TABLE scans (
    scan_id    INTEGER PRIMARY KEY DEFAULT nextval('scan_ids'),
    file       VARCHAR NOT NULL,      -- e.g. realm_pvp-horde_items.csv
    sha256     VARCHAR NOT NULL,
    source     VARCHAR NOT NULL,      -- 'realm' | 'region'
    realm      VARCHAR,               -- e.g. 'roleplay-pvp-horde'; NULL for region
    realm_type VARCHAR,               -- e.g. 'roleplay-pvp'
    faction    VARCHAR,               -- 'horde' | 'alliance'
    updated_at TIMESTAMPTZ NOT NULL,  -- TSM's updatedAt (scan time)
    row_count  INTEGER NOT NULL,
    UNIQUE (file, sha256)
);

-- Every manifest entry of every loaded bundle. scan_id is NULL when the file
-- was missing upstream (zero checksum) or is a file the loader skips.
CREATE TABLE bundle_files (
    bundle  VARCHAR NOT NULL,
    file    VARCHAR NOT NULL,
    sha256  VARCHAR NOT NULL,
    scan_id INTEGER,
    PRIMARY KEY (bundle, file)
);

-- Prices are copper, stored exactly as TSM publishes them (0 stays 0).
CREATE TABLE realm_prices (
    scan_id      INTEGER NOT NULL,
    item_id      INTEGER NOT NULL,
    market_value BIGINT,
    min_buyout   BIGINT,
    recent       BIGINT,
    historical   BIGINT
);

CREATE TABLE region_prices (
    scan_id        INTEGER NOT NULL,
    item_id        INTEGER NOT NULL,
    market_value   BIGINT,
    historical     BIGINT,
    avg_sale_price BIGINT,
    sale_rate      DOUBLE,
    sold_per_day   DOUBLE
);

-- Latest non-empty name per item (by scan time, not load order).
CREATE TABLE items (
    item_id         INTEGER PRIMARY KEY,
    name            VARCHAR NOT NULL,
    name_updated_at TIMESTAMPTZ NOT NULL
);

-- Every scan with the first bundle that carried it. observed_at is that
-- bundle's time: when we first saw the file, as opposed to TSM's updatedAt.
CREATE VIEW scans_v AS
SELECT s.*, f.first_bundle, f.observed_at
FROM scans s
JOIN (
    SELECT bf.scan_id, min(bf.bundle) AS first_bundle, min(b.bundle_time) AS observed_at
    FROM bundle_files bf JOIN bundles b USING (bundle)
    WHERE bf.scan_id IS NOT NULL GROUP BY bf.scan_id
) f USING (scan_id);

-- Realm scans to use for analysis, timed by updated_at. If TSM republishes a
-- realm file with the same updatedAt but different contents, both are stored
-- and the one first seen in the newest bundle wins.
CREATE VIEW current_realm_scans AS
SELECT * FROM scans_v WHERE source = 'realm'
QUALIFY row_number() OVER (
    PARTITION BY file, updated_at ORDER BY first_bundle DESC, scan_id DESC
) = 1;

CREATE VIEW realm_prices_v AS
SELECT s.updated_at, s.observed_at, s.realm, s.realm_type, s.faction,
       p.item_id, i.name,
       p.market_value, p.min_buyout, p.recent, p.historical,
       p.scan_id
FROM realm_prices p
JOIN current_realm_scans s USING (scan_id)
LEFT JOIN items i USING (item_id);

-- TSM republishes the region file during the day without changing updatedAt
-- (marketValue and soldPerDay move). So every region scan is kept, and its
-- time axis is observed_at; updated_at marks TSM's daily batch.
CREATE VIEW region_prices_v AS
SELECT s.observed_at, s.updated_at,
       p.item_id, i.name,
       p.market_value, p.historical, p.avg_sale_price, p.sale_rate, p.sold_per_day,
       p.scan_id
FROM region_prices p
JOIN scans_v s USING (scan_id)
LEFT JOIN items i USING (item_id);
"""


class SchemaMismatch(RuntimeError):
    pass


def create(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("BEGIN")
    con.execute(DDL)
    con.execute("INSERT INTO meta VALUES ('schema_version', ?)", [str(SCHEMA_VERSION)])
    con.execute("COMMIT")


def version(con: duckdb.DuckDBPyConnection) -> int | None:
    """Schema version of an open database, or None if it has no meta table."""
    try:
        row = con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except duckdb.CatalogException:
        return None
    return int(row[0]) if row else None


def check(con: duckdb.DuckDBPyConnection) -> None:
    found = version(con)
    if found != SCHEMA_VERSION:
        raise SchemaMismatch(
            f"tsm.duckdb has schema version {found}, this code expects {SCHEMA_VERSION}. "
            "Run `tsmdb update --rebuild` to rebuild it from the raw bundles."
        )
