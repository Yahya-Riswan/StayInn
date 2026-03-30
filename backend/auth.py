import uuid
import hashlib
import hmac
import json
import time
import base64
import logging
import re
from typing import Optional, List
from database import get_db, validate_name

logger = logging.getLogger("ZahiHost.Auth")

# ── Password hashing ────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    salt = uuid.uuid4().hex
    hashed = hashlib.sha256((salt + password).encode()).hexdigest()
    return f"{salt}:{hashed}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, hashed = stored.split(":", 1)
        return hmac.compare_digest(hashed, hashlib.sha256((salt + password).encode()).hexdigest())
    except Exception:
        return False


# ── Simple JWT (no external library needed) ─────────────────────────────────

def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    pad = 4 - len(s) % 4
    return base64.urlsafe_b64decode(s + "=" * (pad % 4))


def create_jwt(payload: dict, secret: str, expires_in: int = 86400) -> str:
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = {**payload, "iat": int(time.time()), "exp": int(time.time()) + expires_in}
    body = _b64url(json.dumps(payload).encode())
    sig_input = f"{header}.{body}".encode()
    signature = hmac.new(secret.encode(), sig_input, hashlib.sha256).digest()
    return f"{header}.{body}.{_b64url(signature)}"


def decode_jwt(token: str, secret: str) -> Optional[dict]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header, body, sig = parts
        sig_input = f"{header}.{body}".encode()
        expected = hmac.new(secret.encode(), sig_input, hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_decode(sig), expected):
            return None
        payload = json.loads(_b64url_decode(body))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


# ── User management ─────────────────────────────────────────────────────────

def create_user(username: str, password: str, role: str = "user") -> dict:
    user_id = str(uuid.uuid4())
    pw_hash = hash_password(password)
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO _users (id, username, password_hash, role) VALUES (?, ?, ?, ?)",
            (user_id, username, pw_hash, role),
        )
        conn.commit()
        return {"id": user_id, "username": username, "role": role}
    finally:
        conn.close()


def authenticate_user(username: str, password: str) -> Optional[dict]:
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT * FROM _users WHERE username=? AND is_active=1", (username,)
        ).fetchone()
        if row and verify_password(password, row["password_hash"]):
            return {"id": row["id"], "username": row["username"], "role": row["role"]}
        return None
    finally:
        conn.close()


def get_user(user_id: str) -> Optional[dict]:
    conn = get_db()
    try:
        row = conn.execute("SELECT id, username, role, is_active, created_at FROM _users WHERE id=?", (user_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_users() -> List[dict]:
    conn = get_db()
    try:
        rows = conn.execute("SELECT id, username, role, is_active, created_at FROM _users ORDER BY created_at").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def update_user(user_id: str, updates: dict) -> bool:
    allowed = {"role", "is_active"}
    fields = {k: v for k, v in updates.items() if k in allowed}
    if not fields:
        return False
    conn = get_db()
    try:
        set_clause = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE _users SET {set_clause} WHERE id=?", (*fields.values(), user_id))
        conn.commit()
        return True
    finally:
        conn.close()


def delete_user(user_id: str) -> bool:
    conn = get_db()
    try:
        cur = conn.execute("DELETE FROM _users WHERE id=?", (user_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def change_password(user_id: str, new_password: str) -> bool:
    pw_hash = hash_password(new_password)
    conn = get_db()
    try:
        conn.execute("UPDATE _users SET password_hash=? WHERE id=?", (pw_hash, user_id))
        conn.commit()
        return True
    finally:
        conn.close()


def ensure_admin_exists():
    """Ensure at least one admin user exists."""
    conn = get_db()
    try:
        row = conn.execute("SELECT id FROM _users WHERE role='admin' LIMIT 1").fetchone()
        if not row:
            create_user("admin", "admin123", "admin")
            logger.info("Created default admin user (admin/admin123)")
    finally:
        conn.close()


# ── Permissions ─────────────────────────────────────────────────────────────

def set_permission(user_id: str, collection: str, can_read: bool, can_write: bool, can_delete: bool):
    perm_id = str(uuid.uuid4())
    conn = get_db()
    try:
        existing = conn.execute(
            "SELECT id FROM _permissions WHERE user_id=? AND collection=?", (user_id, collection)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE _permissions SET can_read=?, can_write=?, can_delete=? WHERE id=?",
                (int(can_read), int(can_write), int(can_delete), existing["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO _permissions (id, user_id, collection, can_read, can_write, can_delete) VALUES (?,?,?,?,?,?)",
                (perm_id, user_id, collection, int(can_read), int(can_write), int(can_delete)),
            )
        conn.commit()
    finally:
        conn.close()


def get_permissions(user_id: str) -> List[dict]:
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT p.*, u.username FROM _permissions p JOIN _users u ON p.user_id=u.id WHERE p.user_id=?",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_all_permissions() -> List[dict]:
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT p.*, u.username FROM _permissions p JOIN _users u ON p.user_id=u.id ORDER BY u.username, p.collection"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def check_permission(user_id: str, collection: str, action: str, role: str = "user") -> bool:
    """Returns True if user has permission. Admins bypass all checks."""
    if role == "admin":
        return True
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT * FROM _permissions WHERE user_id=? AND (collection=? OR collection='*')",
            (user_id, collection),
        ).fetchone()
        if not row:
            return False
        if action == "read":
            return bool(row["can_read"])
        elif action == "write":
            return bool(row["can_write"])
        elif action == "delete":
            return bool(row["can_delete"])
        return False
    finally:
        conn.close()


def delete_permission(perm_id: str) -> bool:
    conn = get_db()
    try:
        cur = conn.execute("DELETE FROM _permissions WHERE id=?", (perm_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ── API Keys ────────────────────────────────────────────────────────────────

def create_api_key(name: str, user_id: Optional[str], scopes: List[str]) -> dict:
    key_id = str(uuid.uuid4())
    raw_key = f"zhk_{uuid.uuid4().hex}{uuid.uuid4().hex}"
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO _api_keys (id, name, key_hash, user_id, scopes) VALUES (?, ?, ?, ?, ?)",
            (key_id, name, key_hash, user_id, json.dumps(scopes)),
        )
        conn.commit()
        return {"id": key_id, "name": name, "key": raw_key, "scopes": scopes}
    finally:
        conn.close()


def verify_api_key(raw_key: str) -> Optional[dict]:
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT ak.*, u.role FROM _api_keys ak LEFT JOIN _users u ON ak.user_id=u.id WHERE ak.key_hash=? AND ak.is_active=1",
            (key_hash,),
        ).fetchone()
        if row:
            conn.execute("UPDATE _api_keys SET last_used=CURRENT_TIMESTAMP WHERE id=?", (row["id"],))
            conn.commit()
            return {
                "id": row["id"],
                "user_id": row["user_id"],
                "scopes": json.loads(row["scopes"] or "[]"),
                "role": row["role"] or "user",
            }
        return None
    finally:
        conn.close()


def list_api_keys() -> List[dict]:
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT ak.id, ak.name, ak.user_id, ak.scopes, ak.is_active, ak.created_at, ak.last_used, u.username "
            "FROM _api_keys ak LEFT JOIN _users u ON ak.user_id=u.id ORDER BY ak.created_at DESC"
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["scopes"] = json.loads(d.get("scopes") or "[]")
            result.append(d)
        return result
    finally:
        conn.close()


def revoke_api_key(key_id: str) -> bool:
    conn = get_db()
    try:
        cur = conn.execute("UPDATE _api_keys SET is_active=0 WHERE id=?", (key_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()