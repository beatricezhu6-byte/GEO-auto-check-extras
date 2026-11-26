"""Small, dependency-free security helpers for authentication and sessions."""


def public_cookie_secure(public_url: str) -> bool:
    return str(public_url or "").strip().lower().startswith("https://")


def security_headers() -> dict[str, str]:
    return {
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    }


def login_rate_limited(conn, scope: str, subject: str, request_ip: str, now: str, limit: int = 8) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) FROM login_failures WHERE scope=? "
        "AND failed_at>datetime(?,'-10 minutes') AND (subject=? OR request_ip=?)",
        (scope, now, subject, request_ip),
    ).fetchone()
    return int(row[0]) >= limit


def record_login_failure(conn, scope: str, subject: str, request_ip: str, now: str) -> None:
    conn.execute(
        "INSERT INTO login_failures(scope,subject,request_ip,failed_at) VALUES(?,?,?,?)",
        (scope, subject, request_ip, now),
    )
    conn.execute("DELETE FROM login_failures WHERE failed_at<datetime(?,'-1 day')", (now,))


def clear_login_failures(conn, scope: str, subject: str) -> None:
    conn.execute("DELETE FROM login_failures WHERE scope=? AND subject=?", (scope, subject))
