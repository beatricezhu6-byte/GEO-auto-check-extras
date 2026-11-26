"""Production database lifecycle for the GEO service.

The application currently runs as a single server process, so SQLite remains
the appropriate storage engine.  This module makes that SQLite database a
managed asset: versioned schema, safe legacy upgrades, WAL mode, health
checks, useful indexes and consistent online backups.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator


SCHEMA_VERSION = 1
EXPECTED_TABLES = {
    "schema_migrations",
    "users",
    "sessions",
    "admin_sessions",
    "admin_notes",
    "admin_actions",
    "reports",
    "orders",
    "appointments",
    "events",
    "sms_codes",
    "external_identities",
    "login_failures",
    "action_limits",
    "database_size_samples",
    "detection_jobs",
}


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    brand_name TEXT NOT NULL,
    industry TEXT DEFAULT '',
    city TEXT DEFAULT '',
    district TEXT DEFAULT '',
    credits INTEGER NOT NULL DEFAULT 0 CHECK (credits >= 0),
    membership TEXT NOT NULL DEFAULT '体验版',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS external_identities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    external_user_id TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    phone TEXT NOT NULL,
    display_name TEXT DEFAULT '',
    linked_at TEXT NOT NULL,
    last_login_at TEXT NOT NULL,
    UNIQUE(provider, external_user_id),
    UNIQUE(provider, user_id)
);

CREATE INDEX IF NOT EXISTS idx_external_identities_user
    ON external_identities(user_id);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_sessions (
    token_hash TEXT PRIMARY KEY,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operator TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    brand_name TEXT NOT NULL,
    industry TEXT DEFAULT '',
    city TEXT DEFAULT '',
    district TEXT DEFAULT '',
    score REAL NOT NULL,
    grade TEXT NOT NULL,
    payload TEXT NOT NULL,
    is_public INTEGER NOT NULL DEFAULT 0,
    detection_job_id TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    product_code TEXT NOT NULL,
    product_name TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount >= 0),
    credits INTEGER NOT NULL DEFAULT 0 CHECK (credits >= 0),
    status TEXT NOT NULL DEFAULT 'pending',
    source TEXT DEFAULT '',
    payment_provider TEXT DEFAULT '',
    transaction_id TEXT DEFAULT '',
    payment_code_url TEXT DEFAULT '',
    payment_payload TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    paid_at TEXT
);

CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    brand_name TEXT DEFAULT '',
    industry TEXT DEFAULT '',
    name TEXT DEFAULT '',
    phone TEXT NOT NULL,
    visibility_score REAL DEFAULT 0,
    ref_code TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT '待联系',
    service_type TEXT DEFAULT '报告解读',
    preferred_time TEXT DEFAULT '',
    note TEXT DEFAULT '',
    admin_note TEXT DEFAULT '',
    report_token TEXT DEFAULT '',
    updated_at TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    visitor_id TEXT DEFAULT '',
    variant TEXT DEFAULT '',
    event TEXT DEFAULT '',
    ref TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sms_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT NOT NULL,
    purpose TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    verified_at TEXT DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    request_ip TEXT DEFAULT '',
    provider_id TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS detection_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    submission_key TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    report_token TEXT DEFAULT '',
    error TEXT DEFAULT '',
    credit_consumed INTEGER NOT NULL DEFAULT 0 CHECK (credit_consumed IN (0,1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT DEFAULT '',
    completed_at TEXT DEFAULT '',
    lease_expires_at TEXT DEFAULT '',
    UNIQUE(user_id, submission_key)
);

CREATE TABLE IF NOT EXISTS login_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    subject TEXT NOT NULL,
    request_ip TEXT NOT NULL DEFAULT '',
    failed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS action_limits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    subject TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS database_size_samples (
    sample_day TEXT PRIMARY KEY,
    size_bytes INTEGER NOT NULL,
    sampled_at TEXT NOT NULL
);
"""


INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_sessions_user_expires
    ON sessions(user_id, expires_at);
CREATE INDEX IF NOT EXISTS idx_admin_sessions_expires
    ON admin_sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_admin_notes_user_created
    ON admin_notes(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_admin_actions_target_created
    ON admin_actions(target_type, target_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_reports_user_created
    ON reports(user_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_reports_detection_job
    ON reports(detection_job_id) WHERE detection_job_id != '';
CREATE UNIQUE INDEX IF NOT EXISTS idx_detection_jobs_user_submission
    ON detection_jobs(user_id, submission_key);
CREATE INDEX IF NOT EXISTS idx_detection_jobs_status_updated
    ON detection_jobs(status, updated_at);
CREATE INDEX IF NOT EXISTS idx_orders_user_created
    ON orders(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_status_created
    ON orders(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_appointments_user_created
    ON appointments(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_appointments_status_created
    ON appointments(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_user_created
    ON events(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_created
    ON events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sms_codes_phone_purpose
    ON sms_codes(phone, purpose, sent_at DESC);
CREATE INDEX IF NOT EXISTS idx_sms_codes_ip_sent
    ON sms_codes(request_ip, sent_at DESC);
CREATE INDEX IF NOT EXISTS idx_login_failures_scope_subject_time
    ON login_failures(scope, subject, failed_at DESC);
CREATE INDEX IF NOT EXISTS idx_login_failures_scope_ip_time
    ON login_failures(scope, request_ip, failed_at DESC);
CREATE INDEX IF NOT EXISTS idx_action_limits_action_subject_time
    ON action_limits(action, subject, created_at DESC);
"""


LEGACY_COLUMNS = {
    "reports": (
        ("is_public", "INTEGER NOT NULL DEFAULT 1"),
        ("detection_job_id", "TEXT DEFAULT ''"),
    ),
    "orders": (
        ("payment_provider", "TEXT DEFAULT ''"),
        ("transaction_id", "TEXT DEFAULT ''"),
        ("payment_code_url", "TEXT DEFAULT ''"),
        ("payment_payload", "TEXT DEFAULT ''"),
    ),
    "appointments": (
        ("service_type", "TEXT DEFAULT '报告解读'"),
        ("preferred_time", "TEXT DEFAULT ''"),
        ("note", "TEXT DEFAULT ''"),
        ("admin_note", "TEXT DEFAULT ''"),
        ("report_token", "TEXT DEFAULT ''"),
        ("updated_at", "TEXT DEFAULT ''"),
    ),
    "detection_jobs": (
        ("lease_expires_at", "TEXT DEFAULT ''"),
    ),
}


def normalize_database_path(path: str) -> str:
    if not path or not str(path).strip():
        raise ValueError("database path is required")
    return os.path.abspath(os.path.expanduser(str(path)))


@contextmanager
def connect_database(path: str) -> Iterator[sqlite3.Connection]:
    db_path = normalize_database_path(path)
    conn = sqlite3.connect(db_path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=20000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_legacy_columns(conn: sqlite3.Connection) -> None:
    for table, columns in LEGACY_COLUMNS.items():
        existing = {
            row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for name, definition in columns:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def initialize_database(path: str) -> dict[str, Any]:
    db_path = normalize_database_path(path)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)

    with connect_database(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(SCHEMA_SQL)
        _ensure_legacy_columns(conn)
        conn.executescript(INDEX_SQL)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(?,?,?)",
            (
                SCHEMA_VERSION,
                "persistent idempotent background detection jobs",
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )

    return database_status(db_path)


def database_status(path: str) -> dict[str, Any]:
    db_path = normalize_database_path(path)
    if not os.path.isfile(db_path):
        return {
            "ok": False,
            "exists": False,
            "schema_version": 0,
            "integrity": "missing",
            "missing_tables": sorted(EXPECTED_TABLES),
            "foreign_key_violations": 0,
            "journal_mode": "",
            "size_bytes": 0,
        }

    with connect_database(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        missing_tables = sorted(EXPECTED_TABLES - tables)
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_key_violations = len(conn.execute("PRAGMA foreign_key_check").fetchall())
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        schema_version = 0
        if "schema_migrations" in tables:
            row = conn.execute(
                "SELECT COALESCE(MAX(version),0) FROM schema_migrations"
            ).fetchone()
            schema_version = int(row[0])

    return {
        "ok": (
            integrity == "ok"
            and not missing_tables
            and foreign_key_violations == 0
            and schema_version == SCHEMA_VERSION
        ),
        "exists": True,
        "schema_version": schema_version,
        "integrity": integrity,
        "missing_tables": missing_tables,
        "foreign_key_violations": foreign_key_violations,
        "journal_mode": journal_mode,
        "size_bytes": os.path.getsize(db_path),
    }


def record_database_size_sample(path: str, sample_day: str = "") -> dict[str, int | str]:
    db_path = normalize_database_path(path)
    day = sample_day or datetime.now().strftime("%Y-%m-%d")
    size = os.path.getsize(db_path)
    with connect_database(db_path) as conn:
        previous = conn.execute(
            "SELECT size_bytes FROM database_size_samples WHERE sample_day<? ORDER BY sample_day DESC LIMIT 1",
            (day,),
        ).fetchone()
        conn.execute(
            "INSERT INTO database_size_samples(sample_day,size_bytes,sampled_at) VALUES(?,?,?) "
            "ON CONFLICT(sample_day) DO UPDATE SET size_bytes=excluded.size_bytes,sampled_at=excluded.sampled_at",
            (day, size, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
    return {"sample_day": day, "size_bytes": size, "growth_bytes": size - int(previous[0]) if previous else 0}


def admin_database_snapshot(path: str) -> dict[str, Any]:
    """Return a read-only, non-sensitive database summary for administrators.

    The response deliberately excludes the database path, row contents,
    credentials, session tokens and any facility for running arbitrary SQL.
    Table names are a fixed internal allowlist rather than request input.
    """
    status = database_status(path)
    health = {
        "ok": bool(status["ok"]),
        "exists": bool(status["exists"]),
        "schema_version": int(status["schema_version"]),
        "integrity": str(status["integrity"]),
        "foreign_key_violations": int(status["foreign_key_violations"]),
        "journal_mode": str(status["journal_mode"]),
        "size_bytes": int(status["size_bytes"]),
    }
    record_tables = ("users", "reports", "orders", "appointments", "events")
    records = {table: 0 for table in record_tables}
    latest_activity_at = ""

    if status["exists"]:
        with connect_database(path) as conn:
            for table in record_tables:
                records[table] = int(
                    conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                )
            latest_activity_at = str(
                conn.execute(
                    "SELECT COALESCE(MAX(created_at),'') FROM ("
                    "SELECT created_at FROM users UNION ALL "
                    "SELECT created_at FROM reports UNION ALL "
                    "SELECT created_at FROM orders UNION ALL "
                    "SELECT created_at FROM appointments UNION ALL "
                    "SELECT created_at FROM events)"
                ).fetchone()[0]
            )

    return {
        "health": health,
        "records": records,
        "latest_activity_at": latest_activity_at,
    }


def backup_database(source_path: str, destination_path: str) -> dict[str, Any]:
    source = normalize_database_path(source_path)
    destination = normalize_database_path(destination_path)
    if not os.path.isfile(source):
        raise FileNotFoundError(source)
    if source == destination:
        raise ValueError("backup destination must differ from source")

    os.makedirs(os.path.dirname(destination), exist_ok=True)
    with connect_database(source) as source_conn:
        destination_conn = sqlite3.connect(destination, timeout=20)
        try:
            source_conn.backup(destination_conn)
            destination_conn.commit()
        finally:
            destination_conn.close()

    status = database_status(destination)
    if not status["ok"]:
        raise RuntimeError(f"database backup validation failed: {status}")
    return status
