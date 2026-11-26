"""Persistent, idempotent lifecycle helpers for long-running GEO checks."""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from database import connect_database


def _job_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    job = dict(row)
    try:
        job["payload"] = json.loads(job.get("payload") or "{}")
    except (TypeError, ValueError):
        job["payload"] = {}
    return job


def create_or_get_detection_job(
    db_path: str,
    user_id: int,
    submission_key: str,
    payload: dict[str, Any],
    created_at: str,
) -> tuple[dict[str, Any], bool]:
    submission_key = str(submission_key or "").strip()
    if not submission_key or len(submission_key) > 128:
        raise ValueError("invalid submission key")
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    with connect_database(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM detection_jobs WHERE user_id=? AND submission_key=?",
            (user_id, submission_key),
        ).fetchone()
        if existing:
            return _job_dict(existing), False
        active = conn.execute(
            "SELECT * FROM detection_jobs WHERE user_id=? AND status IN ('queued','running') "
            "ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if active:
            return _job_dict(active), False
        job_id = secrets.token_urlsafe(18)
        try:
            conn.execute(
                "INSERT INTO detection_jobs(job_id,user_id,submission_key,payload,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (job_id, user_id, submission_key, encoded, "queued", created_at, created_at),
            )
        except sqlite3.IntegrityError:
            existing = conn.execute(
                "SELECT * FROM detection_jobs WHERE user_id=? AND submission_key=?",
                (user_id, submission_key),
            ).fetchone()
            if not existing:
                raise
            return _job_dict(existing), False
        row = conn.execute("SELECT * FROM detection_jobs WHERE job_id=?", (job_id,)).fetchone()
        return _job_dict(row), True


def get_detection_job(db_path: str, job_id: str, user_id: int) -> dict[str, Any] | None:
    with connect_database(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM detection_jobs WHERE job_id=? AND user_id=?",
            (job_id, user_id),
        ).fetchone()
    return _job_dict(row)


def claim_detection_job(
    db_path: str, job_id: str, started_at: str, lease_expires_at: str
) -> bool:
    with connect_database(db_path) as conn:
        cursor = conn.execute(
            "UPDATE detection_jobs SET status='running',started_at=?,updated_at=?,"
            "lease_expires_at=?,error='' WHERE job_id=? AND "
            "(status='queued' OR (status='running' AND lease_expires_at<?))",
            (started_at, started_at, lease_expires_at, job_id, started_at),
        )
        return cursor.rowcount == 1


def complete_detection_job(
    db_path: str,
    job_id: str,
    report_token: str,
    credit_consumed: bool,
    completed_at: str,
) -> bool:
    with connect_database(db_path) as conn:
        cursor = conn.execute(
            "UPDATE detection_jobs SET status='completed',report_token=?,credit_consumed=?,"
            "completed_at=?,updated_at=?,lease_expires_at='',error='' "
            "WHERE job_id=? AND status='running'",
            (report_token, int(bool(credit_consumed)), completed_at, completed_at, job_id),
        )
        return cursor.rowcount == 1


def fail_detection_job(db_path: str, job_id: str, error: str, completed_at: str) -> bool:
    safe_error = str(error or "检测服务暂时不可用，请稍后重试")[:240]
    with connect_database(db_path) as conn:
        cursor = conn.execute(
            "UPDATE detection_jobs SET status='failed',error=?,credit_consumed=0,"
            "completed_at=?,updated_at=?,lease_expires_at='' WHERE job_id=? AND status='running'",
            (safe_error, completed_at, completed_at, job_id),
        )
        return cursor.rowcount == 1


def requeue_interrupted_job(db_path: str, job_id: str, user_id: int, updated_at: str) -> bool:
    with connect_database(db_path) as conn:
        cursor = conn.execute(
            "UPDATE detection_jobs SET status='queued',started_at='',lease_expires_at='',updated_at=? "
            "WHERE job_id=? AND user_id=? AND status='running'",
            (updated_at, job_id, user_id),
        )
        return cursor.rowcount == 1


def recover_completed_detection_job(
    db_path: str, job_id: str, user_id: int, completed_at: str
) -> dict[str, Any] | None:
    with connect_database(db_path) as conn:
        report = conn.execute(
            "SELECT token FROM reports WHERE detection_job_id=? AND user_id=?",
            (job_id, user_id),
        ).fetchone()
        if not report:
            return None
        conn.execute(
            "UPDATE detection_jobs SET status='completed',report_token=?,credit_consumed=1,"
            "completed_at=?,updated_at=?,lease_expires_at='',error='' WHERE job_id=? AND user_id=?",
            (report["token"], completed_at, completed_at, job_id, user_id),
        )
        row = conn.execute(
            "SELECT * FROM detection_jobs WHERE job_id=? AND user_id=?",
            (job_id, user_id),
        ).fetchone()
    return _job_dict(row)


def public_detection_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job["job_id"],
        "status": job["status"],
        "report_token": job.get("report_token") or "",
        "report_url": f"/report/{job['report_token']}" if job.get("report_token") else "",
        "error": job.get("error") or "",
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
    }


async def run_detection_job(
    db_path: str,
    job_id: str,
    runner: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
    clock: Callable[[], str],
) -> dict[str, Any] | None:
    started_at = clock()
    try:
        lease_expires_at = (
            datetime.strptime(started_at, "%Y-%m-%d %H:%M:%S") + timedelta(minutes=30)
        ).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        lease_expires_at = "9999-12-31 23:59:59"
    if not claim_detection_job(db_path, job_id, started_at, lease_expires_at):
        return None
    with connect_database(db_path) as conn:
        row = conn.execute("SELECT * FROM detection_jobs WHERE job_id=?", (job_id,)).fetchone()
    job = _job_dict(row)
    if not job:
        return None
    try:
        result = await runner(job["payload"])
        report_token = str(result.get("report_token") or "")
        if not report_token:
            fail_detection_job(
                db_path,
                job_id,
                str(result.get("error") or "检测服务暂时不可用，请稍后重试"),
                clock(),
            )
        else:
            complete_detection_job(db_path, job_id, report_token, True, clock())
    except Exception:
        recovered = recover_completed_detection_job(
            db_path, job_id, int(job["user_id"]), clock()
        )
        if recovered:
            return recovered
        fail_detection_job(db_path, job_id, "检测服务暂时不可用，请稍后重试", clock())
    return get_detection_job(db_path, job_id, int(job["user_id"]))
