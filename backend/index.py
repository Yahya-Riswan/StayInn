import os
import sys
import json
import socket
import threading
import sqlite3
import re
import uuid
import logging
import ctypes
import base64
import hashlib
import hmac
import secrets
import time
from typing import Any, List, Optional
from ctypes import wintypes

import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Body, File, UploadFile, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import FileResponse
from pydantic import BaseModel
from pyngrok import ngrok

# ==========================================
# 1. LOGGING SETUP & GUI HANDLER
# ==========================================
# We define a custom handler to send logs to the Tkinter Textbox safely
class GUILogHandler(logging.Handler):
    def __init__(self, text_widget):
        super().__init__()
        self.text_widget = text_widget

    def emit(self, record):
        msg = self.format(record)
        # Thread-safe GUI update using .after()
        if hasattr(self.text_widget, 'after'):
            self.text_widget.after(0, self.append_log, msg)

    def append_log(self, msg):
        self.text_widget.configure(state="normal")
        self.text_widget.insert("end", msg + "\n")
        self.text_widget.see("end")  # Auto-scroll to bottom
        
        # Optional: Prevent infinite memory growth by keeping only last ~1000 lines
        lines = int(self.text_widget.index('end-1c').split('.')[0])
        if lines > 1000:
            self.text_widget.delete("1.0", "2.0")
            
        self.text_widget.configure(state="disabled")

# Basic console logging config
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')
logger = logging.getLogger("ZahiHost")

APP_NAME = "StayyInn"
APP_DISPLAY_NAME = "ZahiHost"
APP_SLOGAN = "WirelessDB"
APP_ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_ICON_PNG = os.path.join(APP_ROOT_DIR, "etc", "ZahiHost.png")
APP_ICON_ICO = os.path.join(APP_ROOT_DIR, "ZahiHost.ico")

# ==========================================
# 2. CONFIGURATION & OS PATH MANAGER
# ==========================================
def get_base_app_dir():
    if sys.platform == "win32":
        base_dir = os.getenv("LOCALAPPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base_dir = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base_dir = os.path.join(os.path.expanduser("~"), ".config")
    
    app_dir = os.path.join(base_dir, APP_NAME)
    os.makedirs(app_dir, exist_ok=True)
    return app_dir

BASE_APP_DIR = get_base_app_dir()
CONFIG_FILE = os.path.join(BASE_APP_DIR, "config.json")

DEFAULT_COLLECTION_POLICY = {
    "read_collection": True,
    "read_document": True,
    "query_collection": True,
    "create_document": True,
    "update_document": True,
    "delete_document": True,
    "delete_collection": False,
}

COLLECTION_POLICY_LABELS = {
    "read_collection": "Browse collection documents",
    "read_document": "Read single documents",
    "query_collection": "Run filtered queries",
    "create_document": "Create documents",
    "update_document": "Update documents",
    "delete_document": "Delete documents",
    "delete_collection": "Delete collection tables",
}

PUBLIC_ENDPOINT_LABELS = {
    "public_list_collections": "GET /collections",
    "public_create_collections": "POST /collections/{name}",
    "public_images_read": "GET /images/{id}",
    "public_images_upload": "POST /images/upload",
}

DEFAULT_CONFIG = {
    "ngrok_token": "",
    "property_id": "hotel_001",
    "admin_password": "admin",
    "auto_start_server": False,
    "run_on_boot": False,
    "launch_to_tray": False,
    "jwt_enabled": False,
    "jwt_protect_reads": False,
    "jwt_protect_writes": True,
    "jwt_secret": secrets.token_hex(32),
    "jwt_exp_minutes": 1440,
    "public_list_collections": True,
    "public_create_collections": True,
    "public_images_read": True,
    "public_images_upload": False,
    "collection_policies": {},
    "custom_data_dir": "",
}
config_data = json.loads(json.dumps(DEFAULT_CONFIG))

if os.path.exists(CONFIG_FILE):
    try:
        with open(CONFIG_FILE, "r") as f:
            config_data.update(json.load(f))
    except Exception as e:
        logger.error(f"Failed to load config: {e}")

if not isinstance(config_data.get("collection_policies"), dict):
    config_data["collection_policies"] = {}
if not config_data.get("jwt_secret"):
    config_data["jwt_secret"] = secrets.token_hex(32)
for key, value in DEFAULT_CONFIG.items():
    config_data.setdefault(key, value)

DATA_DIR = config_data.get("custom_data_dir", "").strip()
if not DATA_DIR or not os.path.exists(DATA_DIR):
    DATA_DIR = BASE_APP_DIR  

UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
DB_FILE = os.path.join(DATA_DIR, "ZahiHost.db")

try:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
except Exception as e:
    logger.error(f"Failed to create data directories: {e}")

def save_config(
    token=None,
    prop_id=None,
    password=None,
    auto_server=None,
    run_boot=None,
    custom_dir=None,
    updated_config: Optional[dict] = None,
):
    if updated_config is not None:
        config_data.clear()
        config_data.update(updated_config)
    else:
        config_data["ngrok_token"] = token
        config_data["property_id"] = prop_id
        config_data["admin_password"] = password
        config_data["auto_start_server"] = auto_server
        config_data["run_on_boot"] = run_boot
        config_data["custom_data_dir"] = custom_dir

    for key, value in DEFAULT_CONFIG.items():
        config_data.setdefault(key, value)
    if not isinstance(config_data.get("collection_policies"), dict):
        config_data["collection_policies"] = {}
    if not config_data.get("jwt_secret"):
        config_data["jwt_secret"] = secrets.token_hex(32)

    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(config_data, f, indent=4)
        set_run_on_boot(bool(config_data.get("run_on_boot")))
        return True
    except Exception as e:
        logger.error(f"Failed to save config: {e}")
        return False


def get_collection_policy(collection_name: str) -> dict:
    table = validate_name(collection_name)
    resolved = dict(DEFAULT_COLLECTION_POLICY)
    stored = config_data.get("collection_policies", {}).get(table, {})
    if isinstance(stored, dict):
        for key in DEFAULT_COLLECTION_POLICY:
            if key in stored:
                resolved[key] = bool(stored[key])
    return resolved


def set_collection_policy(collection_name: str, policy_data: dict) -> dict:
    table = validate_name(collection_name)
    sanitized = {
        key: bool(policy_data.get(key, DEFAULT_COLLECTION_POLICY[key]))
        for key in DEFAULT_COLLECTION_POLICY
    }
    config_data.setdefault("collection_policies", {})[table] = sanitized
    return sanitized


def clear_collection_policy(collection_name: str):
    table = validate_name(collection_name)
    config_data.setdefault("collection_policies", {}).pop(table, None)


def jwt_protection_enabled(write: bool = False) -> bool:
    if not config_data.get("jwt_enabled"):
        return False
    key = "jwt_protect_writes" if write else "jwt_protect_reads"
    return bool(config_data.get(key))


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def issue_jwt(subject: str) -> str:
    now = int(time.time())
    try:
        exp_minutes = max(int(config_data.get("jwt_exp_minutes", 1440)), 1)
    except (TypeError, ValueError):
        exp_minutes = 1440

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": subject or config_data.get("property_id") or APP_DISPLAY_NAME,
        "iat": now,
        "exp": now + (exp_minutes * 60),
        "iss": APP_DISPLAY_NAME,
        "pid": config_data.get("property_id"),
    }
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = hmac.new(
        str(config_data.get("jwt_secret", "")).encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(signature)}"


