"""Link external ordinary-user identities to local GEO users."""

from __future__ import annotations

import re
import sqlite3


EXTERNAL_PASSWORD_SENTINEL = "!external-login-only!"


def normalize_external_identity(result: dict, account: str):
    """Normalize either the dedicated bridge or ordinary-login response."""
    data = result.get("data") if result.get("code") == 0 else None
    if not isinstance(data, dict):
        return None
    user_data = data.get("user") if isinstance(data.get("user"), dict) else data
    external_id = str(user_data.get("externalUserId") or user_data.get("id") or "").strip()
    returned_phone = re.sub(r"\s+", "", str(user_data.get("phone") or ""))
    verified_account = re.sub(r"\s+", "", account)
    phone = returned_phone if re.fullmatch(r"1\d{10}", returned_phone) else verified_account
    if not external_id or not re.fullmatch(r"1\d{10}", phone):
        return None
    return {
        "external_user_id": external_id,
        "phone": phone,
        "display_name": str(user_data.get("displayName") or user_data.get("name") or "").strip(),
    }


def ensure_identity_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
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
        """
    )


def link_external_identity(
    conn: sqlite3.Connection,
    provider: str,
    external_user_id: str,
    phone: str,
    display_name: str,
    initial_credits: int,
    now: str,
    allow_existing_phone_link: bool = False,
) -> int:
    """Return the linked GEO user id without duplicating a verified phone."""
    provider = provider.strip().lower()
    external_user_id = str(external_user_id).strip()
    phone = phone.strip()
    display_name = display_name.strip() or "GEO 检测用户"
    if not provider or not external_user_id or not phone:
        raise ValueError("missing external identity")

    existing_link = conn.execute(
        "SELECT user_id, phone FROM external_identities "
        "WHERE provider=? AND external_user_id=?",
        (provider, external_user_id),
    ).fetchone()
    if existing_link:
        if existing_link["phone"] != phone:
            raise ValueError("identity conflict")
        conn.execute(
            "UPDATE external_identities SET display_name=?, last_login_at=? "
            "WHERE provider=? AND external_user_id=?",
            (display_name, now, provider, external_user_id),
        )
        return int(existing_link["user_id"])

    user = conn.execute("SELECT id FROM users WHERE phone=?", (phone,)).fetchone()
    if user:
        if not allow_existing_phone_link:
            raise ValueError("existing phone requires verification")
        user_id = int(user["id"])
    else:
        cursor = conn.execute(
            "INSERT INTO users(phone,password_hash,brand_name,credits,created_at) "
            "VALUES(?,?,?,?,?)",
            (phone, EXTERNAL_PASSWORD_SENTINEL, display_name, int(initial_credits), now),
        )
        user_id = int(cursor.lastrowid)

    conn.execute(
        "INSERT INTO external_identities(provider,external_user_id,user_id,phone,display_name,linked_at,last_login_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (provider, external_user_id, user_id, phone, display_name, now, now),
    )
    return user_id
