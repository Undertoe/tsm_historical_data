"""Command line: `tsmdb update [--rebuild] [--no-download] [--data-dir DIR]`."""

from __future__ import annotations

import argparse
import sys

from . import update


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tsmdb", description="Local TSM price database.")
    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser(
        "update",
        help="download every bundle artifact not yet archived, then load every "
        "archived bundle not yet in tsm.duckdb",
    )
    up.add_argument("--data-dir", help="overrides TSM_DATA_DIR from the environment / .env")
    up.add_argument(
        "--rebuild", action="store_true",
        help="delete tsm.duckdb and reload it from the raw bundles (analysis.duckdb is kept)",
    )
    up.add_argument(
        "--no-download", action="store_true",
        help="skip GitHub; only load bundles already in the archive",
    )

    args = parser.parse_args(argv)
    if args.command == "update":
        return update.run(args.data_dir, download=not args.no_download, rebuild=args.rebuild)
    return 2


if __name__ == "__main__":
    sys.exit(main())
