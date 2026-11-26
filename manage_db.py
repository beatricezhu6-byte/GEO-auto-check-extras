"""Command-line database management for GEO production deployments."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

from database import backup_database, database_status, initialize_database


APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.getenv("GEO_DB_PATH", os.path.join(APP_DIR, "geo.db"))


def default_backup_path(db_path: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups", f"geo-{stamp}.db")


def print_status(status: dict) -> None:
    print(json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GEO database management")
    parser.add_argument("--database", default=DEFAULT_DB_PATH, help="SQLite database path")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Create or safely upgrade the database")
    subparsers.add_parser("check", help="Verify schema, integrity and foreign keys")
    backup_parser = subparsers.add_parser("backup", help="Create a validated online backup")
    backup_parser.add_argument("--output", help="Backup file path")

    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            status = initialize_database(args.database)
        elif args.command == "check":
            status = database_status(args.database)
        else:
            destination = args.output or default_backup_path(args.database)
            status = backup_database(args.database, destination)
            status["backup_path"] = os.path.abspath(destination)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print_status(status)
    return 0 if status.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
