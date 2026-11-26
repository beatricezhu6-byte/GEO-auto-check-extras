"""Safely revoke still-unconsumed legacy registration credits."""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path


ACTION = "取消注册赠送检测次数"
REASON = "取消注册免费检测"


def eligible_user_ids(conn: sqlite3.Connection, cutoff: str) -> list[int]:
    rows = conn.execute(
        """
        SELECT u.id
          FROM users u
         WHERE u.created_at < ?
           AND u.credits > 0
           AND NOT EXISTS (SELECT 1 FROM reports r WHERE r.user_id=u.id)
           AND NOT EXISTS (
               SELECT 1 FROM admin_actions a
                WHERE a.action=? AND a.target_type='merchant'
                  AND a.target_id=CAST(u.id AS TEXT)
           )
         ORDER BY u.id
        """,
        (cutoff, ACTION),
    ).fetchall()
    return [int(row[0]) for row in rows]


def apply_removals(conn: sqlite3.Connection, cutoff: str, applied_at: str) -> int:
    user_ids = eligible_user_ids(conn, cutoff)
    for user_id in user_ids:
        before = int(conn.execute("SELECT credits FROM users WHERE id=?", (user_id,)).fetchone()[0])
        after = before - 1
        conn.execute("UPDATE users SET credits=? WHERE id=?", (after, user_id))
        conn.execute(
            """INSERT INTO admin_actions
               (operator,action,target_type,target_id,detail,created_at)
               VALUES(?,?,?,?,?,?)""",
            (
                "system",
                ACTION,
                "merchant",
                str(user_id),
                json.dumps(
                    {"before": before, "delta": -1, "after": after, "reason": REASON},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                applied_at,
            ),
        )
    return len(user_ids)


def backup_database(conn: sqlite3.Connection, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(destination) as backup:
        conn.backup(backup)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--cutoff", default="2026-11-12 00:00:00")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup")
    args = parser.parse_args()

    database = Path(args.database).resolve()
    with sqlite3.connect(database) as conn:
        user_ids = eligible_user_ids(conn, args.cutoff)
        print(json.dumps({"eligible_count": len(user_ids), "apply": args.apply}, ensure_ascii=False))
        if not args.apply:
            return 0
        if not args.backup:
            parser.error("--backup is required with --apply")
        backup_database(conn, Path(args.backup).resolve())
        applied_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with conn:
            changed = apply_removals(conn, args.cutoff, applied_at)
        print(json.dumps({"applied_count": changed, "backup": str(Path(args.backup).resolve())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
