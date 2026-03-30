import sqlite3
import json
import uuid
import re
import os
import logging
from typing import List, Optional, Any
from config import DB_FILE, UPLOAD_DIR

logger = logging.getLogger("ZahiHost.DB")


def get_db():
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def validate_name(name: str) -> str:
    if not re.match(r"^[a-zA-Z0-9_]+$", name):
        raise ValueError(f"Invalid name: {name!r}")
    return name


def init_db():
    """Create core system tables on first run."""
    conn = get_db()
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS _users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT DEFAULT 'user',
                is_active INTEGER DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS _permissions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                collection TEXT NOT NULL,
                can_read INTEGER DEFAULT 1,
                can_write INTEGER DEFAULT 0,
                can_delete INTEGER DEFAULT 0,
                FOREIGN KEY(user_id) REFERENCES _users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS _api_keys (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                key_hash TEXT NOT NULL,
                user_id TEXT,
                scopes TEXT DEFAULT '[]',
                is_active INTEGER DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                last_used DATETIME
            );
            CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY,
                filename TEXT,
                original_name TEXT,
                mime_type TEXT,
                size_bytes INTEGER,
                path TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.commit()
    finally:
        conn.close()


# ── Collection helpers ──────────────────────────────────────────────────────

def list_collections() -> List[str]:
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '\\_%' ESCAPE '\\' AND name != 'images'"
        ).fetchall()
        return [r["name"] for r in rows]
    finally:
        conn.close()


def create_collection(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {table} (
                id TEXT PRIMARY KEY,
                doc TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
    finally:
        conn.close()


def drop_collection(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.commit()
    finally:
        conn.close()


def collection_exists(name: str) -> bool:
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


# ── Document helpers ────────────────────────────────────────────────────────

def upsert_document(collection: str, doc_id: str, data: dict) -> str:
    table = validate_name(collection)
    create_collection(collection)
    conn = get_db()
    try:
        conn.execute(
            f"INSERT INTO {table} (id, doc) VALUES (?, ?) "
            f"ON CONFLICT(id) DO UPDATE SET doc=excluded.doc, updated_at=CURRENT_TIMESTAMP",
            (doc_id, json.dumps(data)),
        )
        conn.commit()
        return doc_id
    finally:
        conn.close()


def insert_document(collection: str, data: dict) -> str:
    doc_id = str(uuid.uuid4())
    return upsert_document(collection, doc_id, data)


def get_document(collection: str, doc_id: str) -> Optional[dict]:
    table = validate_name(collection)
    conn = get_db()
    try:
        row = conn.execute(f"SELECT id, doc, created_at, updated_at FROM {table} WHERE id=?", (doc_id,)).fetchone()
        if not row:
            return None
        d = json.loads(row["doc"])
        d["id"] = row["id"]
        d["_created_at"] = row["created_at"]
        d["_updated_at"] = row["updated_at"]
        return d
    finally:
        conn.close()


def patch_document(collection: str, doc_id: str, patch: dict) -> Optional[dict]:
    table = validate_name(collection)
    conn = get_db()
    try:
        row = conn.execute(f"SELECT doc FROM {table} WHERE id=?", (doc_id,)).fetchone()
        if not row:
            return None
        current = json.loads(row["doc"])
        current.update(patch)
        conn.execute(
            f"UPDATE {table} SET doc=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (json.dumps(current), doc_id),
        )
        conn.commit()
        return {**current, "id": doc_id}
    finally:
        conn.close()


def delete_document(collection: str, doc_id: str) -> bool:
    table = validate_name(collection)
    conn = get_db()
    try:
        cur = conn.execute(f"DELETE FROM {table} WHERE id=?", (doc_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def query_collection(
    collection: str,
    filters: list,
    sort_field: Optional[str],
    sort_dir: str,
    limit: int,
    offset: int,
) -> List[dict]:
    table = validate_name(collection)
    if not collection_exists(table):
        return []
    ALLOWED_OPS = {"==": "=", "=": "=", "!=": "!=", ">": ">", ">=": ">=", "<": "<", "<=": "<=", "LIKE": "LIKE"}
    conn = get_db()
    try:
        sql = f"SELECT id, doc, created_at, updated_at FROM {table}"
        params: List[Any] = []
        wheres = []
        for f in filters:
            op = ALLOWED_OPS.get(f.get("operator", "="))
            if op and re.match(r"^[a-zA-Z0-9_.]+$", f.get("field", "")):
                wheres.append(f"json_extract(doc, '$.{f['field']}') {op} ?")
                params.append(f["value"])
        if wheres:
            sql += " WHERE " + " AND ".join(wheres)
        if sort_field and re.match(r"^[a-zA-Z0-9_.]+$", sort_field):
            direction = "DESC" if sort_dir.upper() == "DESC" else "ASC"
            sql += f" ORDER BY json_extract(doc, '$.{sort_field}') {direction}"
        sql += " LIMIT ? OFFSET ?"
        params += [limit, offset]
        rows = conn.execute(sql, params).fetchall()
        result = []
        for r in rows:
            d = json.loads(r["doc"])
            d["id"] = r["id"]
            d["_created_at"] = r["created_at"]
            d["_updated_at"] = r["updated_at"]
            result.append(d)
        return result
    finally:
        conn.close()


def count_collection(collection: str) -> int:
    table = validate_name(collection)
    if not collection_exists(table):
        return 0
    conn = get_db()
    try:
        row = conn.execute(f"SELECT COUNT(*) as c FROM {table}").fetchone()
        return row["c"] if row else 0
    finally:
        conn.close()


# ── Image helpers ───────────────────────────────────────────────────────────

def save_image_record(img_id: str, filename: str, original_name: str, mime_type: str, size_bytes: int, path: str):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO images (id, filename, original_name, mime_type, size_bytes, path) VALUES (?, ?, ?, ?, ?, ?)",
            (img_id, filename, original_name, mime_type, size_bytes, path),
        )
        conn.commit()
    finally:
        conn.close()


def get_image_record(img_id: str) -> Optional[dict]:
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM images WHERE id=?", (img_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_images(limit: int = 100, offset: int = 0) -> List[dict]:
    conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM images ORDER BY created_at DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()