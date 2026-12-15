"""Local DuckDB database of TSM Forever (US) price snapshots.

    import tsmdb
    con = tsmdb.connect()
    df = con.sql("SELECT * FROM realm_prices_v WHERE item_id = 2589").df()

Pricing data from TradeSkillMaster — https://tradeskillmaster.com.
"""

from __future__ import annotations

import os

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
    con = duckdb.connect(str(paths.analysis_db), read_only=analysis_read_only)
    db = str(paths.db).replace("'", "''")
    con.execute(f"ATTACH '{db}' AS tsm (READ_ONLY)")
    con.execute("SET search_path = 'analysis.main,tsm.main'")
    con.execute("SET TimeZone = 'UTC'")  # display only; stored values are absolute
    return con
