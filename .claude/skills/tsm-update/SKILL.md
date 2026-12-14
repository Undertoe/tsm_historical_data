---
name: tsm-update
description: Pull new TSM snapshot bundles from this repo's GitHub artifacts into the local archive and DuckDB database, then report the result. Use when asked to update, sync, or pull the TSM data or database, or on /tsm-update.
---

Run the update from the repo root and report what happened.

1. Run it (append `--rebuild` only if the user asked for a rebuild, or the
   output says the schema version changed and the user agrees):
   - Windows-specific: `.venv\Scripts\tsmdb.exe update`
   - macOS/Linux-specific: `.venv/bin/tsmdb update`

   If the venv or the `tsmdb` command is missing, point the user to the setup
   steps in README.md ("Local database") instead of improvising.
2. Report briefly from the summary lines: bundles downloaded, bundles loaded,
   new vs repeated scans and rows, then every WARNING and FAILED line.
3. On failure, say what it means and the fix:
   - token / 401 / 403: the PAT in `.env` is missing, expired, or lacks
     Actions: read on this repo; the user must create a new one.
   - "Cannot open ... for writing": a notebook or other process holds
     `tsm.duckdb`; close it and rerun.
   - schema version: needs `update --rebuild` (safe: rebuilds from the raw
     bundles; `analysis.duckdb` is kept). Ask before running it.
   - a download or load failure: it is retried on the next run; rerun once,
     and if it fails again, show the message.

Do not delete anything in the data dir yourself.
