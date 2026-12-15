"""Local DuckDB database of TSM Forever (US) price snapshots.

    import tsmdb
    con = tsmdb.connect()
    df = con.sql("SELECT * FROM realm_prices_v WHERE item_id = 2589").df()

Pricing data from TradeSkillMaster — https://tradeskillmaster.com.
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb

from . import config

__all__ = ["connect"]


def connect(
    data_dir: str | os.PathLike | None = None, analysis_read_only: bool = False
) -> duckdb.DuckDBPyConnection:
    """Open analysis.duckdb (yours, writable) with tsm.duckdb attached read-only.

    Unqualified names resolve to your analysis tables first, then to the TSM
    tables and views (`realm_prices_v`, `region_prices_v`, ...). New tables go
    into analysis.duckdb, which survives `tsmdb update --rebuild`.

    DuckDB allows one writing process per file: close this connection before
    running `tsmdb update`, and pass analysis_read_only=True to open a second
    notebook at the same time.
    """
    paths = config.paths(data_dir)
    if not paths.db.exists():
        raise FileNotFoundError(f"{paths.db} does not exist yet; run `tsmdb update` first.")
    if not paths.analysis_db.exists():
        duckdb.connect(str(paths.analysis_db)).close()  # read-only needs the file
    try:
        con = duckdb.connect(str(paths.analysis_db), read_only=analysis_read_only)
    except duckdb.ConnectionException as exc:
        raise RuntimeError(
            "analysis.duckdb is already open in this process with a different "
            f"analysis_read_only setting ({exc}). Restart the kernel, or use the same setting."
        ) from exc
    # DuckDB shares one instance per file within a process, so a second
    # connect() (e.g. a notebook re-running its setup cell) already has tsm.
    attached = con.execute(
        "SELECT path FROM duckdb_databases() WHERE database_name = 'tsm'"
    ).fetchone()
    if attached is None:
        db = str(paths.db).replace("'", "''")
        con.execute(f"ATTACH '{db}' AS tsm (READ_ONLY)")
    elif Path(attached[0]).resolve() != paths.db.resolve():
        raise RuntimeError(f"A different database is already attached as 'tsm': {attached[0]}")
    con.execute("SET search_path = 'analysis.main,tsm.main'")
    con.execute("SET TimeZone = 'UTC'")  # display only; stored values are absolute
    return con
