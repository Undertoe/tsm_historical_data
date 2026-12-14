"""Load one verified bundle into tsm.duckdb, all or nothing."""

from __future__ import annotations

import csv
import datetime as dt
import io
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from .bundle import ZERO_SHA, Bundle, FileKind, bundle_time, classify


class LoadError(RuntimeError):
    pass


@dataclass
class LoadResult:
    new_scans: int = 0
    reused_scans: int = 0
    rows: int = 0
    warnings: list[str] = field(default_factory=list)


def _header(data: bytes) -> list[str]:
    first = data.split(b"\n", 1)[0].decode("utf-8-sig").strip("\r")
    return next(csv.reader(io.StringIO(first)))


def _sql_str(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def load_bundle(
    con: duckdb.DuckDBPyConnection, bundle: Bundle, meta: dict | None = None
) -> LoadResult:
    """Insert `bundle` in one transaction. Any error rolls it back entirely."""
    result = LoadResult(warnings=list(bundle.warnings))
    with tempfile.TemporaryDirectory(prefix="tsmdb-") as tmp:
        con.execute("BEGIN")
        try:
            _insert_bundle_row(con, bundle, meta)
            for filename, digest in sorted(bundle.manifest.items()):
                scan_id = None
                kind = classify(filename)
                if digest == ZERO_SHA:
                    pass  # missing upstream in this run; recorded, nothing to load
                elif kind is None:
                    result.warnings.append(f"{bundle.name}: unknown file {filename} skipped")
                else:
                    scan_id = _existing_scan(con, filename, digest)
                    if scan_id is not None:
                        result.reused_scans += 1
                    else:
                        scan_id, rows = _load_scan(
                            con, bundle.name, filename, digest, kind,
                            bundle.files[filename], Path(tmp), result.warnings,
                        )
                        result.new_scans += 1
                        result.rows += rows
                con.execute(
                    "INSERT INTO bundle_files VALUES (?, ?, ?, ?)",
                    [bundle.name, filename, digest, scan_id],
                )
            con.execute("COMMIT")
        except Exception as exc:
            con.execute("ROLLBACK")
            if isinstance(exc, LoadError):
                raise
            raise LoadError(f"{bundle.name}: {type(exc).__name__}: {exc}") from exc
    return result


def _insert_bundle_row(con, bundle: Bundle, meta: dict | None) -> None:
    meta = meta or {}
    run = meta.get("workflow_run") or {}
    con.execute(
        "INSERT INTO bundles VALUES (?, ?, ?, ?::TIMESTAMPTZ, ?::TIMESTAMPTZ, ?, now())",
        [
            bundle.name,
            bundle_time(bundle.name),
            meta.get("id"),
            meta.get("created_at"),
            meta.get("expires_at"),
            run.get("id"),
        ],
    )


def _existing_scan(con, filename: str, digest: str) -> int | None:
    row = con.execute(
        "SELECT scan_id FROM scans WHERE file = ? AND sha256 = ?", [filename, digest]
    ).fetchone()
    return row[0] if row else None


def _load_scan(
    con, bundle_name: str, filename: str, digest: str, kind: FileKind,
    data: bytes, tmp: Path, warnings: list[str],
) -> tuple[int, int]:
    where = f"{bundle_name}: {filename}"
    header = _header(data)
    missing = [c for c in kind.columns if c not in header]
    if missing:
        raise LoadError(f"{where}: expected column(s) missing: {', '.join(missing)}")
    extra = [c for c in header if c not in kind.columns]
    if extra:
        warnings.append(f"{where}: new column(s) not loaded: {', '.join(extra)}")

    path = tmp / filename
    path.write_bytes(data)
    con.execute("DROP TABLE IF EXISTS staging")
    # all_varchar + explicit casts below: a value that does not fit fails the
    # bundle instead of being guessed at. Empty fields read as NULL.
    con.execute(
        f"CREATE TEMP TABLE staging AS SELECT * FROM read_csv({_sql_str(path)}, "
        "header = true, all_varchar = true, delim = ',', quote = '\"', escape = '\"')"
    )
    rows, distinct_ts, distinct_items = con.execute(
        'SELECT count(*), count(DISTINCT "updatedAt"), count(DISTINCT "itemId") FROM staging'
    ).fetchone()
    if rows == 0:
        raise LoadError(f"{where}: no data rows")
    if distinct_ts != 1:
        raise LoadError(f"{where}: expected one updatedAt value, found {distinct_ts}")
    if distinct_items != rows:
        warnings.append(f"{where}: {rows - distinct_items} duplicate itemId row(s)")
    updated_at = con.execute(
        'SELECT CAST(any_value("updatedAt") AS TIMESTAMPTZ) FROM staging'
    ).fetchone()[0]

    same_time = con.execute(
        "SELECT count(*) FROM scans WHERE file = ? AND updated_at = ?", [filename, updated_at]
    ).fetchone()[0]
    # Region republishes under the same updatedAt are routine (see schema.py).
    if same_time and kind.source == "realm":
        warnings.append(
            f"{where}: same updatedAt ({updated_at.astimezone(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ}) "
            "as an earlier scan but different "
            "contents; both kept, views use this newer one"
        )

    scan_id = con.execute(
        "INSERT INTO scans (file, sha256, source, realm, realm_type, faction, updated_at, row_count) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING scan_id",
        [filename, digest, kind.source, kind.realm, kind.realm_type, kind.faction, updated_at, rows],
    ).fetchone()[0]

    if kind.source == "realm":
        con.execute(
            """
            INSERT INTO realm_prices
            SELECT ?, CAST("itemId" AS INTEGER),
                   CAST("marketValue" AS BIGINT), CAST("minBuyout" AS BIGINT),
                   CAST("recent" AS BIGINT), CAST("historical" AS BIGINT)
            FROM staging
            """,
            [scan_id],
        )
    else:
        con.execute(
            """
            INSERT INTO region_prices
            SELECT ?, CAST("itemId" AS INTEGER),
                   CAST("marketValue" AS BIGINT), CAST("historical" AS BIGINT),
                   CAST("avgSalePrice" AS BIGINT),
                   CAST("saleRate" AS DOUBLE), CAST("soldPerDay" AS DOUBLE)
            FROM staging
            """,
            [scan_id],
        )

    # Newest scan time wins, so load order does not matter.
    con.execute(
        """
        INSERT INTO items
        SELECT CAST("itemId" AS INTEGER), any_value(name), ?
        FROM staging WHERE name IS NOT NULL AND name <> ''
        GROUP BY 1
        ON CONFLICT (item_id) DO UPDATE
            SET name = excluded.name, name_updated_at = excluded.name_updated_at
            WHERE excluded.name_updated_at >= items.name_updated_at
        """,
        [updated_at],
    )
    con.execute("DROP TABLE staging")
    return scan_id, rows