def verify_jwt_token(token: str) -> dict:
    try:
        header_b64, payload_b64, signature_b64 = token.split(".", 2)
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_signature = hmac.new(
            str(config_data.get("jwt_secret", "")).encode("utf-8"),
            signing_input,
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(signature_b64, _b64url_encode(expected_signature)):
            raise HTTPException(status_code=401, detail="Invalid JWT signature.")

        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if header.get("alg") != "HS256":
            raise HTTPException(status_code=401, detail="Unsupported JWT algorithm.")

        exp = payload.get("exp")
        if not isinstance(exp, (int, float)) or exp < time.time():
            raise HTTPException(status_code=401, detail="JWT token has expired.")
        return payload
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid JWT token: {exc}") from exc


def get_bearer_token(request: Request) -> Optional[str]:
    authorization = request.headers.get("Authorization", "").strip()
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token.strip()


def authorize_request(
    request: Request,
    *,
    collection: Optional[str] = None,
    action: Optional[str] = None,
    public_toggle: Optional[str] = None,
    write: bool = False,
):
    if public_toggle and not bool(config_data.get(public_toggle)):
        raise HTTPException(status_code=403, detail="This endpoint is disabled in ZahiHost settings.")

    if collection and action and not get_collection_policy(collection).get(action, False):
        raise HTTPException(
            status_code=403,
            detail=f"The '{action}' action is disabled for collection '{collection}'.",
        )

    if jwt_protection_enabled(write=write):
        token = get_bearer_token(request)
        if not token:
            raise HTTPException(status_code=401, detail="Bearer JWT token required.")
        return verify_jwt_token(token)
    return None


def build_security_status() -> dict:
    try:
        expiry_minutes = max(int(config_data.get("jwt_exp_minutes") or 1440), 1)
    except (TypeError, ValueError):
        expiry_minutes = 1440

    enabled_features = []
    if config_data.get("jwt_enabled"):
        enabled_features.append("JWT HS256")
    if config_data.get("jwt_enabled") and config_data.get("jwt_protect_reads"):
        enabled_features.append("JWT-protected reads")
    if config_data.get("jwt_enabled") and config_data.get("jwt_protect_writes"):
        enabled_features.append("JWT-protected writes")
    if config_data.get("launch_to_tray"):
        enabled_features.append("Launch hidden to tray")
    if config_data.get("run_on_boot"):
        enabled_features.append("Windows startup")

    return {
        "application": APP_DISPLAY_NAME,
        "slogan": APP_SLOGAN,
        "property_id": config_data.get("property_id"),
        "enabled_features": enabled_features,
        "data_modes": ["nosql", "sql"],
        "jwt": {
            "enabled": bool(config_data.get("jwt_enabled")),
            "protect_reads": bool(config_data.get("jwt_protect_reads")),
            "protect_writes": bool(config_data.get("jwt_protect_writes")),
            "expiry_minutes": expiry_minutes,
            "token_endpoint": "/auth/token",
        },
        "hybrid_endpoints": {
            "collection_meta": "/collections-meta",
            "collection_schema": "/schema/{name}",
            "sql_tables": "/sql/tables",
            "sql_rows": "/sql/row/{collection}",
        },
        "public_api": {
            key: bool(config_data.get(key))
            for key in PUBLIC_ENDPOINT_LABELS
        },
        "public_api_labels": dict(PUBLIC_ENDPOINT_LABELS),
        "default_collection_policy": dict(DEFAULT_COLLECTION_POLICY),
        "collection_policy_labels": dict(COLLECTION_POLICY_LABELS),
        "custom_collection_policies": sorted(
            name
            for name, policy in config_data.get("collection_policies", {}).items()
            if isinstance(policy, dict)
        ),
    }

# ==========================================
# 3. WINDOWS REGISTRY LOGIC (SYSTEM BOOT)
# ==========================================
def set_run_on_boot(enable: bool):
    if sys.platform != "win32":
        return 

    import winreg
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    app_registry_name = "ZahiConnectHost"
    
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
        if enable:
            if getattr(sys, 'frozen', False):
                exec_path = f'"{sys.executable}"' 
            else:
                exec_path = f'"{sys.executable}" "{os.path.abspath(__file__)}"'
            winreg.SetValueEx(key, app_registry_name, 0, winreg.REG_SZ, exec_path)
            logger.info("Added to Windows Startup.")
        else:
            try:
                winreg.DeleteValue(key, app_registry_name)
                logger.info("Removed from Windows Startup.")
            except FileNotFoundError:
                pass 
        winreg.CloseKey(key)
    except Exception as e:
        logger.error(f"Failed to modify Windows Registry: {e}")

# ==========================================
# 4. NETWORK HELPERS
# ==========================================
def get_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

LAN_IP = get_lan_ip()
LAN_URL = f"http://{LAN_IP}:8000"
PUBLIC_URL = "Waiting for server..."
SERVER_INSTANCE = None

# ==========================================
# 5. FASTAPI & NGROK LIFESPAN
# ==========================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    global PUBLIC_URL
    token = config_data.get("ngrok_token")
    try:
        initialize_existing_tables()
    except Exception as e:
        logger.warning(f"Schema initialization skipped during startup: {e}")
    
    if token:
        ngrok.set_auth_token(token)
        try:
            http_tunnel = ngrok.connect(8000)
            PUBLIC_URL = http_tunnel.public_url
            logger.info(f"✅ TUNNEL LIVE AT: {PUBLIC_URL}")
            if 'app_gui' in globals():
                app_gui.after(0, app_gui.update_status, PUBLIC_URL, "Online")
        except Exception as e:
            logger.error(f"❌ NGROK FAILED: {e}")
            if 'app_gui' in globals():
                app_gui.after(0, app_gui.update_status, "Ngrok Error: Check Token", "Error")
    else:
        if 'app_gui' in globals():
            app_gui.after(0, app_gui.update_status, "No Ngrok Token Found in Settings", "Warning")
        
    yield 
    ngrok.kill() 

app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

# ==========================================
# 6. DATABASE HELPERS & VALIDATION
# ==========================================
class Filter(BaseModel):
    field: str
    operator: str
    value: str | int | float | bool

class QueryRequest(BaseModel):
    filters: List[Filter] = []
    sort_field: Optional[str] = None
    sort_direction: str = "ASC" 
    limit: int = 100
    offset: int = 0


class AuthRequest(BaseModel):
    password: str
    subject: Optional[str] = None


class ColumnDefinition(BaseModel):
    name: str
    type: str = "TEXT"
    nullable: bool = True


class CollectionCreateRequest(BaseModel):
    mode: str = "nosql"
    columns: List[ColumnDefinition] = []

ALLOWED_QUERY_OPERATORS = {
    "==": "=",
    "=": "=",
    "!=": "!=",
    ">": ">",
    ">=": ">=",
    "<": "<",
    "<=": "<=",
    "LIKE": "LIKE",
}

def get_db():
    try:
        conn = sqlite3.connect(DB_FILE, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn
    except Exception as e:
        logger.error(f"Database Connection Error: {e}")
        raise HTTPException(500, f"Database access failed: {e}")

def validate_name(name: str):
    if not re.match(r"^[a-zA-Z0-9_]+$", name):
        raise HTTPException(400, "Invalid characters in collection name.")
    if name.lower() == "images":
        raise HTTPException(400, "The collection name 'images' is reserved.")
    return name

def validate_field(name: str):
    if not re.match(r"^[a-zA-Z0-9_.]+$", name):
        raise HTTPException(400, "Invalid characters in field name.")
    return name

def table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None

def ensure_images_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS images (
            id TEXT PRIMARY KEY,
            filename TEXT,
            path TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(images)").fetchall()}
    if "created_at" not in columns:
        conn.execute("ALTER TABLE images ADD COLUMN created_at DATETIME")
    conn.execute("UPDATE images SET created_at=COALESCE(created_at, CURRENT_TIMESTAMP)")

def ensure_table_schema(conn, table_name: str):
    validate_name(table_name)
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            id TEXT PRIMARY KEY,
            doc TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
    if "created_at" not in columns:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN created_at DATETIME")
    if "updated_at" not in columns:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN updated_at DATETIME")
    conn.execute(
        f"UPDATE {table_name} "
        f"SET created_at=COALESCE(created_at, CURRENT_TIMESTAMP), "
        f"updated_at=COALESCE(updated_at, created_at, CURRENT_TIMESTAMP)"
    )

def create_table_if_missing(conn, table_name: str):
    ensure_table_schema(conn, table_name)

def initialize_existing_tables():
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for row in rows:
            name = row["name"]
            if name == "images":
                ensure_images_table(conn)
            elif re.match(r"^[a-zA-Z0-9_]+$", name):
                ensure_table_schema(conn, name)
        conn.commit()
    finally:
        conn.close()

def list_collections_local() -> List[str]:
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='images' "
            "ORDER BY name"
        ).fetchall()
        collections = []
        for row in rows:
            name = row["name"]
            if re.match(r"^[a-zA-Z0-9_]+$", name):
                collections.append(name)
        return collections
    finally:
        conn.close()

def parse_document_row(row: sqlite3.Row) -> dict:
    try:
        parsed = json.loads(row["doc"]) if row["doc"] else {}
    except json.JSONDecodeError:
        parsed = {"_raw_doc": row["doc"]}
    if not isinstance(parsed, dict):
        parsed = {"value": parsed}
    parsed["id"] = row["id"]
    parsed["_created_at"] = row["created_at"]
    parsed["_updated_at"] = row["updated_at"]
    return parsed

def build_collection_query(filters: List[Any], sort_field: Optional[str], sort_direction: str):
    where_clauses = []
    params: List[Any] = []
    for item in filters or []:
        field = validate_field(item.field if hasattr(item, "field") else item.get("field", ""))
        operator = item.operator if hasattr(item, "operator") else item.get("operator", "=")
        value = item.value if hasattr(item, "value") else item.get("value")
        safe_operator = ALLOWED_QUERY_OPERATORS.get(operator)
        if not safe_operator:
            continue
        if field in {"id", "_created_at", "_updated_at"}:
            column = {"id": "id", "_created_at": "created_at", "_updated_at": "updated_at"}[field]
            where_clauses.append(f"{column} {safe_operator} ?")
        else:
            where_clauses.append(f"json_extract(doc, '$.{field}') {safe_operator} ?")
        params.append(value)

    order_clause = ""
    if sort_field:
        direction = "DESC" if sort_direction.upper() == "DESC" else "ASC"
        if sort_field in {"id", "_created_at", "_updated_at"}:
            sort_column = {"id": "id", "_created_at": "created_at", "_updated_at": "updated_at"}[sort_field]
            order_clause = f" ORDER BY {sort_column} {direction}"
        else:
            safe_sort = validate_field(sort_field)
            order_clause = f" ORDER BY json_extract(doc, '$.{safe_sort}') {direction}"

    return where_clauses, order_clause, params

def get_documents_for_collection(
    collection: str,
    filters: Optional[List[Any]] = None,
    sort_field: Optional[str] = None,
    sort_direction: str = "ASC",
    limit: int = 100,
    offset: int = 0,
) -> List[dict]:
    table = validate_name(collection)
    conn = get_db()
    try:
        if not table_exists(conn, table):
            return []
        ensure_table_schema(conn, table)
        where_clauses, order_clause, params = build_collection_query(filters or [], sort_field, sort_direction)
        sql = f"SELECT id, doc, created_at, updated_at FROM {table}"
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        sql += order_clause
        sql += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        rows = conn.execute(sql, params).fetchall()
        return [parse_document_row(row) for row in rows]
    finally:
        conn.close()

def count_documents_for_collection(collection: str, filters: Optional[List[Any]] = None) -> int:
    table = validate_name(collection)
    conn = get_db()
    try:
        if not table_exists(conn, table):
            return 0
        ensure_table_schema(conn, table)
        where_clauses, _, params = build_collection_query(filters or [], None, "ASC")
        sql = f"SELECT COUNT(*) AS total FROM {table}"
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        row = conn.execute(sql, params).fetchone()
        return row["total"] if row else 0
    finally:
        conn.close()

def get_document_record(collection: str, doc_id: str) -> Optional[dict]:
    table = validate_name(collection)
    conn = get_db()
    try:
        if not table_exists(conn, table):
            return None
        ensure_table_schema(conn, table)
        row = conn.execute(
            f"SELECT id, doc, created_at, updated_at FROM {table} WHERE id=?",
            (doc_id,),
        ).fetchone()
        return parse_document_row(row) if row else None
    finally:
        conn.close()

def save_document_record(collection: str, doc_id: Optional[str], data: dict) -> str:
    table = validate_name(collection)
    payload = json.dumps(data)
    record_id = doc_id or str(uuid.uuid4())
    conn = get_db()
    try:
        ensure_table_schema(conn, table)
        conn.execute(
            f"INSERT INTO {table} (id, doc, created_at, updated_at) "
            f"VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) "
            f"ON CONFLICT(id) DO UPDATE SET doc=excluded.doc, updated_at=CURRENT_TIMESTAMP",
            (record_id, payload),
        )
        conn.commit()
        return record_id
    finally:
        conn.close()

def patch_document_record(collection: str, doc_id: str, data: dict) -> Optional[dict]:
    current = get_document_record(collection, doc_id)
    if not current:
        return None
    merged = {k: v for k, v in current.items() if not k.startswith("_") and k != "id"}
    merged.update(data)
    save_document_record(collection, doc_id, merged)
    return get_document_record(collection, doc_id)

def delete_document_record(collection: str, doc_id: str) -> bool:
    table = validate_name(collection)
    conn = get_db()
    try:
        if not table_exists(conn, table):
            return False
        ensure_table_schema(conn, table)
        cur = conn.execute(f"DELETE FROM {table} WHERE id=?", (doc_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()

def collection_totals() -> tuple[int, int]:
    collections = list_collections_local()
    return len(collections), sum(count_documents_for_collection(name) for name in collections)

def create_collection_local(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        create_table_if_missing(conn, table)
        conn.commit()
    finally:
        conn.close()

def drop_collection_local(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.commit()
    finally:
        conn.close()


COLLECTION_META_TABLE = "_collection_meta"
SYSTEM_TABLES = {COLLECTION_META_TABLE, "images"}
SQL_RESERVED_COLUMNS = {"id", "created_at", "updated_at", "doc"}
ALLOWED_SQL_COLUMN_TYPES = {"TEXT", "INTEGER", "REAL", "NUMERIC", "BLOB", "BOOLEAN", "DATETIME"}


def ensure_collection_meta_table(conn):
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {COLLECTION_META_TABLE} (
            name TEXT PRIMARY KEY,
            mode TEXT NOT NULL,
            schema_json TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)


def validate_sql_column_name(name: str):
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", name):
        raise HTTPException(400, f"Invalid SQL column name: {name}")
    if name.lower() in SQL_RESERVED_COLUMNS:
        raise HTTPException(400, f"SQL column name '{name}' is reserved.")
    return name


def normalize_sql_columns(columns: Optional[List[Any]]) -> List[dict]:
    if not columns:
        raise HTTPException(400, "SQL tables require at least one column definition.")

    normalized = []
    seen = set()
    for item in columns:
        raw_name = item.name if hasattr(item, "name") else item.get("name", "")
        raw_type = item.type if hasattr(item, "type") else item.get("type", "TEXT")
        raw_nullable = item.nullable if hasattr(item, "nullable") else item.get("nullable", True)

        name = validate_sql_column_name(str(raw_name).strip())
        if name in seen:
            raise HTTPException(400, f"Duplicate SQL column '{name}'.")
        seen.add(name)

        column_type = str(raw_type or "TEXT").upper().strip()
        if column_type not in ALLOWED_SQL_COLUMN_TYPES:
            raise HTTPException(400, f"Unsupported SQL column type '{column_type}'.")

        normalized.append({
            "name": name,
            "type": column_type,
            "nullable": bool(raw_nullable),
        })
    return normalized


def ensure_sql_table_support(conn, table_name: str):
    validate_name(table_name)
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
    if "id" not in columns:
        raise HTTPException(400, f"SQL table '{table_name}' must contain an 'id' column.")
    if "created_at" not in columns:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN created_at DATETIME")
    if "updated_at" not in columns:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN updated_at DATETIME")
    conn.execute(
        f"UPDATE {table_name} "
        f"SET created_at=COALESCE(created_at, CURRENT_TIMESTAMP), "
        f"updated_at=COALESCE(updated_at, created_at, CURRENT_TIMESTAMP)"
    )


def create_sql_table(conn, table_name: str, columns: List[Any]):
    table = validate_name(table_name)
    normalized_columns = normalize_sql_columns(columns)
    column_sql = []
    for column in normalized_columns:
        constraint = "" if column["nullable"] else " NOT NULL"
        column_sql.append(f'{column["name"]} {column["type"]}{constraint}')
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {table} (
            id TEXT PRIMARY KEY,
            {", ".join(column_sql)},
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    ensure_sql_table_support(conn, table)
    return normalized_columns


def infer_collection_mode(conn, table_name: str) -> str:
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
    return "nosql" if "doc" in columns else "sql"


def derive_sql_schema(conn, table_name: str) -> List[dict]:
    schema = []
    for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall():
        name = row["name"]
        if name in {"id", "created_at", "updated_at"}:
            continue
        schema.append({
            "name": name,
            "type": (row["type"] or "TEXT").upper(),
            "nullable": not bool(row["notnull"]),
        })
    return schema


def upsert_collection_meta(conn, table_name: str, mode: str, schema: Optional[List[dict]] = None):
    ensure_collection_meta_table(conn)
    conn.execute(
        f"""
        INSERT INTO {COLLECTION_META_TABLE} (name, mode, schema_json, created_at, updated_at)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        ON CONFLICT(name) DO UPDATE SET
            mode=excluded.mode,
            schema_json=excluded.schema_json,
            updated_at=CURRENT_TIMESTAMP
        """,
        (table_name, mode, json.dumps(schema or [])),
    )


def remove_collection_meta(conn, table_name: str):
    ensure_collection_meta_table(conn)
    conn.execute(f"DELETE FROM {COLLECTION_META_TABLE} WHERE name=?", (table_name,))


def get_collection_descriptor_conn(conn, table_name: str) -> Optional[dict]:
    table = validate_name(table_name)
    if not table_exists(conn, table):
        return None

    ensure_collection_meta_table(conn)
    row = conn.execute(
        f"SELECT name, mode, schema_json FROM {COLLECTION_META_TABLE} WHERE name=?",
        (table,),
    ).fetchone()

    mode = row["mode"] if row else infer_collection_mode(conn, table)
    if mode not in {"nosql", "sql"}:
        mode = "nosql"

    if mode == "nosql":
        schema = []
    else:
        try:
            schema = json.loads(row["schema_json"]) if row and row["schema_json"] else derive_sql_schema(conn, table)
        except Exception:
            schema = derive_sql_schema(conn, table)

    upsert_collection_meta(conn, table, mode, schema)
    return {"name": table, "mode": mode, "schema": schema}


def get_collection_descriptor_local(table_name: str) -> Optional[dict]:
    conn = get_db()
    try:
        return get_collection_descriptor_conn(conn, table_name)
    finally:
        conn.close()


def initialize_existing_tables():
    conn = get_db()
    try:
        ensure_collection_meta_table(conn)
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for row in rows:
            name = row["name"]
            if name == "images":
                ensure_images_table(conn)
                continue
            if name == COLLECTION_META_TABLE:
                continue
            if not re.match(r"^[a-zA-Z0-9_]+$", name):
                continue

            mode = infer_collection_mode(conn, name)
            if mode == "nosql":
                ensure_table_schema(conn, name)
                upsert_collection_meta(conn, name, "nosql", [])
            else:
                ensure_sql_table_support(conn, name)
                upsert_collection_meta(conn, name, "sql", derive_sql_schema(conn, name))

        stale = conn.execute(
            f"SELECT name FROM {COLLECTION_META_TABLE} "
            "WHERE name NOT IN (SELECT name FROM sqlite_master WHERE type='table')"
        ).fetchall()
        for row in stale:
            remove_collection_meta(conn, row["name"])
        conn.commit()
    finally:
        conn.close()


def list_collection_descriptors_local() -> List[dict]:
    conn = get_db()
    try:
        ensure_collection_meta_table(conn)
        rows = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        ).fetchall()
        descriptors = []
        for row in rows:
            name = row["name"]
            if name in SYSTEM_TABLES:
                continue
            if re.match(r"^[a-zA-Z0-9_]+$", name):
                descriptor = get_collection_descriptor_conn(conn, name)
                if descriptor:
                    descriptors.append(descriptor)
        return descriptors
    finally:
        conn.close()


def list_collections_local() -> List[str]:
    return [item["name"] for item in list_collection_descriptors_local()]


def parse_document_row(row: sqlite3.Row) -> dict:
    try:
        parsed = json.loads(row["doc"]) if row["doc"] else {}
    except json.JSONDecodeError:
        parsed = {"_raw_doc": row["doc"]}
    if not isinstance(parsed, dict):
        parsed = {"value": parsed}
    parsed["id"] = row["id"]
    parsed["_created_at"] = row["created_at"]
    parsed["_updated_at"] = row["updated_at"]
    parsed["_table_mode"] = "nosql"
    return parsed


def parse_sql_row(row: sqlite3.Row) -> dict:
    parsed = {}
    for key in row.keys():
        if key == "created_at":
            parsed["_created_at"] = row[key]
        elif key == "updated_at":
            parsed["_updated_at"] = row[key]
        else:
            parsed[key] = row[key]
    parsed["_table_mode"] = "sql"
    return parsed


def build_nosql_collection_query(filters: List[Any], sort_field: Optional[str], sort_direction: str):
    where_clauses = []
    params: List[Any] = []
    for item in filters or []:
        field = validate_field(item.field if hasattr(item, "field") else item.get("field", ""))
        operator = item.operator if hasattr(item, "operator") else item.get("operator", "=")
        value = item.value if hasattr(item, "value") else item.get("value")
        safe_operator = ALLOWED_QUERY_OPERATORS.get(operator)
        if not safe_operator:
            continue
        if field in {"id", "_created_at", "_updated_at"}:
            column = {"id": "id", "_created_at": "created_at", "_updated_at": "updated_at"}[field]
            where_clauses.append(f"{column} {safe_operator} ?")
        else:
            where_clauses.append(f"json_extract(doc, '$.{field}') {safe_operator} ?")
        params.append(value)

    order_clause = ""
    if sort_field:
        direction = "DESC" if sort_direction.upper() == "DESC" else "ASC"
        if sort_field in {"id", "_created_at", "_updated_at"}:
            sort_column = {"id": "id", "_created_at": "created_at", "_updated_at": "updated_at"}[sort_field]
            order_clause = f" ORDER BY {sort_column} {direction}"
        else:
            safe_sort = validate_field(sort_field)
            order_clause = f" ORDER BY json_extract(doc, '$.{safe_sort}') {direction}"
    return where_clauses, order_clause, params


def build_sql_collection_query(filters: List[Any], sort_field: Optional[str], sort_direction: str, allowed_fields: set):
    where_clauses = []
    params: List[Any] = []
    for item in filters or []:
        field = item.field if hasattr(item, "field") else item.get("field", "")
        operator = item.operator if hasattr(item, "operator") else item.get("operator", "=")
        value = item.value if hasattr(item, "value") else item.get("value")
        safe_operator = ALLOWED_QUERY_OPERATORS.get(operator)
        if not safe_operator:
            continue
        if field in {"id", "_created_at", "_updated_at"}:
            column = {"id": "id", "_created_at": "created_at", "_updated_at": "updated_at"}[field]
        else:
            column = validate_sql_column_name(str(field))
            if column not in allowed_fields:
                continue
        where_clauses.append(f"{column} {safe_operator} ?")
        params.append(value)

    order_clause = ""
    if sort_field:
        direction = "DESC" if sort_direction.upper() == "DESC" else "ASC"
        if sort_field in {"id", "_created_at", "_updated_at"}:
            sort_column = {"id": "id", "_created_at": "created_at", "_updated_at": "updated_at"}[sort_field]
        else:
            sort_column = validate_sql_column_name(str(sort_field))
            if sort_column not in allowed_fields:
                sort_column = "updated_at"
        order_clause = f" ORDER BY {sort_column} {direction}"
    return where_clauses, order_clause, params


def get_documents_for_collection(
    collection: str,
    filters: Optional[List[Any]] = None,
    sort_field: Optional[str] = None,
    sort_direction: str = "ASC",
    limit: int = 100,
    offset: int = 0,
) -> List[dict]:
    table = validate_name(collection)
    conn = get_db()
    try:
        descriptor = get_collection_descriptor_conn(conn, table)
        if not descriptor:
            return []

        if descriptor["mode"] == "sql":
            ensure_sql_table_support(conn, table)
            column_names = [column["name"] for column in descriptor["schema"]]
            select_columns = ", ".join(["id"] + column_names + ["created_at", "updated_at"])
            where_clauses, order_clause, params = build_sql_collection_query(
                filters or [],
                sort_field,
                sort_direction,
                set(column_names),
            )
            sql = f"SELECT {select_columns} FROM {table}"
            if where_clauses:
                sql += " WHERE " + " AND ".join(where_clauses)
            sql += order_clause or " ORDER BY updated_at DESC"
            sql += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
            rows = conn.execute(sql, params).fetchall()
            return [parse_sql_row(row) for row in rows]

        ensure_table_schema(conn, table)
        where_clauses, order_clause, params = build_nosql_collection_query(filters or [], sort_field, sort_direction)
        sql = f"SELECT id, doc, created_at, updated_at FROM {table}"
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        sql += order_clause or " ORDER BY updated_at DESC"
        sql += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        rows = conn.execute(sql, params).fetchall()
        return [parse_document_row(row) for row in rows]
    finally:
        conn.close()


def count_documents_for_collection(collection: str, filters: Optional[List[Any]] = None) -> int:
    table = validate_name(collection)
    conn = get_db()
    try:
        descriptor = get_collection_descriptor_conn(conn, table)
        if not descriptor:
            return 0

        if descriptor["mode"] == "sql":
            ensure_sql_table_support(conn, table)
            where_clauses, _, params = build_sql_collection_query(
                filters or [],
                None,
                "ASC",
                {column["name"] for column in descriptor["schema"]},
            )
        else:
            ensure_table_schema(conn, table)
            where_clauses, _, params = build_nosql_collection_query(filters or [], None, "ASC")

        sql = f"SELECT COUNT(*) AS total FROM {table}"
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        row = conn.execute(sql, params).fetchone()
        return row["total"] if row else 0
    finally:
        conn.close()


def get_document_record(collection: str, doc_id: str) -> Optional[dict]:
    table = validate_name(collection)
    conn = get_db()
    try:
        descriptor = get_collection_descriptor_conn(conn, table)
        if not descriptor:
            return None

        if descriptor["mode"] == "sql":
            ensure_sql_table_support(conn, table)
            column_names = [column["name"] for column in descriptor["schema"]]
            select_columns = ", ".join(["id"] + column_names + ["created_at", "updated_at"])
            row = conn.execute(f"SELECT {select_columns} FROM {table} WHERE id=?", (doc_id,)).fetchone()
            return parse_sql_row(row) if row else None

        ensure_table_schema(conn, table)
        row = conn.execute(
            f"SELECT id, doc, created_at, updated_at FROM {table} WHERE id=?",
            (doc_id,),
        ).fetchone()
        return parse_document_row(row) if row else None
    finally:
        conn.close()


def save_document_record(collection: str, doc_id: Optional[str], data: dict) -> str:
    table = validate_name(collection)
    record_id = doc_id or str(uuid.uuid4())
    conn = get_db()
    try:
        descriptor = get_collection_descriptor_conn(conn, table)
        if not descriptor:
            raise HTTPException(404, f"Collection '{table}' not found.")

        if descriptor["mode"] == "sql":
            if not isinstance(data, dict):
                raise HTTPException(400, "SQL records must be JSON objects.")
            ensure_sql_table_support(conn, table)
            allowed_columns = [column["name"] for column in descriptor["schema"]]
            unknown_columns = [key for key in data.keys() if key not in allowed_columns]
            if unknown_columns:
                raise HTTPException(400, f"Unknown SQL columns: {', '.join(sorted(unknown_columns))}")

            base_columns = ["id"] + allowed_columns
            values = [record_id] + [data.get(column) for column in allowed_columns]
            update_parts = [f"{column}=excluded.{column}" for column in allowed_columns]
            update_parts.append("updated_at=CURRENT_TIMESTAMP")
            conn.execute(
                f"""
                INSERT INTO {table} ({", ".join(base_columns)}, created_at, updated_at)
                VALUES ({", ".join(["?"] * len(base_columns))}, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET {", ".join(update_parts)}
                """,
                values,
            )
            conn.commit()
            return record_id

        payload = json.dumps(data)
        ensure_table_schema(conn, table)
        conn.execute(
            f"INSERT INTO {table} (id, doc, created_at, updated_at) "
            f"VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) "
            f"ON CONFLICT(id) DO UPDATE SET doc=excluded.doc, updated_at=CURRENT_TIMESTAMP",
            (record_id, payload),
        )
        conn.commit()
        return record_id
    finally:
        conn.close()


def patch_document_record(collection: str, doc_id: str, data: dict) -> Optional[dict]:
    current = get_document_record(collection, doc_id)
    if not current:
        return None
    merged = {k: v for k, v in current.items() if not k.startswith("_") and k != "id"}
    merged.update(data)
    save_document_record(collection, doc_id, merged)
    return get_document_record(collection, doc_id)


def delete_document_record(collection: str, doc_id: str) -> bool:
    table = validate_name(collection)
    conn = get_db()
    try:
        descriptor = get_collection_descriptor_conn(conn, table)
        if not descriptor:
            return False
        if descriptor["mode"] == "sql":
            ensure_sql_table_support(conn, table)
        else:
            ensure_table_schema(conn, table)
        cur = conn.execute(f"DELETE FROM {table} WHERE id=?", (doc_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def collection_totals() -> tuple[int, int]:
    collections = list_collections_local()
    return len(collections), sum(count_documents_for_collection(name) for name in collections)


def create_collection_local(name: str, mode: str = "nosql", columns: Optional[List[Any]] = None):
    table = validate_name(name)
    normalized_mode = (mode or "nosql").strip().lower()
    if normalized_mode not in {"nosql", "sql"}:
        raise HTTPException(400, "Collection mode must be 'nosql' or 'sql'.")

    conn = get_db()
    try:
        ensure_collection_meta_table(conn)
        if normalized_mode == "sql":
            schema = create_sql_table(conn, table, columns or [])
            upsert_collection_meta(conn, table, "sql", schema)
        else:
            create_table_if_missing(conn, table)
            upsert_collection_meta(conn, table, "nosql", [])
        conn.commit()
    finally:
        conn.close()


def drop_collection_local(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
        remove_collection_meta(conn, table)
        conn.commit()
    finally:
        conn.close()

# ==========================================
# 7. API ENDPOINTS 
# ==========================================
@app.post("/auth/token")
async def create_auth_token(payload: AuthRequest):
    if not config_data.get("jwt_enabled"):
        raise HTTPException(status_code=400, detail="JWT is disabled in ZahiHost settings.")
    admin_password = str(config_data.get("admin_password", ""))
    if not hmac.compare_digest(payload.password, admin_password):
        raise HTTPException(status_code=401, detail="Invalid admin password.")

    subject = (payload.subject or config_data.get("property_id") or APP_DISPLAY_NAME).strip()
    token = issue_jwt(subject)
    return {
        "status": "issued",
        "token": token,
        "token_type": "bearer",
        "subject": subject,
        "expires_in_minutes": int(config_data.get("jwt_exp_minutes") or 1440),
    }


@app.get("/auth/status")
async def auth_status():
    return build_security_status()


@app.get("/")
async def root(): 
    return {
        "message": f"Welcome to {APP_DISPLAY_NAME}",
        "application": APP_DISPLAY_NAME,
        "slogan": APP_SLOGAN,
        "property_id": config_data.get("property_id"),
        "security_endpoint": "/auth/status",
        "data_modes": ["nosql", "sql"],
    }

@app.get("/collections")
async def list_collections(request: Request, detailed: bool = False):
    authorize_request(request, public_toggle="public_list_collections", write=False)
    return list_collection_descriptors_local() if detailed else list_collections_local()


@app.get("/collections-meta")
async def list_collection_meta(request: Request):
    authorize_request(request, public_toggle="public_list_collections", write=False)
    return list_collection_descriptors_local()

@app.post("/collections/{name}")
async def add_collection(name: str, request: Request, payload: Optional[CollectionCreateRequest] = Body(None)):
    authorize_request(request, public_toggle="public_create_collections", write=True)
    table = validate_name(name)
    try:
        mode = (payload.mode if payload else "nosql").lower()
        columns = payload.columns if payload else []
        create_collection_local(table, mode=mode, columns=columns)
        return {"status": "success", "name": table, "mode": mode}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (add_collection): {e}")
        raise HTTPException(500, f"Error creating collection: {e}")


@app.get("/schema/{name}")
async def read_collection_schema(name: str, request: Request):
    table = validate_name(name)
    authorize_request(request, collection=table, action="read_collection", write=False)
    descriptor = get_collection_descriptor_local(table)
    if not descriptor:
        raise HTTPException(404, "Collection not found")
    return descriptor

@app.get("/collections/{name}")
async def read_collection(name: str, request: Request, limit: int = 100):
    table = validate_name(name)
    try:
        authorize_request(request, collection=table, action="read_collection", write=False)
        return get_documents_for_collection(table, limit=limit, offset=0)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (read_collection): {e}")
        raise HTTPException(500, f"Error reading collection: {e}")

@app.delete("/collections/{name}")
async def delete_collection(name: str, request: Request):
    table = validate_name(name)
    conn = get_db()
    try:
        authorize_request(request, collection=table, action="delete_collection", write=True)
        conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.commit()
        return {"status": "success"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (delete_collection): {e}")
        raise HTTPException(500, f"Error deleting collection: {e}")
    finally: conn.close()

@app.post("/doc/{collection}")
async def add_document_auto(collection: str, request: Request, data: dict = Body(...)):
    table = validate_name(collection)
    try:
        authorize_request(request, collection=table, action="create_document", write=True)
        doc_id = save_document_record(table, None, data)
        return {"status": "created", "id": doc_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (add_document_auto): {e}")
        raise HTTPException(500, f"Error adding document: {e}")

@app.post("/doc/{collection}/{doc_id}")
async def add_document(collection: str, doc_id: str, request: Request, data: dict = Body(...)):
    table = validate_name(collection)
    try:
        authorize_request(request, collection=table, action="create_document", write=True)
        save_document_record(table, doc_id, data)
        return {"status": "success", "id": doc_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (add_document): {e}")
        raise HTTPException(500, f"Error saving document: {e}")

@app.get("/doc/{collection}/{doc_id}")
async def read_document(collection: str, doc_id: str, request: Request):
    table = validate_name(collection)
    try:
        authorize_request(request, collection=table, action="read_document", write=False)
        doc = get_document_record(table, doc_id)
        if not doc:
            raise HTTPException(404, "Document not found")
        return doc
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (read_document): {e}")
        raise HTTPException(500, f"Error reading document: {e}")

@app.patch("/doc/{collection}/{doc_id}")
async def edit_document(collection: str, doc_id: str, request: Request, data: dict = Body(...)):
    table = validate_name(collection)
    try:
        authorize_request(request, collection=table, action="update_document", write=True)
        updated = patch_document_record(table, doc_id, data)
        if not updated:
            raise HTTPException(404, "Document not found")
        return {"status": "updated", "id": doc_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (edit_document): {e}")
        raise HTTPException(500, f"Error updating document: {e}")

@app.delete("/doc/{collection}/{doc_id}")
async def delete_document(collection: str, doc_id: str, request: Request):
    table = validate_name(collection)
    try:
        authorize_request(request, collection=table, action="delete_document", write=True)
        delete_document_record(table, doc_id)
        return {"status": "deleted"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (delete_document): {e}")
        raise HTTPException(500, f"Error deleting document: {e}")

@app.post("/query/{collection}")
async def query_collection(collection: str, request: Request, query: QueryRequest):
    table = validate_name(collection)
    try:
        authorize_request(request, collection=table, action="query_collection", write=False)
        return get_documents_for_collection(
            table,
            filters=query.filters,
            sort_field=query.sort_field,
            sort_direction=query.sort_direction,
            limit=query.limit,
            offset=query.offset,
        )
    except HTTPException:
        raise
    except Exception as e: 
        logger.error(f"API Error (query_collection): {e}")
        raise HTTPException(500, f"Query execution failed: {e}")


@app.get("/sql/tables")
async def list_sql_tables(request: Request):
    authorize_request(request, public_toggle="public_list_collections", write=False)
    return [item for item in list_collection_descriptors_local() if item.get("mode") == "sql"]


@app.post("/sql/tables/{name}")
async def create_sql_table_endpoint(name: str, request: Request, payload: CollectionCreateRequest):
    authorize_request(request, public_toggle="public_create_collections", write=True)
    mode = (payload.mode or "sql").lower()
    if mode != "sql":
        raise HTTPException(400, "Use mode='sql' for SQL table creation.")
    create_collection_local(name, mode="sql", columns=payload.columns)
    descriptor = get_collection_descriptor_local(name)
    return {"status": "success", "table": descriptor}


@app.get("/sql/tables/{name}")
async def read_sql_table(name: str, request: Request, limit: int = 100):
    table = validate_name(name)
    descriptor = get_collection_descriptor_local(table)
    if not descriptor or descriptor.get("mode") != "sql":
        raise HTTPException(404, "SQL table not found")
    authorize_request(request, collection=table, action="read_collection", write=False)
    return get_documents_for_collection(table, limit=limit, offset=0)


@app.post("/sql/row/{collection}")
async def add_sql_row_auto(collection: str, request: Request, data: dict = Body(...)):
    table = validate_name(collection)
    descriptor = get_collection_descriptor_local(table)
    if not descriptor or descriptor.get("mode") != "sql":
        raise HTTPException(404, "SQL table not found")
    authorize_request(request, collection=table, action="create_document", write=True)
    row_id = save_document_record(table, None, data)
    return {"status": "created", "id": row_id}


@app.post("/sql/row/{collection}/{doc_id}")
async def add_sql_row(collection: str, doc_id: str, request: Request, data: dict = Body(...)):
    table = validate_name(collection)
    descriptor = get_collection_descriptor_local(table)
    if not descriptor or descriptor.get("mode") != "sql":
        raise HTTPException(404, "SQL table not found")
    authorize_request(request, collection=table, action="create_document", write=True)
    save_document_record(table, doc_id, data)
    return {"status": "success", "id": doc_id}


@app.get("/sql/row/{collection}/{doc_id}")
async def read_sql_row(collection: str, doc_id: str, request: Request):
    table = validate_name(collection)
    descriptor = get_collection_descriptor_local(table)
    if not descriptor or descriptor.get("mode") != "sql":
        raise HTTPException(404, "SQL table not found")
    authorize_request(request, collection=table, action="read_document", write=False)
    row = get_document_record(table, doc_id)
    if not row:
        raise HTTPException(404, "Row not found")
    return row


@app.patch("/sql/row/{collection}/{doc_id}")
async def edit_sql_row(collection: str, doc_id: str, request: Request, data: dict = Body(...)):
    table = validate_name(collection)
    descriptor = get_collection_descriptor_local(table)
    if not descriptor or descriptor.get("mode") != "sql":
        raise HTTPException(404, "SQL table not found")
    authorize_request(request, collection=table, action="update_document", write=True)
    updated = patch_document_record(table, doc_id, data)
    if not updated:
        raise HTTPException(404, "Row not found")
    return {"status": "updated", "id": doc_id}


@app.delete("/sql/row/{collection}/{doc_id}")
async def delete_sql_row(collection: str, doc_id: str, request: Request):
    table = validate_name(collection)
    descriptor = get_collection_descriptor_local(table)
    if not descriptor or descriptor.get("mode") != "sql":
        raise HTTPException(404, "SQL table not found")
    authorize_request(request, collection=table, action="delete_document", write=True)
    delete_document_record(table, doc_id)
    return {"status": "deleted"}

@app.post("/images/upload")
async def upload_image(request: Request, file: UploadFile = File(...)):
    try:
        authorize_request(request, public_toggle="public_images_upload", write=True)
        img_id = str(uuid.uuid4())
        ext = os.path.splitext(file.filename)[1] or ".png"
        filename = f"{img_id}{ext}"
        file_path = os.path.join(UPLOAD_DIR, filename)
        
        with open(file_path, "wb") as buffer: 
            buffer.write(await file.read())
            
        conn = get_db()
        try:
            ensure_images_table(conn)
            conn.execute("INSERT INTO images (id, filename, path) VALUES (?, ?, ?)", (img_id, filename, file_path))
            conn.commit()
            return {"status": "success", "id": img_id, "url": f"/images/{img_id}"}
        finally: conn.close()
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (upload_image): {e}")
        raise HTTPException(500, f"Failed to upload image: {e}")

@app.get("/images/{img_id}")
async def get_image(img_id: str, request: Request):
    conn = get_db()
    try:
        authorize_request(request, public_toggle="public_images_read", write=False)
        row = conn.execute("SELECT path FROM images WHERE id = ?", (img_id,)).fetchone()
        if row and os.path.exists(row['path']): 
            return FileResponse(row['path'])
        raise HTTPException(status_code=404, detail="Image not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (get_image): {e}")
        raise HTTPException(500, f"Database error reading image: {e}")
    finally: conn.close()

# ==========================================
# 8. SERVER RUNNER THREAD
# ==========================================
def run_fastapi():
    global SERVER_INSTANCE
    try:
        # log_config=None forces Uvicorn to use our root logger instead of overriding it
        config = uvicorn.Config(app, host="0.0.0.0", port=8000, log_config=None)
        server = uvicorn.Server(config)
        SERVER_INSTANCE = server
        server.install_signal_handlers = lambda: None 
        server.run()
    except Exception as e:
        logger.error(f"Failed to start Uvicorn server: {e}")
        if 'app_gui' in globals():
            app_gui.after(0, app_gui.update_status, "Failed to start local server", "Error")
    finally:
        SERVER_INSTANCE = None
        if 'app_gui' in globals():
            app_gui.after(0, app_gui.on_server_stopped)

# ==========================================
# 9. DATA EXPLORER GUI
# ==========================================
EXPLORER_BG = "#f5f8ff"
EXPLORER_PANEL = "#ffffff"
EXPLORER_PANEL_ALT = "#eef4ff"
EXPLORER_PANEL_SOFT = "#f9fbff"
EXPLORER_BORDER = "#d6e1f2"
EXPLORER_TEXT = "#122033"
EXPLORER_MUTED = "#66758d"
EXPLORER_ACCENT = "#3b82f6"
EXPLORER_ACCENT_HOVER = "#2563eb"
EXPLORER_ACCENT_SOFT = "#e8f1ff"
EXPLORER_SUCCESS = "#10b981"
EXPLORER_DANGER = "#dc2626"
EXPLORER_DANGER_SOFT = "#fee2e2"


class ExplorerCard(ctk.CTkFrame):
    def __init__(self, parent, **kwargs):
        kwargs.setdefault("fg_color", EXPLORER_PANEL)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", EXPLORER_BORDER)
        super().__init__(
            parent,
            corner_radius=16,
            **kwargs,
        )


if sys.platform == "win32":
    WIN_LRESULT = ctypes.c_ssize_t
    WIN_HINSTANCE = wintypes.HANDLE
    WIN_HICON = wintypes.HANDLE
    WIN_HCURSOR = wintypes.HANDLE
    WIN_HBRUSH = wintypes.HANDLE
    WM_TRAYICON = 0x0400 + 220
    WM_TRAY_ADD = 0x8000 + 1
    WM_TRAY_REMOVE = 0x8000 + 2
    WM_TRAY_EXIT = 0x8000 + 3
    WM_COMMAND = 0x0111
    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004
    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002
    IDI_APPLICATION = 32512
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x00000010
    LR_DEFAULTSIZE = 0x00000040
    TPM_LEFTALIGN = 0x0000
    TPM_BOTTOMALIGN = 0x0020
    TPM_RIGHTBUTTON = 0x0002
    MF_STRING = 0x0000
    MF_SEPARATOR = 0x0800
    MENU_RESTORE = 2001
    MENU_EXIT = 2002

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
        ]

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", ctypes.WINFUNCTYPE(WIN_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", WIN_HINSTANCE),
            ("hIcon", WIN_HICON),
            ("hCursor", WIN_HCURSOR),
            ("hbrBackground", WIN_HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", POINT),
        ]

    TRAY_WNDPROC = ctypes.WINFUNCTYPE(WIN_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WindowsTrayIcon:
    def __init__(self, app):
        self.app = app
        self.is_supported = sys.platform == "win32"
        self._thread = None
        self._ready = threading.Event()
        self._hwnd = None
        self._icon_added = False
        self._wndproc = None
        self._icon_handle = None
        self._class_name = f"ZahiHostTrayWindow_{id(self)}"

    def ensure_ready(self) -> bool:
        if not self.is_supported:
            return False
        if self._thread and self._thread.is_alive():
            return self._ready.is_set()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self._ready.wait(timeout=2)

    def show(self) -> bool:
        if not self.ensure_ready() or not self._hwnd:
            return False
        ctypes.windll.user32.PostMessageW(self._hwnd, WM_TRAY_ADD, 0, 0)
        return True

    def hide(self):
        if self._hwnd:
            ctypes.windll.user32.PostMessageW(self._hwnd, WM_TRAY_REMOVE, 0, 0)

    def stop(self):
        if self._hwnd:
            ctypes.windll.user32.PostMessageW(self._hwnd, WM_TRAY_EXIT, 0, 0)

    def _build_nid(self, hwnd):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._load_icon_handle()
        nid.szTip = f"{APP_DISPLAY_NAME} {APP_SLOGAN}"[:127]
        return nid

    def _load_icon_handle(self):
        if self._icon_handle:
            return self._icon_handle
        if os.path.exists(APP_ICON_ICO):
            self._icon_handle = ctypes.windll.user32.LoadImageW(
                None,
                APP_ICON_ICO,
                IMAGE_ICON,
                0,
                0,
                LR_LOADFROMFILE | LR_DEFAULTSIZE,
            )
        if not self._icon_handle:
            self._icon_handle = ctypes.windll.user32.LoadIconW(None, IDI_APPLICATION)
        return self._icon_handle

    def _add_icon(self, hwnd):
        nid = self._build_nid(hwnd)
        ctypes.windll.shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        self._icon_added = True

    def _remove_icon(self, hwnd):
        if self._icon_added:
            nid = self._build_nid(hwnd)
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._icon_added = False

    def _show_menu(self, hwnd):
        menu = ctypes.windll.user32.CreatePopupMenu()
        ctypes.windll.user32.AppendMenuW(menu, MF_STRING, MENU_RESTORE, f"Open {APP_DISPLAY_NAME}")
        ctypes.windll.user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        ctypes.windll.user32.AppendMenuW(menu, MF_STRING, MENU_EXIT, "Exit App")
        point = POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        ctypes.windll.user32.TrackPopupMenu(
            menu,
            TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON,
            point.x,
            point.y,
            0,
            hwnd,
            None,
        )
        ctypes.windll.user32.DestroyMenu(menu)

    def _run(self):
        if not self.is_supported:
            return

        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAY_ADD:
                self._add_icon(hwnd)
                return 0
            if msg == WM_TRAY_REMOVE:
                self._remove_icon(hwnd)
                return 0
            if msg == WM_TRAY_EXIT:
                self._remove_icon(hwnd)
                ctypes.windll.user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_TRAYICON:
                if lparam in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self.app.after(0, self.app.show_from_tray)
                elif lparam == WM_RBUTTONUP:
                    self._show_menu(hwnd)
                return 0
            if msg == WM_COMMAND:
                command_id = wparam & 0xFFFF
                if command_id == MENU_RESTORE:
                    self.app.after(0, self.app.show_from_tray)
                elif command_id == MENU_EXIT:
                    self.app.after(0, self.app.exit_from_tray)
                return 0
            if msg == WM_CLOSE:
                self._remove_icon(hwnd)
                ctypes.windll.user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self._remove_icon(hwnd)
                ctypes.windll.user32.PostQuitMessage(0)
                return 0
            return ctypes.windll.user32.DefWindowProcW(
                hwnd,
                msg,
                wintypes.WPARAM(wparam),
                wintypes.LPARAM(lparam),
            )

        self._wndproc = TRAY_WNDPROC(wnd_proc)
        hinstance = ctypes.windll.kernel32.GetModuleHandleW(None)
        wnd_class = WNDCLASSW()
        wnd_class.lpfnWndProc = self._wndproc
        wnd_class.hInstance = hinstance
        wnd_class.lpszClassName = self._class_name
        wnd_class.hIcon = self._load_icon_handle()
        atom = ctypes.windll.user32.RegisterClassW(ctypes.byref(wnd_class))
        if not atom:
            self._ready.set()
            return

        self._hwnd = ctypes.windll.user32.CreateWindowExW(
            0,
            self._class_name,
            self._class_name,
            0,
            0,
            0,
            0,
            0,
            None,
            None,
            hinstance,
            None,
        )
        self._ready.set()
        if not self._hwnd:
            ctypes.windll.user32.UnregisterClassW(self._class_name, hinstance)
            return

        msg = MSG()
        while ctypes.windll.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            ctypes.windll.user32.TranslateMessage(ctypes.byref(msg))
            ctypes.windll.user32.DispatchMessageW(ctypes.byref(msg))

        ctypes.windll.user32.UnregisterClassW(self._class_name, hinstance)


class JsonEditorDialog(ctk.CTkToplevel):
    def __init__(self, parent, collection: str, doc_id: Optional[str], doc: Optional[dict], on_saved=None):
        super().__init__(parent)
        self.collection = collection
        self.doc_id = doc_id
        self.on_saved = on_saved
        self.title(f"{'Edit' if doc_id else 'New'} Record")
        self.geometry("720x560")
        self.minsize(600, 460)
        self.configure(fg_color=EXPLORER_BG)
        self.transient(parent)
        self.grab_set()

        ctk.CTkLabel(
            self,
            text=f"{'Edit' if doc_id else 'Create'} record in {collection}",
            font=("Segoe UI", 18, "bold"),
            text_color=EXPLORER_TEXT,
        ).pack(anchor="w", padx=18, pady=(16, 3))
        ctk.CTkLabel(
            self,
            text=doc_id or "A new document ID will be generated on save.",
            font=("Consolas", 11),
            text_color=EXPLORER_MUTED,
        ).pack(anchor="w", padx=18, pady=(0, 8))

        self.textbox = ctk.CTkTextbox(
            self,
            fg_color=EXPLORER_PANEL,
            border_color=EXPLORER_BORDER,
            border_width=1,
            text_color=EXPLORER_TEXT,
            font=("Consolas", 12),
            corner_radius=12,
        )
        self.textbox.pack(fill="both", expand=True, padx=18, pady=(0, 12))

        editable_doc = {k: v for k, v in (doc or {}).items() if k != "id" and not k.startswith("_")}
        self.textbox.insert("1.0", json.dumps(editable_doc, indent=2, ensure_ascii=False))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            btn_row,
            text="Cancel",
            width=100,
            fg_color="#ffffff",
            hover_color="#eff6ff",
            text_color=EXPLORER_TEXT,
            border_width=1,
            border_color=EXPLORER_BORDER,
            command=self.destroy,
        ).pack(side="left")
        ctk.CTkButton(
            btn_row,
            text="Save Record",
            width=120,
            fg_color=EXPLORER_ACCENT,
            hover_color=EXPLORER_ACCENT_HOVER,
            text_color="white",
            command=self.save_document,
        ).pack(side="right")

    def save_document(self):
        raw = self.textbox.get("1.0", "end").strip()
        if not raw:
            messagebox.showerror("Invalid JSON", "Document body cannot be empty.", parent=self)
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            messagebox.showerror("Invalid JSON", f"JSON parse error:\n{exc}", parent=self)
            return
        if not isinstance(payload, dict):
            messagebox.showerror("Invalid JSON", "Top-level JSON must be an object.", parent=self)
            return
        try:
            saved_id = save_document_record(self.collection, self.doc_id, payload)
            if self.on_saved:
                self.on_saved(saved_id)
            self.destroy()
        except Exception as exc:
            messagebox.showerror("Save Failed", str(exc), parent=self)


class CreateCollectionDialog(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.result = None
        self.title("Create Collection")
        self.geometry("640x560")
        self.minsize(560, 500)
        self.configure(fg_color=EXPLORER_BG)
        self.transient(parent)
        self.grab_set()

        ctk.CTkLabel(
            self,
            text="Create SQL or NoSQL Collection",
            font=("Segoe UI", 18, "bold"),
            text_color=EXPLORER_TEXT,
        ).pack(anchor="w", padx=18, pady=(16, 3))
        ctk.CTkLabel(
            self,
            text="NoSQL collections store JSON documents. SQL tables store typed columns and row records in the same ZahiHost database.",
            font=("Segoe UI", 10),
            text_color=EXPLORER_MUTED,
            wraplength=580,
            justify="left",
        ).pack(anchor="w", padx=18, pady=(0, 10))

        form = ExplorerCard(self)
        form.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        form.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(form, text="Collection Name", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        self.entry_name = ctk.CTkEntry(
            form,
            placeholder_text="letters, numbers, underscore only",
            height=34,
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            text_color=EXPLORER_TEXT,
            corner_radius=12,
        )
        self.entry_name.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))

        ctk.CTkLabel(form, text="Collection Mode", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=2, column=0, sticky="w", padx=14, pady=(0, 3))
        self.mode_menu = ctk.CTkOptionMenu(
            form,
            values=["nosql", "sql"],
            command=self.on_mode_change,
            fg_color=EXPLORER_PANEL_ALT,
            button_color=EXPLORER_ACCENT,
            button_hover_color=EXPLORER_ACCENT_HOVER,
            dropdown_fg_color=EXPLORER_PANEL,
            text_color=EXPLORER_TEXT,
            dropdown_text_color=EXPLORER_TEXT,
            width=160,
        )
        self.mode_menu.grid(row=3, column=0, sticky="w", padx=14, pady=(0, 10))
        self.mode_menu.set("nosql")

        ctk.CTkLabel(form, text="SQL Schema JSON", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=4, column=0, sticky="w", padx=14, pady=(0, 3))
        self.schema_textbox = ctk.CTkTextbox(
            form,
            height=220,
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            border_width=1,
            text_color=EXPLORER_TEXT,
            font=("Consolas", 11),
            corner_radius=12,
        )
        self.schema_textbox.grid(row=5, column=0, sticky="nsew", padx=14, pady=(0, 8))
        self.schema_textbox.insert(
            "1.0",
            json.dumps(
                [
                    {"name": "guest_name", "type": "TEXT", "nullable": False},
                    {"name": "nights", "type": "INTEGER", "nullable": False},
                    {"name": "total_amount", "type": "REAL", "nullable": True},
                ],
                indent=2,
            ),
        )

        self.mode_hint = ctk.CTkLabel(
            form,
            text="NoSQL mode ignores the schema box and creates a JSON document collection.",
            font=("Segoe UI", 10),
            text_color=EXPLORER_MUTED,
            wraplength=560,
            justify="left",
        )
        self.mode_hint.grid(row=6, column=0, sticky="w", padx=14, pady=(0, 12))
        self.on_mode_change("nosql")

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            btn_row,
            text="Cancel",
            width=100,
            fg_color="#ffffff",
            hover_color="#eff6ff",
            text_color=EXPLORER_TEXT,
            border_width=1,
            border_color=EXPLORER_BORDER,
            command=self.destroy,
        ).pack(side="left")
        ctk.CTkButton(
            btn_row,
            text="Create",
            width=110,
            fg_color=EXPLORER_ACCENT,
            hover_color=EXPLORER_ACCENT_HOVER,
            text_color="white",
            command=self.confirm,
        ).pack(side="right")

    def on_mode_change(self, value: str):
        is_sql = value == "sql"
        self.schema_textbox.configure(state="normal" if is_sql else "disabled")
        self.mode_hint.configure(
            text=(
                "SQL mode creates a typed table. Provide a JSON array of column definitions with name, type, and nullable."
                if is_sql
                else "NoSQL mode ignores the schema box and creates a JSON document collection."
            )
        )

    def confirm(self):
        name = self.entry_name.get().strip()
        if not name:
            messagebox.showerror("Missing Name", "Please enter a collection name.", parent=self)
            return

        mode = self.mode_menu.get().strip().lower()
        columns = []
        if mode == "sql":
            raw_schema = self.schema_textbox.get("1.0", "end").strip()
            if not raw_schema:
                messagebox.showerror("Missing Schema", "SQL tables need a schema JSON array.", parent=self)
                return
            try:
                columns = json.loads(raw_schema)
            except json.JSONDecodeError as exc:
                messagebox.showerror("Invalid Schema", f"Schema JSON parse error:\n{exc}", parent=self)
                return
            if not isinstance(columns, list):
                messagebox.showerror("Invalid Schema", "SQL schema must be a JSON array of column definitions.", parent=self)
                return

        self.result = {
            "name": name,
            "mode": mode,
            "columns": columns,
        }
        self.destroy()


class DataExplorerTab(ctk.CTkFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self.selected_collection = ""
        self.selected_collection_mode = "nosql"
        self.selected_doc_id = None
        self.documents = []
        self.collection_descriptors = {}
        self.offset = 0
        self.limit = 75
        self.filtered_total = 0
        self.filter_field = tk.StringVar()
        self.filter_operator = tk.StringVar(value="=")
        self.filter_value = tk.StringVar()
        self._build()
        self.refresh_all()

    def _build(self):
        self.configure(fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        hero = ExplorerCard(self, fg_color=EXPLORER_PANEL_SOFT)
        hero.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 6))
        hero.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            hero,
            text="Hybrid Data Explorer",
            font=("Segoe UI", 18, "bold"),
            text_color=EXPLORER_TEXT,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 2))
        ctk.CTkLabel(
            hero,
            text="Browse NoSQL collections and SQL tables in one compact desktop console.",
            font=("Segoe UI", 11),
            text_color=EXPLORER_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))

        stats = ctk.CTkFrame(hero, fg_color="transparent")
        stats.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 12))
        stats.grid_columnconfigure((0, 1, 2), weight=1)
        self.stat_collections = self._build_stat(stats, 0, "Collections")
        self.stat_documents = self._build_stat(stats, 1, "Documents")
        self.stat_path = self._build_stat(stats, 2, "Database")

        toolbar = ExplorerCard(self)
        toolbar.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 6))
        toolbar.grid_columnconfigure(1, weight=1)
        toolbar.grid_columnconfigure(3, weight=1)

        ctk.CTkLabel(toolbar, text="Collection", text_color=EXPLORER_MUTED, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, padx=(14, 6), pady=(12, 6), sticky="w")
        self.collection_menu = ctk.CTkOptionMenu(
            toolbar,
            values=["No collections"],
            command=self.on_collection_change,
            fg_color=EXPLORER_PANEL_ALT,
            button_color=EXPLORER_ACCENT,
            button_hover_color=EXPLORER_ACCENT_HOVER,
            dropdown_fg_color=EXPLORER_PANEL,
            text_color=EXPLORER_TEXT,
            dropdown_text_color=EXPLORER_TEXT,
            width=186,
        )
        self.collection_menu.grid(row=0, column=1, padx=(0, 10), pady=(12, 6), sticky="w")

        action_bar = ctk.CTkFrame(toolbar, fg_color="transparent")
        action_bar.grid(row=0, column=2, columnspan=2, padx=(0, 14), pady=(12, 6), sticky="e")
        ctk.CTkButton(action_bar, text="Refresh", width=74, height=32, fg_color="#ffffff", hover_color=EXPLORER_PANEL_ALT, text_color=EXPLORER_TEXT, border_width=1, border_color=EXPLORER_BORDER, command=self.refresh_all).pack(side="left", padx=(0, 4))
        ctk.CTkButton(action_bar, text="New Collection", width=104, height=32, fg_color="#ffffff", hover_color=EXPLORER_PANEL_ALT, text_color=EXPLORER_TEXT, border_width=1, border_color=EXPLORER_BORDER, command=self.create_collection).pack(side="left", padx=4)
        ctk.CTkButton(action_bar, text="Delete", width=80, height=32, fg_color=EXPLORER_DANGER_SOFT, hover_color="#fecaca", text_color=EXPLORER_DANGER, border_width=1, border_color="#fca5a5", command=self.delete_collection).pack(side="left", padx=4)
        self.btn_new_record = ctk.CTkButton(action_bar, text="New Record", width=102, height=32, fg_color=EXPLORER_ACCENT, hover_color=EXPLORER_ACCENT_HOVER, text_color="white", command=self.new_document)
        self.btn_new_record.pack(side="left", padx=(4, 0))

        ctk.CTkLabel(toolbar, text="Filter", text_color=EXPLORER_MUTED, font=("Segoe UI", 10, "bold")).grid(row=1, column=0, padx=(14, 6), pady=(0, 12), sticky="w")
        filter_row = ctk.CTkFrame(toolbar, fg_color="transparent")
        filter_row.grid(row=1, column=1, columnspan=2, padx=(0, 10), pady=(0, 12), sticky="ew")
        filter_row.grid_columnconfigure(2, weight=1)

        ctk.CTkEntry(filter_row, textvariable=self.filter_field, placeholder_text="field or id", height=32, width=126, fg_color="#ffffff", border_color=EXPLORER_BORDER, text_color=EXPLORER_TEXT).grid(row=0, column=0, padx=(0, 4), sticky="w")
        ctk.CTkOptionMenu(filter_row, variable=self.filter_operator, values=["=", "!=", ">", ">=", "<", "<=", "LIKE"], fg_color=EXPLORER_PANEL_ALT, button_color=EXPLORER_ACCENT, button_hover_color=EXPLORER_ACCENT_HOVER, dropdown_fg_color=EXPLORER_PANEL, text_color=EXPLORER_TEXT, dropdown_text_color=EXPLORER_TEXT, width=76).grid(row=0, column=1, padx=4, sticky="w")
        ctk.CTkEntry(filter_row, textvariable=self.filter_value, placeholder_text="value or JSON", height=32, fg_color="#ffffff", border_color=EXPLORER_BORDER, text_color=EXPLORER_TEXT).grid(row=0, column=2, padx=4, sticky="ew")
        ctk.CTkButton(filter_row, text="Apply", width=66, height=32, fg_color="#ffffff", hover_color=EXPLORER_PANEL_ALT, text_color=EXPLORER_TEXT, border_width=1, border_color=EXPLORER_BORDER, command=self.apply_filter).grid(row=0, column=3, padx=(4, 4), sticky="e")
        ctk.CTkButton(filter_row, text="Clear", width=66, height=32, fg_color="#ffffff", hover_color=EXPLORER_PANEL_ALT, text_color=EXPLORER_TEXT, border_width=1, border_color=EXPLORER_BORDER, command=self.clear_filter).grid(row=0, column=4, padx=(4, 0), sticky="e")

        self.notice_label = ctk.CTkLabel(toolbar, text="", text_color=EXPLORER_MUTED, font=("Segoe UI", 10))
        self.notice_label.grid(row=1, column=3, padx=(0, 14), pady=(0, 12), sticky="e")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 8))
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(0, weight=1)

        list_card = ExplorerCard(body)
        list_card.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        list_card.grid_rowconfigure(1, weight=1)
        list_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(list_card, text="Records", font=("Segoe UI", 13, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 5))

        tree_frame = ctk.CTkFrame(list_card, fg_color="transparent")
        tree_frame.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 5))
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Explorer.Treeview",
            background=EXPLORER_PANEL,
            foreground=EXPLORER_TEXT,
            fieldbackground=EXPLORER_PANEL,
            borderwidth=0,
            rowheight=28,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Explorer.Treeview.Heading",
            background=EXPLORER_PANEL_SOFT,
            foreground=EXPLORER_MUTED,
            borderwidth=0,
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "Explorer.Treeview",
            background=[("selected", EXPLORER_ACCENT_SOFT)],
            foreground=[("selected", EXPLORER_TEXT)],
        )

        self.tree = ttk.Treeview(
            tree_frame,
            columns=("id", "updated_at", "preview"),
            show="headings",
            style="Explorer.Treeview",
            selectmode="browse",
        )
        self.tree.heading("id", text="Document ID")
        self.tree.heading("updated_at", text="Updated")
        self.tree.heading("preview", text="Preview")
        self.tree.column("id", width=240, minwidth=180)
        self.tree.column("updated_at", width=150, minwidth=120)
        self.tree.column("preview", width=380, minwidth=220)
        self.tree.grid(row=0, column=0, sticky="nsew")

        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)
        self.tree.bind("<Double-1>", lambda _event: self.edit_selected())

        list_footer = ctk.CTkFrame(list_card, fg_color="transparent")
        list_footer.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 10))
        ctk.CTkButton(list_footer, text="Prev", width=62, height=30, fg_color="#ffffff", hover_color=EXPLORER_PANEL_ALT, text_color=EXPLORER_TEXT, border_width=1, border_color=EXPLORER_BORDER, command=self.prev_page).pack(side="left")
        self.page_label = ctk.CTkLabel(list_footer, text="Page 1", text_color=EXPLORER_MUTED, font=("Segoe UI", 10))
        self.page_label.pack(side="left", padx=8)
        ctk.CTkButton(list_footer, text="Next", width=62, height=30, fg_color="#ffffff", hover_color=EXPLORER_PANEL_ALT, text_color=EXPLORER_TEXT, border_width=1, border_color=EXPLORER_BORDER, command=self.next_page).pack(side="left")
        self.count_label = ctk.CTkLabel(list_footer, text="0 documents", text_color=EXPLORER_MUTED, font=("Segoe UI", 11))
        self.count_label.pack(side="right")

        inspector = ExplorerCard(body)
        inspector.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        inspector.grid_rowconfigure(2, weight=1)
        inspector.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(inspector, text="Inspector", font=("Segoe UI", 13, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 6))
        meta = ctk.CTkFrame(inspector, fg_color="transparent")
        meta.grid(row=1, column=0, sticky="ew", padx=12)
        meta.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(meta, text="Collection", text_color=EXPLORER_MUTED, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w", pady=2)
        self.meta_collection = ctk.CTkLabel(meta, text="-", text_color=EXPLORER_TEXT, font=("Consolas", 11))
        self.meta_collection.grid(row=0, column=1, sticky="w", pady=2)
        ctk.CTkLabel(meta, text="Mode", text_color=EXPLORER_MUTED, font=("Segoe UI", 10, "bold")).grid(row=1, column=0, sticky="w", pady=2)
        self.meta_mode = ctk.CTkLabel(meta, text="-", text_color=EXPLORER_TEXT, font=("Segoe UI", 11))
        self.meta_mode.grid(row=1, column=1, sticky="w", pady=2)
        ctk.CTkLabel(meta, text="Record ID", text_color=EXPLORER_MUTED, font=("Segoe UI", 10, "bold")).grid(row=2, column=0, sticky="w", pady=2)
        self.meta_id = ctk.CTkLabel(meta, text="-", text_color=EXPLORER_TEXT, font=("Consolas", 11), anchor="w", justify="left", wraplength=320)
        self.meta_id.grid(row=2, column=1, sticky="w", pady=2)
        ctk.CTkLabel(meta, text="Created", text_color=EXPLORER_MUTED, font=("Segoe UI", 10, "bold")).grid(row=3, column=0, sticky="w", pady=2)
        self.meta_created = ctk.CTkLabel(meta, text="-", text_color=EXPLORER_TEXT, font=("Segoe UI", 11))
        self.meta_created.grid(row=3, column=1, sticky="w", pady=2)
        ctk.CTkLabel(meta, text="Updated", text_color=EXPLORER_MUTED, font=("Segoe UI", 10, "bold")).grid(row=4, column=0, sticky="w", pady=(2, 10))
        self.meta_updated = ctk.CTkLabel(meta, text="-", text_color=EXPLORER_TEXT, font=("Segoe UI", 11))
        self.meta_updated.grid(row=4, column=1, sticky="w", pady=(2, 10))

        self.preview_box = ctk.CTkTextbox(
            inspector,
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            border_width=1,
            text_color=EXPLORER_TEXT,
            font=("Consolas", 11),
            corner_radius=14,
        )
        self.preview_box.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 8))

        inspector_actions = ctk.CTkFrame(inspector, fg_color="transparent")
        inspector_actions.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 12))
        self.btn_edit_record = ctk.CTkButton(inspector_actions, text="Edit Record", width=96, height=32, fg_color=EXPLORER_ACCENT, hover_color=EXPLORER_ACCENT_HOVER, text_color="white", command=self.edit_selected)
        self.btn_edit_record.pack(side="left")
        ctk.CTkButton(inspector_actions, text="Duplicate", width=86, height=32, fg_color="#ffffff", hover_color=EXPLORER_PANEL_ALT, text_color=EXPLORER_TEXT, border_width=1, border_color=EXPLORER_BORDER, command=self.duplicate_selected).pack(side="left", padx=6)
        self.btn_delete_record = ctk.CTkButton(inspector_actions, text="Delete", width=78, height=32, fg_color=EXPLORER_DANGER_SOFT, hover_color="#fecaca", text_color=EXPLORER_DANGER, border_width=1, border_color="#fca5a5", command=self.delete_selected)
        self.btn_delete_record.pack(side="left")

        self.set_preview({})

    def _build_stat(self, parent, column: int, label: str):
        card = ctk.CTkFrame(parent, fg_color=EXPLORER_PANEL_ALT, corner_radius=12, border_width=1, border_color=EXPLORER_BORDER)
        card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 6, 0))
        value = ctk.CTkLabel(card, text="0", font=("Segoe UI", 18, "bold"), text_color=EXPLORER_TEXT)
        value.pack(anchor="w", padx=12, pady=(8, 2))
        ctk.CTkLabel(card, text=label, font=("Segoe UI", 10, "bold"), text_color=EXPLORER_MUTED).pack(anchor="w", padx=12, pady=(0, 8))
        return value

    def set_notice(self, message: str, color: str = EXPLORER_MUTED):
        self.notice_label.configure(text=message, text_color=color)

    def refresh_all(self):
        self.refresh_stats()
        self.refresh_collections()
        self.load_documents()

    def refresh_stats(self):
        collection_count, document_count = collection_totals()
        self.stat_collections.configure(text=str(collection_count))
        self.stat_documents.configure(text=str(document_count))
        self.stat_path.configure(text=os.path.basename(DB_FILE))

    def current_descriptor(self) -> dict:
        return self.collection_descriptors.get(self.selected_collection, {"mode": "nosql", "schema": []})

    def update_collection_mode_ui(self):
        descriptor = self.current_descriptor()
        self.selected_collection_mode = descriptor.get("mode", "nosql")
        mode_label = "SQL Table" if self.selected_collection_mode == "sql" else "NoSQL Collection"
        self.meta_mode.configure(text=mode_label if self.selected_collection else "-")
        self.btn_new_record.configure(text="New Row" if self.selected_collection_mode == "sql" else "New Record")
        self.btn_edit_record.configure(text="Edit Row" if self.selected_collection_mode == "sql" else "Edit Record")
        self.btn_delete_record.configure(text="Delete Row" if self.selected_collection_mode == "sql" else "Delete")

    def refresh_collections(self):
        descriptors = list_collection_descriptors_local()
        self.collection_descriptors = {item["name"]: item for item in descriptors}
        collections = [item["name"] for item in descriptors]
        values = collections or ["No collections"]
        self.collection_menu.configure(values=values)
        if self.selected_collection not in collections:
            self.selected_collection = collections[0] if collections else ""
        self.collection_menu.set(self.selected_collection or "No collections")
        self.meta_collection.configure(text=self.selected_collection or "-")
        self.update_collection_mode_ui()

    def current_filters(self) -> List[dict]:
        if self.filter_field.get().strip() and self.filter_value.get().strip():
            return [{
                "field": self.filter_field.get().strip(),
                "operator": self.filter_operator.get().strip(),
                "value": self._coerce_filter_value(self.filter_value.get().strip()),
            }]
        return []

    def _coerce_filter_value(self, value: str):
        lowered = value.lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
        if lowered == "null":
            return None
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value

    def on_collection_change(self, value: str):
        self.selected_collection = "" if value == "No collections" else value
        self.offset = 0
        self.update_collection_mode_ui()
        self.load_documents()

    def apply_filter(self):
        self.offset = 0
        self.load_documents()

    def clear_filter(self):
        self.filter_field.set("")
        self.filter_operator.set("=")
        self.filter_value.set("")
        self.offset = 0
        self.load_documents()

    def load_documents(self):
        self.tree.delete(*self.tree.get_children())
        self.documents = []
        self.selected_doc_id = None
        if not self.selected_collection:
            self.count_label.configure(text="0 records")
            self.page_label.configure(text="Page 0 / 0")
            self.set_preview({})
            self.set_notice("Create or select a collection to begin.")
            return

        try:
            descriptor = self.current_descriptor()
            filters = self.current_filters()
            self.documents = get_documents_for_collection(
                self.selected_collection,
                filters=filters,
                sort_field="_updated_at",
                sort_direction="DESC",
                limit=self.limit,
                offset=self.offset,
            )
            self.filtered_total = count_documents_for_collection(self.selected_collection, filters=filters)
            for doc in self.documents:
                preview = {k: v for k, v in doc.items() if k != "id" and not k.startswith("_")}
                preview_json = json.dumps(preview, ensure_ascii=False)
                if len(preview_json) > 90:
                    preview_json = preview_json[:87] + "..."
                self.tree.insert("", "end", iid=doc["id"], values=(doc["id"], doc.get("_updated_at", ""), preview_json))

            page = self.offset // self.limit + 1 if self.filtered_total else 0
            pages = (self.filtered_total + self.limit - 1) // self.limit if self.filtered_total else 0
            self.page_label.configure(text=f"Page {page} / {pages}")
            self.count_label.configure(text=f"{self.filtered_total} records")
            mode_label = "SQL rows" if descriptor.get("mode") == "sql" else "documents"
            self.set_notice(f"Loaded {len(self.documents)} {mode_label} from {self.selected_collection}.", EXPLORER_MUTED)

            if self.documents:
                self.tree.selection_set(self.documents[0]["id"])
                self.update_inspector(self.documents[0])
            else:
                self.set_preview({})
        except Exception as exc:
            logger.error(f"Data explorer load failed: {exc}")
            self.set_notice(f"Load failed: {exc}", EXPLORER_DANGER)

    def on_tree_select(self, _event=None):
        selection = self.tree.selection()
        if not selection:
            return
        self.selected_doc_id = selection[0]
        doc = next((item for item in self.documents if item["id"] == self.selected_doc_id), None)
        self.update_inspector(doc or {})

    def set_preview(self, doc: dict):
        clean_doc = {k: v for k, v in doc.items() if k != "id" and not k.startswith("_")}
        self.preview_box.configure(state="normal")
        self.preview_box.delete("1.0", "end")
        self.preview_box.insert("1.0", json.dumps(clean_doc, indent=2, ensure_ascii=False) if clean_doc else "{}")
        self.preview_box.configure(state="disabled")
        self.meta_collection.configure(text=self.selected_collection or "-")
        self.update_collection_mode_ui()
        self.meta_id.configure(text=doc.get("id", "-"))
        self.meta_created.configure(text=doc.get("_created_at", "-"))
        self.meta_updated.configure(text=doc.get("_updated_at", "-"))

    def update_inspector(self, doc: dict):
        self.selected_doc_id = doc.get("id")
        self.set_preview(doc)

    def create_collection(self):
        dialog = CreateCollectionDialog(self)
        self.wait_window(dialog)
        if not dialog.result:
            return
        try:
            create_collection_local(
                dialog.result["name"].strip(),
                mode=dialog.result["mode"],
                columns=dialog.result["columns"],
            )
            self.selected_collection = dialog.result["name"].strip()
            self.offset = 0
            self.refresh_all()
            if 'app_gui' in globals() and hasattr(app_gui, "refresh_policy_collections"):
                app_gui.after(0, app_gui.refresh_policy_collections)
            created_mode = "SQL table" if dialog.result["mode"] == "sql" else "NoSQL collection"
            self.set_notice(f"{created_mode} '{self.selected_collection}' created.", EXPLORER_SUCCESS)
        except Exception as exc:
            messagebox.showerror("Create Collection Failed", str(exc), parent=self)

    def delete_collection(self):
        if not self.selected_collection:
            messagebox.showwarning("No Collection", "Select a collection first.", parent=self)
            return
        if not messagebox.askyesno(
            "Delete Collection",
            f"Delete '{self.selected_collection}' and all of its records?\nThis cannot be undone.",
            parent=self,
        ):
            return
        try:
            drop_collection_local(self.selected_collection)
            self.selected_collection = ""
            self.offset = 0
            self.refresh_all()
            if 'app_gui' in globals() and hasattr(app_gui, "refresh_policy_collections"):
                app_gui.after(0, app_gui.refresh_policy_collections)
            self.set_notice("Collection deleted.", EXPLORER_SUCCESS)
        except Exception as exc:
            messagebox.showerror("Delete Collection Failed", str(exc), parent=self)

    def new_document(self):
        if not self.selected_collection:
            messagebox.showwarning("No Collection", "Create or select a collection first.", parent=self)
            return
        descriptor = self.current_descriptor()
        template = (
            {column["name"]: None for column in descriptor.get("schema", [])}
            if descriptor.get("mode") == "sql"
            else {}
        )
        JsonEditorDialog(self, self.selected_collection, None, template, on_saved=self.on_document_saved)

    def edit_selected(self):
        if not self.selected_doc_id:
            messagebox.showwarning("No Record", "Select a record first.", parent=self)
            return
        doc = get_document_record(self.selected_collection, self.selected_doc_id)
        if not doc:
            messagebox.showerror("Missing Record", "The selected record could not be loaded.", parent=self)
            self.load_documents()
            return
        JsonEditorDialog(self, self.selected_collection, self.selected_doc_id, doc, on_saved=self.on_document_saved)

    def duplicate_selected(self):
        if not self.selected_doc_id:
            messagebox.showwarning("No Record", "Select a record first.", parent=self)
            return
        doc = get_document_record(self.selected_collection, self.selected_doc_id)
        if not doc:
            messagebox.showerror("Missing Record", "The selected record could not be loaded.", parent=self)
            return
        duplicate = {k: v for k, v in doc.items() if k != "id" and not k.startswith("_")}
        JsonEditorDialog(self, self.selected_collection, None, duplicate, on_saved=self.on_document_saved)

    def delete_selected(self):
        if not self.selected_doc_id:
            messagebox.showwarning("No Record", "Select a record first.", parent=self)
            return
        if not messagebox.askyesno(
            "Delete Record",
            f"Delete record '{self.selected_doc_id}'?\nThis cannot be undone.",
            parent=self,
        ):
            return
        try:
            delete_document_record(self.selected_collection, self.selected_doc_id)
            remaining = max(self.filtered_total - 1, 0)
            max_offset = ((remaining - 1) // self.limit) * self.limit if remaining else 0
            self.offset = min(self.offset, max_offset)
            self.load_documents()
            self.refresh_stats()
            self.set_notice("Record deleted.", EXPLORER_SUCCESS)
        except Exception as exc:
            messagebox.showerror("Delete Failed", str(exc), parent=self)

    def on_document_saved(self, saved_id: str):
        self.refresh_stats()
        self.offset = 0
        self.load_documents()
        if saved_id and self.tree.exists(saved_id):
            self.tree.selection_set(saved_id)
            self.tree.see(saved_id)
            self.on_tree_select()
        self.set_notice(f"Record '{saved_id}' saved.", EXPLORER_SUCCESS)

    def prev_page(self):
        if self.offset >= self.limit:
            self.offset -= self.limit
            self.load_documents()

    def next_page(self):
        if self.offset + self.limit < self.filtered_total:
            self.offset += self.limit
            self.load_documents()


# ==========================================
# 9. DESKTOP GUI
# ==========================================
ctk.set_appearance_mode("light")
ctk.set_default_color_theme("blue")

class LegacyAppGUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("StayInn Local Host")
        self.geometry("1220x820")
        self.minsize(1020, 720)
        self.configure(fg_color=EXPLORER_BG)
        self.protocol("WM_DELETE_WINDOW", self.attempt_close)
        
        self.server_started = False

        self.tabview = ctk.CTkTabview(
            self,
            fg_color=EXPLORER_PANEL,
            segmented_button_fg_color=EXPLORER_PANEL_ALT,
            segmented_button_selected_color=EXPLORER_ACCENT,
            segmented_button_selected_hover_color=EXPLORER_ACCENT_HOVER,
            segmented_button_unselected_color=EXPLORER_PANEL_ALT,
            segmented_button_unselected_hover_color=EXPLORER_BORDER,
            text_color=EXPLORER_TEXT,
        )
        self.tabview.pack(padx=12, pady=12, fill="both", expand=True)
        
        self.tab_dashboard = self.tabview.add("Dashboard")
        self.tab_data = self.tabview.add("Data Explorer")
        self.tab_settings = self.tabview.add("Settings")
        self.tab_logs = self.tabview.add("Logs")
        for tab in (self.tab_dashboard, self.tab_data, self.tab_settings, self.tab_logs):
            tab.configure(fg_color=EXPLORER_BG)

        self.build_dashboard()
        self.build_data_explorer()
        self.build_settings()
        self.build_logs()

        try:
            initialize_existing_tables()
            self.data_explorer.refresh_all()
        except Exception as e:
            logger.warning(f"Schema initialization skipped in GUI: {e}")
            self.data_explorer.set_notice(f"Schema migration deferred: {e}", EXPLORER_DANGER)
        
        self.setup_logging() # Attach GUI to logger
        
        if config_data.get("auto_start_server"):
            self.after(500, self.start_server)

    def build_dashboard(self):
        self.lbl_status = ctk.CTkLabel(self.tab_dashboard, text="🔴 Server Offline", font=("Helvetica", 18, "bold"), text_color="gray")
        self.lbl_status.pack(pady=(10, 20))

        # Local LAN URL
        self.lbl_lan = ctk.CTkLabel(self.tab_dashboard, text="Ethernet / Wi-Fi URL (For local computers):", font=("Helvetica", 12))
        self.lbl_lan.pack(anchor="w", padx=20)
        
        lan_frame = ctk.CTkFrame(self.tab_dashboard, fg_color="transparent")
        lan_frame.pack(fill="x", padx=20, pady=(0, 15))
        self.entry_lan = ctk.CTkEntry(lan_frame, state="normal")
        self.entry_lan.insert(0, LAN_URL)
        self.entry_lan.configure(state="readonly")
        self.entry_lan.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ctk.CTkButton(lan_frame, text="Copy", width=60, command=lambda: self.copy_to_clip(LAN_URL)).pack(side="right")

        # Ngrok URL
        self.lbl_ngrok = ctk.CTkLabel(self.tab_dashboard, text="Public Ngrok URL (For internet access):", font=("Helvetica", 12))
        self.lbl_ngrok.pack(anchor="w", padx=20)
        
        ngrok_frame = ctk.CTkFrame(self.tab_dashboard, fg_color="transparent")
        ngrok_frame.pack(fill="x", padx=20, pady=(0, 20))
        self.entry_ngrok = ctk.CTkEntry(ngrok_frame, state="normal")
        self.entry_ngrok.insert(0, PUBLIC_URL)
        self.entry_ngrok.configure(state="readonly")
        self.entry_ngrok.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.btn_copy_ngrok = ctk.CTkButton(ngrok_frame, text="Copy", width=60, command=lambda: self.copy_to_clip(self.entry_ngrok.get()))
        self.btn_copy_ngrok.pack(side="right")

        self.btn_start = ctk.CTkButton(self.tab_dashboard, text="▶ Start Server", fg_color="#10b981", hover_color="#059669", font=("Helvetica", 14, "bold"), command=self.start_server)
        self.btn_start.pack(pady=10)

    def build_data_explorer(self):
        self.data_explorer = DataExplorerTab(self.tab_data)
        self.data_explorer.pack(fill="both", expand=True, padx=2, pady=2)

    def build_settings(self):
        self.inp_token = ctk.CTkEntry(self.tab_settings, placeholder_text="Ngrok Auth Token", width=400)
        self.inp_token.insert(0, config_data.get("ngrok_token", ""))
        self.inp_token.pack(pady=(15, 5))

        self.inp_prop = ctk.CTkEntry(self.tab_settings, placeholder_text="Property ID (e.g., hotel_001)", width=400)
        self.inp_prop.insert(0, config_data.get("property_id", ""))
        self.inp_prop.pack(pady=5)

        self.inp_pass = ctk.CTkEntry(self.tab_settings, placeholder_text="Admin Close Password", show="*", width=400)
        self.inp_pass.insert(0, config_data.get("admin_password", ""))
        self.inp_pass.pack(pady=5)
        
        ctk.CTkLabel(self.tab_settings, text="Database & Uploads Folder:", font=("Helvetica", 11)).pack(anchor="w", padx=45, pady=(10,0))
        dir_frame = ctk.CTkFrame(self.tab_settings, fg_color="transparent")
        dir_frame.pack(fill="x", padx=45, pady=(0, 5))
        
        self.inp_data_dir = ctk.CTkEntry(dir_frame, placeholder_text="Select folder to save database...")
        self.inp_data_dir.insert(0, DATA_DIR)
        self.inp_data_dir.pack(side="left", fill="x", expand=True, padx=(0, 10))
        
        ctk.CTkButton(dir_frame, text="Browse", width=60, command=self.browse_folder).pack(side="right")

        switches_frame = ctk.CTkFrame(self.tab_settings, fg_color="transparent")
        switches_frame.pack(fill="x", padx=45, pady=10)
        
        self.switch_auto_server = ctk.CTkSwitch(switches_frame, text="Auto-start server when app opens")
        if config_data.get("auto_start_server"): self.switch_auto_server.select()
        self.switch_auto_server.pack(anchor="w", pady=5)

        self.switch_run_boot = ctk.CTkSwitch(switches_frame, text="Run app automatically when Windows starts")
        if config_data.get("run_on_boot"): self.switch_run_boot.select()
        self.switch_run_boot.pack(anchor="w", pady=5)

        ctk.CTkButton(self.tab_settings, text="💾 Save Settings", command=self.save_settings).pack(pady=15)

    def build_logs(self):
        # Read-only Text box for logs
        self.log_textbox = ctk.CTkTextbox(self.tab_logs, wrap="word", font=("Consolas", 12))
        self.log_textbox.pack(fill="both", expand=True, padx=10, pady=(10, 5))
        self.log_textbox.configure(state="disabled")
        
        self.btn_clear_logs = ctk.CTkButton(self.tab_logs, text="Clear Logs", width=100, fg_color="#ef4444", hover_color="#dc2626", command=self.clear_logs)
        self.btn_clear_logs.pack(pady=(0, 10))

    def build_dashboard(self):
        shell = ctk.CTkFrame(self.tab_dashboard, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=4, pady=4)
        shell.grid_columnconfigure(0, weight=3)
        shell.grid_columnconfigure(1, weight=2)
        shell.grid_rowconfigure(1, weight=1)

        hero = ExplorerCard(shell)
        hero.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        hero.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            hero,
            text="StayInn Control Center",
            font=("Segoe UI", 24, "bold"),
            text_color=EXPLORER_TEXT,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(
            hero,
            text="Run the local host, share URLs, and manage the SQLite database from one professional desktop workspace.",
            font=("Segoe UI", 12),
            text_color=EXPLORER_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        self.lbl_status = ctk.CTkLabel(
            hero,
            text="Server Offline",
            font=("Segoe UI", 18, "bold"),
            text_color=EXPLORER_MUTED,
        )
        self.lbl_status.grid(row=2, column=0, sticky="w", padx=14, pady=(0, 12))

        links_card = ExplorerCard(shell)
        links_card.grid(row=1, column=0, sticky="nsew", padx=(0, 5))
        links_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            links_card,
            text="Access Links",
            font=("Segoe UI", 15, "bold"),
            text_color=EXPLORER_TEXT,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(
            links_card,
            text="Use the LAN address inside your network, or the public address when ngrok is configured.",
            font=("Segoe UI", 11),
            text_color=EXPLORER_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))

        ctk.CTkLabel(
            links_card,
            text="Local Network URL",
            font=("Segoe UI", 11, "bold"),
            text_color=EXPLORER_MUTED,
        ).grid(row=2, column=0, sticky="w", padx=14)
        lan_row = ctk.CTkFrame(links_card, fg_color="transparent")
        lan_row.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 8))
        lan_row.grid_columnconfigure(0, weight=1)
        self.entry_lan = ctk.CTkEntry(
            lan_row,
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            text_color=EXPLORER_TEXT,
        )
        self.entry_lan.insert(0, LAN_URL)
        self.entry_lan.configure(state="readonly")
        self.entry_lan.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkButton(
            lan_row,
            text="Copy",
            width=66,
            fg_color="#ffffff",
            hover_color="#eff6ff",
            text_color=EXPLORER_TEXT,
            border_width=1,
            border_color=EXPLORER_BORDER,
            command=lambda: self.copy_to_clip(LAN_URL),
        ).grid(row=0, column=1, sticky="e")

        ctk.CTkLabel(
            links_card,
            text="Public URL",
            font=("Segoe UI", 11, "bold"),
            text_color=EXPLORER_MUTED,
        ).grid(row=4, column=0, sticky="w", padx=14)
        ngrok_row = ctk.CTkFrame(links_card, fg_color="transparent")
        ngrok_row.grid(row=5, column=0, sticky="ew", padx=14, pady=(4, 12))
        ngrok_row.grid_columnconfigure(0, weight=1)
        self.entry_ngrok = ctk.CTkEntry(
            ngrok_row,
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            text_color=EXPLORER_TEXT,
        )
        self.entry_ngrok.insert(0, PUBLIC_URL)
        self.entry_ngrok.configure(state="readonly")
        self.entry_ngrok.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.btn_copy_ngrok = ctk.CTkButton(
            ngrok_row,
            text="Copy",
            width=66,
            fg_color="#ffffff",
            hover_color="#eff6ff",
            text_color=EXPLORER_TEXT,
            border_width=1,
            border_color=EXPLORER_BORDER,
            command=lambda: self.copy_to_clip(self.entry_ngrok.get()),
        )
        self.btn_copy_ngrok.grid(row=0, column=1, sticky="e")

        ops_card = ExplorerCard(shell)
        ops_card.grid(row=1, column=1, sticky="nsew", padx=(5, 0))
        ops_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            ops_card,
            text="Host & Storage",
            font=("Segoe UI", 15, "bold"),
            text_color=EXPLORER_TEXT,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(
            ops_card,
            text="The desktop app keeps the API host, database path, and uploads folder visible at all times.",
            font=("Segoe UI", 11),
            text_color=EXPLORER_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))

        ctk.CTkLabel(
            ops_card,
            text="Database File",
            font=("Segoe UI", 11, "bold"),
            text_color=EXPLORER_MUTED,
        ).grid(row=2, column=0, sticky="w", padx=14)
        self.entry_db_file = ctk.CTkEntry(
            ops_card,
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            text_color=EXPLORER_TEXT,
        )
        self.entry_db_file.insert(0, DB_FILE)
        self.entry_db_file.configure(state="readonly")
        self.entry_db_file.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 8))

        ctk.CTkLabel(
            ops_card,
            text="Uploads Folder",
            font=("Segoe UI", 11, "bold"),
            text_color=EXPLORER_MUTED,
        ).grid(row=4, column=0, sticky="w", padx=14)
        self.entry_upload_dir = ctk.CTkEntry(
            ops_card,
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            text_color=EXPLORER_TEXT,
        )
        self.entry_upload_dir.insert(0, UPLOAD_DIR)
        self.entry_upload_dir.configure(state="readonly")
        self.entry_upload_dir.grid(row=5, column=0, sticky="ew", padx=14, pady=(4, 12))

        action_row = ctk.CTkFrame(ops_card, fg_color="transparent")
        action_row.grid(row=6, column=0, sticky="ew", padx=14, pady=(0, 12))
        self.btn_start = ctk.CTkButton(
            action_row,
            text="Start Server",
            fg_color=EXPLORER_ACCENT,
            hover_color=EXPLORER_ACCENT_HOVER,
            font=("Segoe UI", 13, "bold"),
            command=self.start_server,
        )
        self.btn_start.pack(side="left")
        ctk.CTkButton(
            action_row,
            text="Open Data Explorer",
            fg_color=EXPLORER_ACCENT,
            hover_color=EXPLORER_ACCENT_HOVER,
            text_color="white",
            command=lambda: self.tabview.set("Data Explorer"),
        ).pack(side="left", padx=10)
        ctk.CTkButton(
            action_row,
            text="Settings",
            fg_color="#ffffff",
            hover_color="#eff6ff",
            text_color=EXPLORER_TEXT,
            border_width=1,
            border_color=EXPLORER_BORDER,
            command=lambda: self.tabview.set("Settings"),
        ).pack(side="left")

    def build_settings(self):
        shell = ctk.CTkScrollableFrame(self.tab_settings, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=4, pady=4)
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_columnconfigure(1, weight=1)

        hero = ExplorerCard(shell)
        hero.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(
            hero,
            text="Settings",
            font=("Segoe UI", 22, "bold"),
            text_color=EXPLORER_TEXT,
        ).pack(anchor="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(
            hero,
            text="Configure remote access, the local property identity, and where StayInn stores its database files.",
            font=("Segoe UI", 12),
            text_color=EXPLORER_MUTED,
        ).pack(anchor="w", padx=14, pady=(0, 12))

        connection_card = ExplorerCard(shell)
        connection_card.grid(row=1, column=0, sticky="nsew", padx=(0, 5))
        connection_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(connection_card, text="Connection & Security", font=("Segoe UI", 15, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(connection_card, text="These settings control ngrok access and the password required to close the host app.", font=("Segoe UI", 11), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))

        ctk.CTkLabel(connection_card, text="Ngrok Auth Token", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=2, column=0, sticky="w", padx=14)
        self.inp_token = ctk.CTkEntry(connection_card, placeholder_text="Paste your ngrok token", fg_color="#ffffff", border_color=EXPLORER_BORDER, text_color=EXPLORER_TEXT)
        self.inp_token.insert(0, config_data.get("ngrok_token", ""))
        self.inp_token.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 8))

        ctk.CTkLabel(connection_card, text="Property ID", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=4, column=0, sticky="w", padx=14)
        self.inp_prop = ctk.CTkEntry(connection_card, placeholder_text="hotel_001", fg_color="#ffffff", border_color=EXPLORER_BORDER, text_color=EXPLORER_TEXT)
        self.inp_prop.insert(0, config_data.get("property_id", ""))
        self.inp_prop.grid(row=5, column=0, sticky="ew", padx=14, pady=(4, 8))

        ctk.CTkLabel(connection_card, text="Admin Close Password", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=6, column=0, sticky="w", padx=14)
        self.inp_pass = ctk.CTkEntry(connection_card, placeholder_text="Required when closing the host", show="*", fg_color="#ffffff", border_color=EXPLORER_BORDER, text_color=EXPLORER_TEXT)
        self.inp_pass.insert(0, config_data.get("admin_password", ""))
        self.inp_pass.grid(row=7, column=0, sticky="ew", padx=14, pady=(4, 12))

        storage_card = ExplorerCard(shell)
        storage_card.grid(row=1, column=1, sticky="nsew", padx=(5, 0))
        storage_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(storage_card, text="Storage & Startup", font=("Segoe UI", 15, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(storage_card, text="Choose where the host stores SQLite data and whether it should come online automatically.", font=("Segoe UI", 11), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))

        ctk.CTkLabel(storage_card, text="Database & Uploads Folder", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=2, column=0, sticky="w", padx=14)
        dir_row = ctk.CTkFrame(storage_card, fg_color="transparent")
        dir_row.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 10))
        dir_row.grid_columnconfigure(0, weight=1)
        self.inp_data_dir = ctk.CTkEntry(dir_row, placeholder_text="Select folder to save database...", fg_color="#ffffff", border_color=EXPLORER_BORDER, text_color=EXPLORER_TEXT)
        self.inp_data_dir.insert(0, DATA_DIR)
        self.inp_data_dir.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkButton(
            dir_row,
            text="Browse",
            width=78,
            fg_color="#ffffff",
            hover_color="#eff6ff",
            text_color=EXPLORER_TEXT,
            border_width=1,
            border_color=EXPLORER_BORDER,
            command=self.browse_folder,
        ).grid(row=0, column=1, sticky="e")

        self.switch_auto_server = ctk.CTkSwitch(
            storage_card,
            text="Start the FastAPI host when the app opens",
            progress_color=EXPLORER_ACCENT,
            button_color=EXPLORER_TEXT,
            button_hover_color="#ffffff",
        )
        if config_data.get("auto_start_server"):
            self.switch_auto_server.select()
        self.switch_auto_server.grid(row=4, column=0, sticky="w", padx=14, pady=4)

        self.switch_run_boot = ctk.CTkSwitch(
            storage_card,
            text="Launch this app automatically when Windows starts",
            progress_color=EXPLORER_ACCENT,
            button_color=EXPLORER_TEXT,
            button_hover_color="#ffffff",
        )
        if config_data.get("run_on_boot"):
            self.switch_run_boot.select()
        self.switch_run_boot.grid(row=5, column=0, sticky="w", padx=14, pady=(0, 6))

        ctk.CTkLabel(
            storage_card,
            text="Changing the storage folder takes effect after restarting the desktop app.",
            font=("Segoe UI", 11),
            text_color=EXPLORER_MUTED,
            wraplength=420,
            justify="left",
        ).grid(row=6, column=0, sticky="w", padx=14, pady=(0, 12))

        actions = ExplorerCard(shell)
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 6))
        ctk.CTkLabel(actions, text="Apply Changes", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).pack(anchor="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(actions, text="Save the current configuration to the local app profile.", font=("Segoe UI", 11), text_color=EXPLORER_MUTED).pack(anchor="w", padx=14, pady=(0, 8))
        ctk.CTkButton(
            actions,
            text="Save Settings",
            fg_color=EXPLORER_ACCENT,
            hover_color=EXPLORER_ACCENT_HOVER,
            text_color="white",
            font=("Segoe UI", 13, "bold"),
            command=self.save_settings,
        ).pack(anchor="w", padx=14, pady=(0, 12))

    def build_logs(self):
        shell = ctk.CTkFrame(self.tab_logs, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=4, pady=4)

        card = ExplorerCard(shell)
        card.pack(fill="both", expand=True)

        ctk.CTkLabel(card, text="Application Logs", font=("Segoe UI", 16, "bold"), text_color=EXPLORER_TEXT).pack(anchor="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(card, text="Live logs from the desktop app, FastAPI backend, and uvicorn server.", font=("Segoe UI", 11), text_color=EXPLORER_MUTED).pack(anchor="w", padx=14, pady=(0, 8))

        self.log_textbox = ctk.CTkTextbox(
            card,
            wrap="word",
            font=("Consolas", 12),
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            border_width=1,
            text_color=EXPLORER_TEXT,
        )
        self.log_textbox.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        self.log_textbox.configure(state="disabled")

        self.btn_clear_logs = ctk.CTkButton(
            card,
            text="Clear Logs",
            width=100,
            fg_color="#fee2e2",
            hover_color="#fecaca",
            text_color="#b91c1c",
            border_width=1,
            border_color="#fca5a5",
            command=self.clear_logs,
        )
        self.btn_clear_logs.pack(anchor="e", padx=14, pady=(0, 12))

    def setup_logging(self):
        # Format the log output
        formatter = logging.Formatter('[%(asctime)s] %(levelname)s: %(message)s', datefmt='%H:%M:%S')
        
        # Instantiate and attach custom GUI handler
        gui_handler = GUILogHandler(self.log_textbox)
        gui_handler.setFormatter(formatter)
        
        # Attach to the root logger to catch everything (App, FastAPI, and Uvicorn)
        logging.getLogger().addHandler(gui_handler)

    def clear_logs(self):
        self.log_textbox.configure(state="normal")
        self.log_textbox.delete("1.0", "end")
        self.log_textbox.configure(state="disabled")

    def browse_folder(self):
        folder = filedialog.askdirectory(initialdir=DATA_DIR)
        if folder:
            if not os.access(folder, os.W_OK):
                messagebox.showerror("Permission Denied", "Cannot write to selected folder. Please choose a different location.")
                return
            self.inp_data_dir.delete(0, "end")
            self.inp_data_dir.insert(0, folder)

    def save_settings(self):
        new_dir = self.inp_data_dir.get().strip()
        dir_changed = new_dir != DATA_DIR
        
        success = save_config(
            self.inp_token.get().strip(), 
            self.inp_prop.get().strip(), 
            self.inp_pass.get().strip(),
            bool(self.switch_auto_server.get()),
            bool(self.switch_run_boot.get()),
            new_dir
        )
        
        if success:
            if dir_changed:
                messagebox.showwarning("Restart Required", "Data directory changed!\n\nPlease close and reopen the application to load the new database location.")
            else:
                messagebox.showinfo("Saved", "Settings saved successfully!")

    def copy_to_clip(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def start_server(self):
        if not self.server_started:
            self.server_started = True
            self.btn_start.configure(state="disabled", text="Server is Running")
            self.lbl_status.configure(text="🟡 Booting Up...", text_color="#f59e0b")
            
            logger.info("Initiating server boot sequence...")
            threading.Thread(target=run_fastapi, daemon=True).start()

    def update_status(self, url, state):
        self.entry_ngrok.configure(state="normal")
        self.entry_ngrok.delete(0, "end")
        self.entry_ngrok.insert(0, url)
        self.entry_ngrok.configure(state="readonly")
        
        if state == "Online":
            self.lbl_status.configure(text="🟢 Server Online", text_color="#10b981")
        elif state == "Warning":
            self.lbl_status.configure(text="🟠 Local Only (No Ngrok)", text_color="#f59e0b")
        else:
            self.lbl_status.configure(text="🔴 Error Starting Server", text_color="#ef4444")

    def start_server(self):
        if not self.server_started:
            self.server_started = True
            self.btn_start.configure(state="disabled", text="Server Running")
            self.lbl_status.configure(text="Server Starting", text_color="#f59e0b")

            logger.info("Initiating server boot sequence...")
            threading.Thread(target=run_fastapi, daemon=True).start()

    def update_status(self, url, state):
        self.entry_ngrok.configure(state="normal")
        self.entry_ngrok.delete(0, "end")
        self.entry_ngrok.insert(0, url)
        self.entry_ngrok.configure(state="readonly")

        if state == "Online":
            self.lbl_status.configure(text="Server Online", text_color="#10b981")
        elif state == "Warning":
            self.lbl_status.configure(text="Local Network Only", text_color="#f59e0b")
        else:
            self.lbl_status.configure(text="Server Error", text_color="#ef4444")

    def attempt_close(self):
        dialog = ctk.CTkInputDialog(text="Enter Admin Password to close:", title="Security")
        pwd = dialog.get_input()
        
        if pwd == config_data.get("admin_password"):
            ngrok.kill()
            os._exit(0) 
        elif pwd is not None:
            messagebox.showerror("Denied", "Incorrect Password. Server is still running.")


class AppGUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_DISPLAY_NAME} | {APP_SLOGAN}")
        self.geometry("1160x720")
        self.minsize(960, 640)
        self.configure(fg_color=EXPLORER_BG)
        self.protocol("WM_DELETE_WINDOW", self.attempt_close)
        self.brand_icon = None
        self.selected_policy_collection = ""
        self.collection_policy_draft = json.loads(json.dumps(config_data.get("collection_policies", {})))
        self.collection_policy_switches = {}
        self.endpoint_switches = {}
        self._apply_brand_assets()

        self.server_started = False
        self.tray_hidden = False
        self.tray_icon = WindowsTrayIcon(self)

        shell = ctk.CTkFrame(self, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=10, pady=10)
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_rowconfigure(1, weight=1)

        header = ExplorerCard(shell, fg_color=EXPLORER_PANEL_SOFT)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text=APP_DISPLAY_NAME,
            font=("Segoe UI", 22, "bold"),
            text_color=EXPLORER_TEXT,
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 2))
        ctk.CTkLabel(
            header,
            text=f"{APP_SLOGAN} desktop control center for secure API hosting, NoSQL data management, and clean remote sharing.",
            font=("Segoe UI", 11),
            text_color=EXPLORER_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 12))

        badge = ctk.CTkFrame(
            header,
            fg_color=EXPLORER_ACCENT_SOFT,
            corner_radius=14,
            border_width=1,
            border_color=EXPLORER_BORDER,
        )
        badge.grid(row=0, column=1, rowspan=2, sticky="e", padx=16, pady=12)
        ctk.CTkLabel(
            badge,
            text=APP_SLOGAN,
            font=("Segoe UI", 10, "bold"),
            text_color=EXPLORER_ACCENT,
        ).pack(padx=10, pady=5)

        tabs_shell = ExplorerCard(shell)
        tabs_shell.grid(row=1, column=0, sticky="nsew")
        tabs_shell.grid_columnconfigure(0, weight=1)
        tabs_shell.grid_rowconfigure(0, weight=1)

        self.tabview = ctk.CTkTabview(
            tabs_shell,
            fg_color="transparent",
            corner_radius=16,
            segmented_button_fg_color=EXPLORER_PANEL_ALT,
            segmented_button_selected_color=EXPLORER_ACCENT_SOFT,
            segmented_button_selected_hover_color="#d9e8ff",
            segmented_button_unselected_color=EXPLORER_PANEL,
            segmented_button_unselected_hover_color=EXPLORER_PANEL_ALT,
            text_color=EXPLORER_TEXT,
        )
        self.tabview.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        try:
            self.tabview._segmented_button.configure(height=36, font=("Segoe UI", 12, "bold"), corner_radius=14)
        except Exception:
            pass

        self.tab_dashboard = self.tabview.add("Overview")
        self.tab_data = self.tabview.add("Data Explorer")
        self.tab_settings = self.tabview.add("Settings")
        self.tab_help = self.tabview.add("Help")
        self.tab_logs = self.tabview.add("Activity")
        for tab in (self.tab_dashboard, self.tab_data, self.tab_settings, self.tab_help, self.tab_logs):
            tab.configure(fg_color=EXPLORER_BG)

        self.build_dashboard()
        self.build_data_explorer()
        self.build_settings()
        self.build_help()
        self.build_logs()

        try:
            initialize_existing_tables()
            self.data_explorer.refresh_all()
        except Exception as e:
            logger.warning(f"Schema initialization skipped in GUI: {e}")
            self.data_explorer.set_notice(f"Schema migration deferred: {e}", EXPLORER_DANGER)

        self.setup_logging()

        if config_data.get("auto_start_server"):
            self.after(400, self.start_server)
        if config_data.get("launch_to_tray"):
            self.after(900 if config_data.get("auto_start_server") else 550, self.hide_to_tray)

    def _entry(self, parent, placeholder: str, show: Optional[str] = None):
        return ctk.CTkEntry(
            parent,
            placeholder_text=placeholder,
            show=show,
            height=34,
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            text_color=EXPLORER_TEXT,
            corner_radius=12,
        )

    def _readonly_entry(self, parent, value: str):
        entry = self._entry(parent, "")
        entry.insert(0, value)
        entry.configure(state="readonly")
        return entry

    def _secondary_button(self, parent, text: str, command, width: int = 90):
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            width=width,
            height=34,
            fg_color="#ffffff",
            hover_color=EXPLORER_PANEL_ALT,
            text_color=EXPLORER_TEXT,
            border_width=1,
            border_color=EXPLORER_BORDER,
            corner_radius=12,
        )

    def _primary_button(self, parent, text: str, command, width: int = 100):
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            width=width,
            height=34,
            fg_color=EXPLORER_ACCENT,
            hover_color=EXPLORER_ACCENT_HOVER,
            text_color="white",
            corner_radius=12,
            font=("Segoe UI", 12, "bold"),
        )

    def _danger_button(self, parent, text: str, command, width: int = 90):
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            width=width,
            height=34,
            fg_color=EXPLORER_DANGER_SOFT,
            hover_color="#fecaca",
            text_color=EXPLORER_DANGER,
            border_width=1,
            border_color="#fca5a5",
            corner_radius=12,
        )

    def _build_switch(self, parent, text: str, command=None):
        return ctk.CTkSwitch(
            parent,
            text=text,
            command=command,
            progress_color=EXPLORER_ACCENT,
            button_color="#ffffff",
            button_hover_color="#f7faff",
            text_color=EXPLORER_TEXT,
        )

    def _set_switch_value(self, switch, enabled: bool):
        if enabled:
            switch.select()
        else:
            switch.deselect()

    def _apply_brand_assets(self):
        try:
            if os.path.exists(APP_ICON_ICO):
                self.iconbitmap(APP_ICON_ICO)
        except Exception:
            pass

        try:
            if os.path.exists(APP_ICON_PNG):
                self.brand_icon = tk.PhotoImage(file=APP_ICON_PNG)
                self.iconphoto(True, self.brand_icon)
        except Exception:
            self.brand_icon = None

    def _help_text(self, parent, row: int, title: str, body: str, wraplength: int = 420):
        ctk.CTkLabel(
            parent,
            text=title,
            font=("Segoe UI", 11, "bold"),
            text_color=EXPLORER_TEXT,
        ).grid(row=row, column=0, sticky="w", padx=14, pady=(10 if row else 12, 2))
        ctk.CTkLabel(
            parent,
            text=body,
            font=("Segoe UI", 10),
            text_color=EXPLORER_MUTED,
            wraplength=wraplength,
            justify="left",
        ).grid(row=row + 1, column=0, sticky="w", padx=14, pady=(0, 4))

    def build_dashboard(self):
        shell = ctk.CTkFrame(self.tab_dashboard, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=6, pady=6)
        shell.grid_columnconfigure((0, 1, 2), weight=1)

        hero = ExplorerCard(shell, fg_color=EXPLORER_PANEL_SOFT)
        hero.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        hero.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            hero,
            text=f"{APP_DISPLAY_NAME} Overview",
            font=("Segoe UI", 20, "bold"),
            text_color=EXPLORER_TEXT,
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 2))
        ctk.CTkLabel(
            hero,
            text=f"Launch the {APP_SLOGAN} host, share secure access links, and jump straight into the NoSQL data workspace.",
            font=("Segoe UI", 11),
            text_color=EXPLORER_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 8))

        hero_side = ctk.CTkFrame(hero, fg_color="transparent")
        hero_side.grid(row=0, column=1, rowspan=2, sticky="e", padx=16, pady=14)

        status_chip = ctk.CTkFrame(
            hero_side,
            fg_color=EXPLORER_PANEL,
            corner_radius=14,
            border_width=1,
            border_color=EXPLORER_BORDER,
        )
        status_chip.pack(anchor="e", pady=(0, 8))
        self.lbl_status = ctk.CTkLabel(
            status_chip,
            text="Server Offline",
            font=("Segoe UI", 11, "bold"),
            text_color=EXPLORER_MUTED,
        )
        self.lbl_status.pack(padx=10, pady=5)

        actions = ctk.CTkFrame(hero_side, fg_color="transparent")
        actions.pack(anchor="e")
        self.btn_start = self._primary_button(actions, "Start Server", self.start_server, width=112)
        self.btn_start.pack(side="left")
        self.btn_stop = self._danger_button(actions, "Stop", self.stop_server, width=74)
        self.btn_stop.configure(state="disabled")
        self.btn_stop.pack(side="left", padx=6)
        self.btn_hide = self._secondary_button(actions, "Hide", self.hide_to_tray, width=72)
        self.btn_hide.pack(side="left", padx=(0, 6))
        self._secondary_button(actions, "Data Explorer", lambda: self.tabview.set("Data Explorer"), width=112).pack(side="left", padx=6)
        self._secondary_button(actions, "Settings", lambda: self.tabview.set("Settings"), width=88).pack(side="left")

        links_card = ExplorerCard(shell)
        links_card.grid(row=1, column=0, sticky="nsew", padx=(0, 4))
        links_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(links_card, text="Local Network URL", font=("Segoe UI", 12, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 4))
        ctk.CTkLabel(links_card, text="Use this address on devices connected to the same network.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        local_row = ctk.CTkFrame(links_card, fg_color="transparent")
        local_row.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 12))
        local_row.grid_columnconfigure(0, weight=1)
        self.entry_lan = self._readonly_entry(local_row, LAN_URL)
        self.entry_lan.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._secondary_button(local_row, "Copy", lambda: self.copy_to_clip(LAN_URL), width=68).grid(row=0, column=1, sticky="e")

        public_card = ExplorerCard(shell)
        public_card.grid(row=1, column=1, sticky="nsew", padx=4)
        public_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(public_card, text="Public URL", font=("Segoe UI", 12, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 4))
        ctk.CTkLabel(public_card, text="Share this URL when ngrok is configured for remote access.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        public_row = ctk.CTkFrame(public_card, fg_color="transparent")
        public_row.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 12))
        public_row.grid_columnconfigure(0, weight=1)
        self.entry_ngrok = self._readonly_entry(public_row, PUBLIC_URL)
        self.entry_ngrok.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.btn_copy_ngrok = self._secondary_button(public_row, "Copy", lambda: self.copy_to_clip(self.entry_ngrok.get()), width=68)
        self.btn_copy_ngrok.grid(row=0, column=1, sticky="e")

        storage_card = ExplorerCard(shell)
        storage_card.grid(row=1, column=2, sticky="nsew", padx=(4, 0))
        storage_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(storage_card, text="Storage", font=("Segoe UI", 12, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 4))
        ctk.CTkLabel(storage_card, text="Database and uploads stay visible here for quick checks.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        ctk.CTkLabel(storage_card, text="Database File", font=("Segoe UI", 10, "bold"), text_color=EXPLORER_MUTED).grid(row=2, column=0, sticky="w", padx=14)
        self.entry_db_file = self._readonly_entry(storage_card, DB_FILE)
        self.entry_db_file.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 8))
        ctk.CTkLabel(storage_card, text="Uploads Folder", font=("Segoe UI", 10, "bold"), text_color=EXPLORER_MUTED).grid(row=4, column=0, sticky="w", padx=14)
        self.entry_upload_dir = self._readonly_entry(storage_card, UPLOAD_DIR)
        self.entry_upload_dir.grid(row=5, column=0, sticky="ew", padx=14, pady=(4, 12))
        storage_actions = ctk.CTkFrame(storage_card, fg_color="transparent")
        storage_actions.grid(row=6, column=0, sticky="w", padx=14, pady=(0, 12))
        self._secondary_button(storage_actions, "Copy DB Path", lambda: self.copy_to_clip(DB_FILE), width=104).pack(side="left")
        self._secondary_button(storage_actions, "Copy Uploads", lambda: self.copy_to_clip(UPLOAD_DIR), width=108).pack(side="left", padx=6)

    def build_data_explorer(self):
        self.data_explorer = DataExplorerTab(self.tab_data)
        self.data_explorer.pack(fill="both", expand=True, padx=0, pady=0)

    def build_settings(self):
        shell = ctk.CTkScrollableFrame(self.tab_settings, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=6, pady=6)
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_columnconfigure(1, weight=1)

        hero = ExplorerCard(shell, fg_color=EXPLORER_PANEL_SOFT)
        hero.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        hero.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hero, text="Configuration Center", font=("Segoe UI", 20, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 2))
        ctk.CTkLabel(hero, text=f"Manage branding, startup behavior, JWT security, and remote API exposure for {APP_DISPLAY_NAME}.", font=("Segoe UI", 11), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 12))
        hero_actions = ctk.CTkFrame(hero, fg_color="transparent")
        hero_actions.grid(row=0, column=1, rowspan=2, padx=16, pady=12, sticky="e")
        self._secondary_button(hero_actions, "Refresh Summary", self.refresh_settings_summary, width=124).pack(side="left", padx=(0, 6))
        self._primary_button(hero_actions, "Save Settings", self.save_settings, width=120).pack(side="left")

        software_card = ExplorerCard(shell)
        software_card.grid(row=1, column=0, sticky="nsew", padx=(0, 4), pady=(0, 8))
        software_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(software_card, text="Software Profile", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(software_card, text="ZahiHost runs as a branded WirelessDB desktop host with a local identity for this installation.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        ctk.CTkLabel(software_card, text="Software Name", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=2, column=0, sticky="w", padx=14)
        self.inp_app_name = self._readonly_entry(software_card, APP_DISPLAY_NAME)
        self.inp_app_name.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 8))
        ctk.CTkLabel(software_card, text="Slogan", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=4, column=0, sticky="w", padx=14)
        self.inp_app_slogan = self._readonly_entry(software_card, APP_SLOGAN)
        self.inp_app_slogan.grid(row=5, column=0, sticky="ew", padx=14, pady=(4, 8))
        ctk.CTkLabel(software_card, text="Property ID", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=6, column=0, sticky="w", padx=14)
        self.inp_prop = self._entry(software_card, "hotel_001")
        self.inp_prop.insert(0, config_data.get("property_id", ""))
        self.inp_prop.grid(row=7, column=0, sticky="ew", padx=14, pady=(4, 8))
        ctk.CTkLabel(software_card, text="Window Icon", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=8, column=0, sticky="w", padx=14)
        icon_path = APP_ICON_PNG if os.path.exists(APP_ICON_PNG) else APP_ICON_ICO
        self.inp_icon_path = self._readonly_entry(software_card, icon_path or "Icon not found")
        self.inp_icon_path.grid(row=9, column=0, sticky="ew", padx=14, pady=(4, 12))

        startup_card = ExplorerCard(shell)
        startup_card.grid(row=1, column=1, sticky="nsew", padx=(4, 0), pady=(0, 8))
        startup_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(startup_card, text="Startup & Visibility", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(startup_card, text="Choose where data is stored and whether ZahiHost should start the API and hide into the tray automatically.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED, wraplength=440, justify="left").grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        ctk.CTkLabel(startup_card, text="Database & Uploads Folder", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=2, column=0, sticky="w", padx=14)
        dir_row = ctk.CTkFrame(startup_card, fg_color="transparent")
        dir_row.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 10))
        dir_row.grid_columnconfigure(0, weight=1)
        self.inp_data_dir = self._entry(dir_row, "Select folder to save database...")
        self.inp_data_dir.insert(0, DATA_DIR)
        self.inp_data_dir.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._secondary_button(dir_row, "Browse", self.browse_folder, width=78).grid(row=0, column=1, sticky="e")
        self.switch_auto_server = self._build_switch(startup_card, "Start the FastAPI host when the app opens", self.refresh_settings_summary)
        self._set_switch_value(self.switch_auto_server, bool(config_data.get("auto_start_server")))
        self.switch_auto_server.grid(row=4, column=0, sticky="w", padx=14, pady=4)
        self.switch_run_boot = self._build_switch(startup_card, "Launch ZahiHost automatically when Windows starts", self.refresh_settings_summary)
        self._set_switch_value(self.switch_run_boot, bool(config_data.get("run_on_boot")))
        self.switch_run_boot.grid(row=5, column=0, sticky="w", padx=14, pady=4)
        self.switch_launch_to_tray = self._build_switch(startup_card, "Open hidden in the system tray / hidden icons area", self.refresh_settings_summary)
        self._set_switch_value(self.switch_launch_to_tray, bool(config_data.get("launch_to_tray")))
        self.switch_launch_to_tray.grid(row=6, column=0, sticky="w", padx=14, pady=4)
        ctk.CTkLabel(startup_card, text="Changing the storage folder takes effect after restarting the desktop app.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED, wraplength=440, justify="left").grid(row=7, column=0, sticky="w", padx=14, pady=(0, 12))

        security_card = ExplorerCard(shell)
        security_card.grid(row=2, column=0, sticky="nsew", padx=(0, 4), pady=(0, 8))
        security_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(security_card, text="Security Controls", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(security_card, text="Set the close password, enable JWT, and define how strongly the API is protected.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED, wraplength=440, justify="left").grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        ctk.CTkLabel(security_card, text="Admin Close Password", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=2, column=0, sticky="w", padx=14)
        self.inp_pass = self._entry(security_card, "Required when closing the host", show="*")
        self.inp_pass.insert(0, config_data.get("admin_password", ""))
        self.inp_pass.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 8))
        self.switch_jwt_enabled = self._build_switch(security_card, "Enable JWT bearer tokens for API security", self.refresh_settings_summary)
        self._set_switch_value(self.switch_jwt_enabled, bool(config_data.get("jwt_enabled")))
        self.switch_jwt_enabled.grid(row=4, column=0, sticky="w", padx=14, pady=4)
        self.switch_jwt_reads = self._build_switch(security_card, "Require JWT for read routes", self.refresh_settings_summary)
        self._set_switch_value(self.switch_jwt_reads, bool(config_data.get("jwt_protect_reads")))
        self.switch_jwt_reads.grid(row=5, column=0, sticky="w", padx=14, pady=4)
        self.switch_jwt_writes = self._build_switch(security_card, "Require JWT for write routes", self.refresh_settings_summary)
        self._set_switch_value(self.switch_jwt_writes, bool(config_data.get("jwt_protect_writes")))
        self.switch_jwt_writes.grid(row=6, column=0, sticky="w", padx=14, pady=4)
        ctk.CTkLabel(security_card, text="JWT Secret", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=7, column=0, sticky="w", padx=14, pady=(6, 0))
        self.inp_jwt_secret = self._entry(security_card, "Signing secret used for HS256 bearer tokens")
        self.inp_jwt_secret.insert(0, config_data.get("jwt_secret", ""))
        self.inp_jwt_secret.grid(row=8, column=0, sticky="ew", padx=14, pady=(4, 8))
        ctk.CTkLabel(security_card, text="JWT Expiry (minutes)", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=9, column=0, sticky="w", padx=14)
        self.inp_jwt_exp = self._entry(security_card, "1440")
        self.inp_jwt_exp.insert(0, str(config_data.get("jwt_exp_minutes", 1440)))
        self.inp_jwt_exp.grid(row=10, column=0, sticky="ew", padx=14, pady=(4, 8))
        jwt_actions = ctk.CTkFrame(security_card, fg_color="transparent")
        jwt_actions.grid(row=11, column=0, sticky="w", padx=14, pady=(0, 12))
        self._secondary_button(jwt_actions, "Generate Secret", self.generate_jwt_secret, width=118).pack(side="left")
        self._secondary_button(jwt_actions, "Copy /auth/token", lambda: self.copy_to_clip("/auth/token"), width=122).pack(side="left", padx=6)

        access_card = ExplorerCard(shell)
        access_card.grid(row=2, column=1, sticky="nsew", padx=(4, 0), pady=(0, 8))
        access_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(access_card, text="Remote Access & API Surface", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(access_card, text="Control the ngrok tunnel token and decide which global HTTP endpoints stay enabled.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED, wraplength=440, justify="left").grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        ctk.CTkLabel(access_card, text="Ngrok Auth Token", font=("Segoe UI", 11, "bold"), text_color=EXPLORER_MUTED).grid(row=2, column=0, sticky="w", padx=14)
        self.inp_token = self._entry(access_card, "Paste your ngrok token")
        self.inp_token.insert(0, config_data.get("ngrok_token", ""))
        self.inp_token.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 8))
        endpoint_order = [
            "public_list_collections",
            "public_create_collections",
            "public_images_read",
            "public_images_upload",
        ]
        for index, key in enumerate(endpoint_order, start=4):
            switch = self._build_switch(access_card, f"Enable {PUBLIC_ENDPOINT_LABELS[key]}", self.refresh_settings_summary)
            self._set_switch_value(switch, bool(config_data.get(key)))
            switch.grid(row=index, column=0, sticky="w", padx=14, pady=4)
            self.endpoint_switches[key] = switch
        ctk.CTkLabel(access_card, text="Collection-specific document routes are managed in the permissions panel below. /auth/status stays available for monitoring, and /auth/token is active only when JWT is enabled.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED, wraplength=440, justify="left").grid(row=8, column=0, sticky="w", padx=14, pady=(4, 12))

        collection_card = ExplorerCard(shell)
        collection_card.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(0, 8))
        collection_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(collection_card, text="Collection Permissions", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(collection_card, text="Choose a collection and decide exactly which HTTP actions stay enabled for that table.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        collection_toolbar = ctk.CTkFrame(collection_card, fg_color="transparent")
        collection_toolbar.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 8))
        collection_toolbar.grid_columnconfigure(0, weight=1)
        self.policy_collection_menu = ctk.CTkOptionMenu(
            collection_toolbar,
            values=["No collections"],
            command=self.on_policy_collection_change,
            fg_color=EXPLORER_PANEL_ALT,
            button_color=EXPLORER_ACCENT,
            button_hover_color=EXPLORER_ACCENT_HOVER,
            dropdown_fg_color=EXPLORER_PANEL,
            text_color=EXPLORER_TEXT,
            dropdown_text_color=EXPLORER_TEXT,
            width=220,
        )
        self.policy_collection_menu.grid(row=0, column=0, sticky="w")
        actions = ctk.CTkFrame(collection_toolbar, fg_color="transparent")
        actions.grid(row=0, column=1, sticky="e")
        self._secondary_button(actions, "Refresh Collections", self.refresh_policy_collections, width=126).pack(side="left")
        self._secondary_button(actions, "Apply Policy", self.apply_selected_collection_policy, width=100).pack(side="left", padx=6)
        self._secondary_button(actions, "Reset Defaults", self.reset_selected_collection_policy, width=108).pack(side="left")
        permission_grid = ctk.CTkFrame(collection_card, fg_color="transparent")
        permission_grid.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 4))
        permission_grid.grid_columnconfigure((0, 1), weight=1)
        for idx, (key, label) in enumerate(COLLECTION_POLICY_LABELS.items()):
            switch = self._build_switch(permission_grid, label, self.refresh_settings_summary)
            switch.grid(row=idx // 2, column=idx % 2, sticky="w", padx=6, pady=4)
            self.collection_policy_switches[key] = switch
        self.policy_hint_label = ctk.CTkLabel(collection_card, text="", font=("Segoe UI", 10), text_color=EXPLORER_MUTED, wraplength=920, justify="left")
        self.policy_hint_label.grid(row=4, column=0, sticky="w", padx=14, pady=(4, 12))

        summary_card = ExplorerCard(shell)
        summary_card.grid(row=4, column=0, columnspan=2, sticky="nsew")
        summary_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(summary_card, text="Security & API Summary", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(summary_card, text="A live preview of what ZahiHost will expose and protect based on the current form values.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        self.settings_summary = ctk.CTkTextbox(
            summary_card,
            height=260,
            wrap="word",
            font=("Consolas", 11),
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            border_width=1,
            text_color=EXPLORER_TEXT,
            corner_radius=14,
        )
        self.settings_summary.grid(row=2, column=0, sticky="nsew", padx=14, pady=(0, 12))
        self.settings_summary.configure(state="disabled")

        self.refresh_policy_collections()
        self.refresh_settings_summary()

    def _current_policy_preview(self) -> dict:
        preview = json.loads(json.dumps(getattr(self, "collection_policy_draft", {})))
        if self.selected_policy_collection and self.collection_policy_switches:
            current_policy = {
                key: bool(switch.get())
                for key, switch in self.collection_policy_switches.items()
            }
            if current_policy == DEFAULT_COLLECTION_POLICY:
                preview.pop(self.selected_policy_collection, None)
            else:
                preview[self.selected_policy_collection] = current_policy
        return preview

    def refresh_policy_collections(self):
        collections = list_collections_local()
        values = collections or ["No collections"]
        self.policy_collection_menu.configure(values=values)
        if self.selected_policy_collection not in collections:
            self.selected_policy_collection = collections[0] if collections else ""
        self.policy_collection_menu.set(self.selected_policy_collection or "No collections")
        self.load_selected_collection_policy()

    def on_policy_collection_change(self, value: str):
        if getattr(self, "selected_policy_collection", ""):
            self.apply_selected_collection_policy(notify=False)
        self.selected_policy_collection = "" if value == "No collections" else value
        self.load_selected_collection_policy()

    def load_selected_collection_policy(self):
        if not self.selected_policy_collection:
            for key, switch in self.collection_policy_switches.items():
                self._set_switch_value(switch, DEFAULT_COLLECTION_POLICY[key])
                switch.configure(state="disabled")
            self.policy_hint_label.configure(
                text="Create a collection in Data Explorer to customize its API permissions.",
                text_color=EXPLORER_MUTED,
            )
            self.refresh_settings_summary()
            return

        stored = self.collection_policy_draft.get(self.selected_policy_collection, {})
        resolved = dict(DEFAULT_COLLECTION_POLICY)
        if isinstance(stored, dict):
            for key in DEFAULT_COLLECTION_POLICY:
                if key in stored:
                    resolved[key] = bool(stored[key])

        for key, switch in self.collection_policy_switches.items():
            switch.configure(state="normal")
            self._set_switch_value(switch, resolved.get(key, DEFAULT_COLLECTION_POLICY[key]))

        if self.selected_policy_collection in self.collection_policy_draft:
            message = f"Custom rules are staged for '{self.selected_policy_collection}'. Save Settings to persist them."
        else:
            message = f"'{self.selected_policy_collection}' is currently using the default collection policy."
        self.policy_hint_label.configure(text=message, text_color=EXPLORER_MUTED)
        self.refresh_settings_summary()

    def apply_selected_collection_policy(self, notify: bool = True):
        if not self.selected_policy_collection:
            self.policy_hint_label.configure(
                text="No collection selected yet. Create or select a collection first.",
                text_color=EXPLORER_DANGER,
            )
            return

        policy = {
            key: bool(switch.get())
            for key, switch in self.collection_policy_switches.items()
        }
        if policy == DEFAULT_COLLECTION_POLICY:
            self.collection_policy_draft.pop(self.selected_policy_collection, None)
            message = f"'{self.selected_policy_collection}' has been reset to the default collection policy."
        else:
            self.collection_policy_draft[self.selected_policy_collection] = policy
            message = f"Custom permissions staged for '{self.selected_policy_collection}'. Save Settings to apply them."
        self.policy_hint_label.configure(text=message, text_color=EXPLORER_SUCCESS if notify else EXPLORER_MUTED)
        self.refresh_settings_summary()

    def reset_selected_collection_policy(self):
        if not self.selected_policy_collection:
            self.policy_hint_label.configure(
                text="No collection selected yet. Create or select a collection first.",
                text_color=EXPLORER_DANGER,
            )
            return
        self.collection_policy_draft.pop(self.selected_policy_collection, None)
        self.load_selected_collection_policy()
        self.policy_hint_label.configure(
            text=f"'{self.selected_policy_collection}' now uses the default collection policy. Save Settings to persist the reset.",
            text_color=EXPLORER_SUCCESS,
        )

    def generate_jwt_secret(self):
        self.inp_jwt_secret.delete(0, "end")
        self.inp_jwt_secret.insert(0, secrets.token_hex(32))
        self.refresh_settings_summary()

    def refresh_settings_summary(self):
        if not hasattr(self, "settings_summary"):
            return

        try:
            jwt_expiry = max(int(self.inp_jwt_exp.get().strip() or "1440"), 1)
        except ValueError:
            jwt_expiry = 1440

        property_id = self.inp_prop.get().strip() or "hotel_001"
        jwt_enabled = bool(self.switch_jwt_enabled.get())
        jwt_reads = bool(self.switch_jwt_reads.get())
        jwt_writes = bool(self.switch_jwt_writes.get())
        policy_preview = self._current_policy_preview()

        lines = [
            f"{APP_DISPLAY_NAME} / {APP_SLOGAN}",
            "",
            "Software",
            f"- Property ID: {property_id}",
            f"- Branding: locked to {APP_DISPLAY_NAME} with the {APP_SLOGAN} slogan",
            f"- Icon asset: {os.path.basename(APP_ICON_PNG) if os.path.exists(APP_ICON_PNG) else 'missing'}",
            "",
            "Startup",
            f"- Auto start API server: {'On' if self.switch_auto_server.get() else 'Off'}",
            f"- Run on Windows startup: {'On' if self.switch_run_boot.get() else 'Off'}",
            f"- Launch hidden to tray: {'On' if self.switch_launch_to_tray.get() else 'Off'}",
            "",
            "Security",
            f"- Admin close password: {'Set' if self.inp_pass.get().strip() else 'Missing'}",
            f"- JWT bearer tokens: {'Enabled' if jwt_enabled else 'Disabled'}",
            f"- Read routes: {'JWT protected' if jwt_enabled and jwt_reads else 'Open when enabled'}",
            f"- Write routes: {'JWT protected' if jwt_enabled and jwt_writes else 'Open when enabled'}",
            f"- Token endpoint: {'POST /auth/token enabled' if jwt_enabled else 'POST /auth/token disabled until JWT is enabled'}",
            f"- JWT expiry: {jwt_expiry} minute(s)",
            "- Data modes: SQL and NoSQL",
            "",
            "Global API Surface",
        ]

        endpoint_lines = [
            ("GET /collections", bool(self.endpoint_switches.get("public_list_collections").get())),
            ("POST /collections/{name}", bool(self.endpoint_switches.get("public_create_collections").get())),
            ("GET /images/{id}", bool(self.endpoint_switches.get("public_images_read").get())),
            ("POST /images/upload", bool(self.endpoint_switches.get("public_images_upload").get())),
        ]
        for label, enabled in endpoint_lines:
            lines.append(f"- {label}: {'Enabled' if enabled else 'Disabled'}")
        lines.append("- GET /auth/status: Enabled")
        lines.append("- GET /collections-meta: Enabled with collection listing")
        lines.append("- GET /schema/{name}: Enabled with collection reads")
        lines.append("- GET /sql/tables and /sql/row aliases: Enabled through the same JWT and collection rules")
        lines.append("")
        lines.append("Collection Overrides")

        if policy_preview:
            for collection in sorted(policy_preview):
                resolved = dict(DEFAULT_COLLECTION_POLICY)
                stored = policy_preview.get(collection, {})
                if isinstance(stored, dict):
                    for key in DEFAULT_COLLECTION_POLICY:
                        if key in stored:
                            resolved[key] = bool(stored[key])
                disabled_actions = [
                    label
                    for key, label in COLLECTION_POLICY_LABELS.items()
                    if not resolved.get(key, DEFAULT_COLLECTION_POLICY[key])
                ]
                summary = ", ".join(disabled_actions) if disabled_actions else "Using default open actions"
                lines.append(f"- {collection}: {summary}")
        else:
            lines.append("- No custom collection overrides yet.")
            lines.append("- Default policy allows read/query/create/update/delete and blocks collection deletion.")

        lines.append("")
        lines.append("Notes")
        lines.append("- Collection permissions apply to all HTTP clients, including ngrok visitors when the tunnel is active.")
        lines.append("- Save Settings to persist the current form values into the desktop host configuration.")

        self.settings_summary.configure(state="normal")
        self.settings_summary.delete("1.0", "end")
        self.settings_summary.insert("1.0", "\n".join(lines))
        self.settings_summary.configure(state="disabled")

    def build_help(self):
        shell = ctk.CTkScrollableFrame(self.tab_help, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=6, pady=6)
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_columnconfigure(1, weight=1)

        hero = ExplorerCard(shell, fg_color=EXPLORER_PANEL_SOFT)
        hero.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        hero.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            hero,
            text=f"{APP_DISPLAY_NAME} Help Center",
            font=("Segoe UI", 20, "bold"),
            text_color=EXPLORER_TEXT,
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 2))
        ctk.CTkLabel(
            hero,
            text=f"Everything you need to run {APP_DISPLAY_NAME}, secure the API, manage collections, and troubleshoot common issues.",
            font=("Segoe UI", 11),
            text_color=EXPLORER_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 10))
        hero_actions = ctk.CTkFrame(hero, fg_color="transparent")
        hero_actions.grid(row=0, column=1, rowspan=2, sticky="e", padx=16, pady=12)
        self._secondary_button(hero_actions, "Overview", lambda: self.tabview.set("Overview"), width=82).pack(side="left", padx=(0, 6))
        self._secondary_button(hero_actions, "Data Explorer", lambda: self.tabview.set("Data Explorer"), width=108).pack(side="left", padx=6)
        self._secondary_button(hero_actions, "Settings", lambda: self.tabview.set("Settings"), width=82).pack(side="left", padx=6)
        self._secondary_button(hero_actions, "Activity", lambda: self.tabview.set("Activity"), width=82).pack(side="left", padx=(6, 0))

        getting_started = ExplorerCard(shell)
        getting_started.grid(row=1, column=0, sticky="nsew", padx=(0, 4), pady=(0, 8))
        getting_started.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(getting_started, text="Quick Start", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(getting_started, text="Use this order for the smoothest first setup.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        self._help_text(getting_started, 2, "1. Set identity and admin password", "Open Settings and confirm the Property ID, admin close password, and data folder. The admin password is required when closing the app.")
        self._help_text(getting_started, 4, "2. Decide startup behavior", "Turn on auto-start server if you want the API to boot with the app. Turn on launch hidden to tray if you want ZahiHost to start quietly in the hidden icons area.")
        self._help_text(getting_started, 6, "3. Configure remote access", "Paste your ngrok auth token in Settings if you want an internet-facing public URL. Without it, the app still works on your local network.")
        self._help_text(getting_started, 8, "4. Start the server", "Use the Overview tab to start the FastAPI host. The local URL is always shown there, and the public ngrok URL appears when the tunnel is active.")
        self._help_text(getting_started, 10, "5. Create SQL or NoSQL data spaces", "Go to Data Explorer, choose NoSQL for JSON documents or SQL for typed tables, then add, edit, duplicate, query, and delete records.")

        features = ExplorerCard(shell)
        features.grid(row=1, column=1, sticky="nsew", padx=(4, 0), pady=(0, 8))
        features.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(features, text="Feature Guide", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(features, text="What each main tab is for.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        self._help_text(features, 2, "Overview", "Start or stop the server, copy the LAN or public URL, open the main work areas, and quickly view the database and uploads paths.")
        self._help_text(features, 4, "Data Explorer", "Browse NoSQL collections and SQL tables, filter records, inspect timestamps, edit row data, and manage both modes from one hybrid explorer.")
        self._help_text(features, 6, "Settings", "Control branding visibility, startup options, ngrok access, JWT security, global endpoint switches, and per-collection permissions.")
        self._help_text(features, 8, "Help", "This tab explains the workflow, features, security model, and answers common questions so the software is easier to operate without outside notes.")
        self._help_text(features, 10, "Activity", "Review live logs from the desktop app, FastAPI server, and uvicorn so you can confirm startup, requests, and errors.")

        security = ExplorerCard(shell)
        security.grid(row=2, column=0, sticky="nsew", padx=(0, 4), pady=(0, 8))
        security.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(security, text="Security & API Control", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(security, text="How access protection works in ZahiHost.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        self._help_text(security, 2, "Admin close password", "Closing the window asks for the admin password. Use the Hide button if you want the app to keep running in the tray instead of exiting.")
        self._help_text(security, 4, "JWT security", "When JWT is enabled, clients can request a bearer token from POST /auth/token using the admin password. You can protect reads, writes, or both.")
        self._help_text(security, 6, "Global endpoint switches", "Settings can disable collection listing, collection creation, image reads, or image uploads entirely. Disabled endpoints return 403.")
        self._help_text(security, 8, "Per-collection permissions", "Each collection can allow or block reading, querying, creating, updating, deleting documents, and dropping the whole collection table.")
        self._help_text(security, 10, "Monitoring", "GET /auth/status returns a summary of the active security posture so you can inspect what is enabled without opening the desktop UI.")
        self._help_text(security, 12, "Hybrid API endpoints", "Use /collections, /doc, and /query for generic access across both modes. Use /collections-meta, /schema/{name}, /sql/tables, and /sql/row for SQL-aware metadata and alias routes.")

        faqs = ExplorerCard(shell)
        faqs.grid(row=2, column=1, sticky="nsew", padx=(4, 0), pady=(0, 8))
        faqs.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(faqs, text="FAQs", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(faqs, text="Common questions and quick answers.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        self._help_text(faqs, 2, "Why does the app ask for a password on close?", "That protects the local host from being shut down by someone who has desktop access. The password is managed in Settings.")
        self._help_text(faqs, 4, "How do I keep it running in the background?", "Use the Hide button on the Overview tab. That moves the app to the Windows tray / hidden icons area while keeping the service available.")
        self._help_text(faqs, 6, "Why am I getting 401 Unauthorized from the API?", "JWT protection is enabled for that route type. Request a token from POST /auth/token and send it as Authorization: Bearer <token>.")
        self._help_text(faqs, 8, "Why am I getting 403 Forbidden from the API?", "That route is disabled globally in Settings or the selected collection has a permission rule that blocks the action.")
        self._help_text(faqs, 10, "Why did changing the data folder not move my current database immediately?", "The desktop app warns when the data directory changes because a restart is needed before the new path becomes the active database location.")
        self._help_text(faqs, 12, "What if I do not use ngrok?", "That is fine. ZahiHost still works on the local network through the LAN URL shown in the Overview tab.")

        tips = ExplorerCard(shell)
        tips.grid(row=3, column=0, columnspan=2, sticky="nsew")
        tips.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(tips, text="Operational Tips", font=("Segoe UI", 14, "bold"), text_color=EXPLORER_TEXT).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(tips, text="Small habits that keep the host reliable and easy to manage.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        self._help_text(tips, 2, "Review Activity after important changes", "If a token fails, a route is blocked, or ngrok does not connect, the Activity tab is the fastest place to confirm what happened.")
        self._help_text(tips, 4, "Use collection rules carefully", "Blocking write actions is a strong safety control for production tables. Keep delete-collection disabled unless you truly want remote table deletion.")
        self._help_text(tips, 6, "Save Settings after adjusting permissions", "The summary panel in Settings shows the staged configuration, but the backend only persists those values after you click Save Settings.")
        self._help_text(tips, 8, "Prefer Hide for daily use", "If this machine is acting like a small office host, hide the app to tray instead of closing it so the API stays online and less visible on the desktop.")

    def build_logs(self):
        shell = ctk.CTkFrame(self.tab_logs, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=6, pady=6)

        card = ExplorerCard(shell)
        card.pack(fill="both", expand=True)

        header = ctk.CTkFrame(card, fg_color="transparent")
        header.pack(fill="x", padx=14, pady=(12, 6))
        ctk.CTkLabel(header, text="Activity", font=("Segoe UI", 16, "bold"), text_color=EXPLORER_TEXT).pack(side="left")
        ctk.CTkLabel(header, text=f"Live logs from the {APP_DISPLAY_NAME} desktop app, FastAPI backend, and uvicorn.", font=("Segoe UI", 10), text_color=EXPLORER_MUTED).pack(side="left", padx=10)
        self.btn_clear_logs = self._danger_button(header, "Clear Logs", self.clear_logs, width=96)
        self.btn_clear_logs.pack(side="right")

        self.log_textbox = ctk.CTkTextbox(
            card,
            wrap="word",
            font=("Consolas", 12),
            fg_color="#ffffff",
            border_color=EXPLORER_BORDER,
            border_width=1,
            text_color=EXPLORER_TEXT,
            corner_radius=14,
        )
        self.log_textbox.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self.log_textbox.configure(state="disabled")

    def setup_logging(self):
        formatter = logging.Formatter('[%(asctime)s] %(levelname)s: %(message)s', datefmt='%H:%M:%S')
        gui_handler = GUILogHandler(self.log_textbox)
        gui_handler.setFormatter(formatter)
        logging.getLogger().addHandler(gui_handler)

    def clear_logs(self):
        self.log_textbox.configure(state="normal")
        self.log_textbox.delete("1.0", "end")
        self.log_textbox.configure(state="disabled")

    def browse_folder(self):
        folder = filedialog.askdirectory(initialdir=DATA_DIR)
        if folder:
            if not os.access(folder, os.W_OK):
                messagebox.showerror("Permission Denied", "Cannot write to selected folder. Please choose a different location.")
                return
            self.inp_data_dir.delete(0, "end")
            self.inp_data_dir.insert(0, folder)

    def save_settings(self):
        new_dir = self.inp_data_dir.get().strip() or DATA_DIR
        dir_changed = new_dir != DATA_DIR
        property_id = self.inp_prop.get().strip() or "hotel_001"
        admin_password = self.inp_pass.get().strip()
        if not admin_password:
            messagebox.showerror("Missing Password", "Please set an admin close password before saving.")
            return

        try:
            jwt_exp_minutes = max(int(self.inp_jwt_exp.get().strip() or "1440"), 1)
        except ValueError:
            messagebox.showerror("Invalid JWT Expiry", "JWT expiry must be a whole number of minutes.")
            return

        jwt_secret = self.inp_jwt_secret.get().strip() or secrets.token_hex(32)
        if not self.inp_jwt_secret.get().strip():
            self.inp_jwt_secret.delete(0, "end")
            self.inp_jwt_secret.insert(0, jwt_secret)

        preview_policies = self._current_policy_preview()
        updated_config = dict(config_data)
        updated_config.update({
            "ngrok_token": self.inp_token.get().strip(),
            "property_id": property_id,
            "admin_password": admin_password,
            "auto_start_server": bool(self.switch_auto_server.get()),
            "run_on_boot": bool(self.switch_run_boot.get()),
            "launch_to_tray": bool(self.switch_launch_to_tray.get()),
            "jwt_enabled": bool(self.switch_jwt_enabled.get()),
            "jwt_protect_reads": bool(self.switch_jwt_reads.get()),
            "jwt_protect_writes": bool(self.switch_jwt_writes.get()),
            "jwt_secret": jwt_secret,
            "jwt_exp_minutes": jwt_exp_minutes,
            "public_list_collections": bool(self.endpoint_switches["public_list_collections"].get()),
            "public_create_collections": bool(self.endpoint_switches["public_create_collections"].get()),
            "public_images_read": bool(self.endpoint_switches["public_images_read"].get()),
            "public_images_upload": bool(self.endpoint_switches["public_images_upload"].get()),
            "collection_policies": preview_policies,
            "custom_data_dir": new_dir,
        })

        success = save_config(updated_config=updated_config)

        if success:
            self.collection_policy_draft = json.loads(json.dumps(preview_policies))
            self.refresh_policy_collections()
            self.refresh_settings_summary()
            if dir_changed:
                messagebox.showwarning("Restart Required", "Data directory changed.\n\nPlease close and reopen the application to load the new database location.")
            else:
                messagebox.showinfo("Saved", "ZahiHost settings saved successfully.")

    def copy_to_clip(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def hide_to_tray(self):
        if not self.tray_icon.is_supported:
            self.iconify()
            return
        if self.tray_icon.show():
            self.tray_hidden = True
            self.withdraw()
            logger.info(f"{APP_DISPLAY_NAME} hidden to the system tray.")

    def show_from_tray(self):
        if self.tray_hidden:
            self.tray_hidden = False
            self.tray_icon.hide()
            self.deiconify()
            self.after(50, self._focus_window)

    def _focus_window(self):
        self.lift()
        self.focus_force()

    def exit_from_tray(self):
        self.show_from_tray()
        self._prompt_and_exit()

    def _prompt_and_exit(self):
        dialog = ctk.CTkInputDialog(text="Enter admin password to close ZahiHost:", title=f"{APP_DISPLAY_NAME} Security")
        pwd = dialog.get_input()

        if pwd is not None and hmac.compare_digest(pwd, str(config_data.get("admin_password", ""))):
            self.tray_icon.stop()
            ngrok.kill()
            os._exit(0)
        if pwd is not None:
            messagebox.showerror("Denied", "Incorrect Password. Server is still running.")

    def start_server(self):
        if not self.server_started:
            self.server_started = True
            self.btn_start.configure(state="disabled", text="Server Running")
            self.btn_stop.configure(state="normal")
            self.lbl_status.configure(text="Server Starting", text_color="#f59e0b")
            logger.info("Initiating server boot sequence...")
            threading.Thread(target=run_fastapi, daemon=True).start()

    def stop_server(self):
        global SERVER_INSTANCE
        if self.server_started and SERVER_INSTANCE is not None:
            self.lbl_status.configure(text="Stopping Server", text_color="#f59e0b")
            self.btn_stop.configure(state="disabled", text="Stopping")
            SERVER_INSTANCE.should_exit = True

    def on_server_stopped(self):
        self.server_started = False
        self.btn_start.configure(state="normal", text="Start Server")
        self.btn_stop.configure(state="disabled", text="Stop")
        self.update_status("Waiting for server...", "Offline")

    def update_status(self, url, state):
        self.entry_ngrok.configure(state="normal")
        self.entry_ngrok.delete(0, "end")
        self.entry_ngrok.insert(0, url)
        self.entry_ngrok.configure(state="readonly")

        if state == "Online":
            self.lbl_status.configure(text="Server Online", text_color="#10b981")
        elif state == "Warning":
            self.lbl_status.configure(text="Local Network Only", text_color="#f59e0b")
        elif state == "Offline":
            self.lbl_status.configure(text="Server Offline", text_color=EXPLORER_MUTED)
        else:
            self.lbl_status.configure(text="Server Error", text_color="#ef4444")

    def attempt_close(self):
        self._prompt_and_exit()

if __name__ == "__main__":
    app_gui = AppGUI()
    app_gui.mainloop()
