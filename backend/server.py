import os
import uuid
import json
import logging
import asyncio
from typing import List, Optional, Any
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Body, File, UploadFile, Depends, Header, Request
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import database as db
import auth
from config import UPLOAD_DIR, load_config

logger = logging.getLogger("ZahiHost.Server")

config = load_config()

# Callback for GUI status updates
_status_callback = None

def set_status_callback(fn):
    global _status_callback
    _status_callback = fn

def _notify(url: str, state: str):
    if _status_callback:
        _status_callback(url, state)


# ── Auth middleware helpers ─────────────────────────────────────────────────

async def get_current_user(
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None),
):
    """Resolves caller from Bearer JWT or X-Api-Key header. Returns user dict or None."""
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:]
        payload = auth.decode_jwt(token, config.get("jwt_secret", ""))
        if payload:
            user = auth.get_user(payload.get("sub", ""))
            if user and user.get("is_active"):
                return user
        raise HTTPException(401, "Invalid or expired token")
    if x_api_key:
        key_data = auth.verify_api_key(x_api_key)
        if key_data:
            if key_data.get("user_id"):
                user = auth.get_user(key_data["user_id"])
                if user:
                    return {**user, "api_key_scopes": key_data.get("scopes", [])}
            return {"id": None, "username": "api_key", "role": "user", "api_key_scopes": key_data.get("scopes", [])}
        raise HTTPException(401, "Invalid API key")
    return None  # Unauthenticated


def require_admin(user=Depends(get_current_user)):
    if not user or user.get("role") != "admin":
        raise HTTPException(403, "Admin access required")
    return user


def require_auth(user=Depends(get_current_user)):
    if not user:
        raise HTTPException(401, "Authentication required")
    return user


# ── Pydantic models ─────────────────────────────────────────────────────────

class Filter(BaseModel):
    field: str
    operator: str = "="
    value: Any

class QueryRequest(BaseModel):
    filters: List[Filter] = []
    sort_field: Optional[str] = None
    sort_direction: str = "ASC"
    limit: int = 100
    offset: int = 0

class LoginRequest(BaseModel):
    username: str
    password: str

class CreateUserRequest(BaseModel):
    username: str
    password: str
    role: str = "user"

class UpdateUserRequest(BaseModel):
    role: Optional[str] = None
    is_active: Optional[bool] = None

class PermissionRequest(BaseModel):
    user_id: str
    collection: str
    can_read: bool = True
    can_write: bool = False
    can_delete: bool = False

class ApiKeyRequest(BaseModel):
    name: str
    user_id: Optional[str] = None
    scopes: List[str] = ["read"]

class ChangePasswordRequest(BaseModel):
    new_password: str


# ── Lifespan ────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    auth.ensure_admin_exists()
    
    token = config.get("ngrok_token", "")
    if token:
        try:
            from pyngrok import ngrok
            ngrok.set_auth_token(token)
            tunnel = ngrok.connect(config.get("port", 8000))
            public_url = tunnel.public_url
            logger.info(f"Tunnel live: {public_url}")
            _notify(public_url, "Online")
        except Exception as e:
            logger.error(f"Ngrok failed: {e}")
            _notify(f"Ngrok Error: {e}", "Error")
    else:
        _notify("No Ngrok Token — LAN Only", "Warning")
    
    yield
    
    try:
        from pyngrok import ngrok
        ngrok.kill()
    except Exception:
        pass


# ── App ─────────────────────────────────────────────────────────────────────

app = FastAPI(title="ZahiHost API", version="2.0.0", lifespan=lifespan)

app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Root ─────────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {"message": "ZahiHost API", "version": "2.0.0", "property_id": config.get("property_id")}

@app.get("/health")
async def health():
    collections = db.list_collections()
    return {"status": "ok", "collections": len(collections)}


# ── Auth endpoints ───────────────────────────────────────────────────────────

@app.post("/auth/login")
async def login(req: LoginRequest):
    user = auth.authenticate_user(req.username, req.password)
    if not user:
        raise HTTPException(401, "Invalid credentials")
    token = auth.create_jwt(
        {"sub": user["id"], "username": user["username"], "role": user["role"]},
        config.get("jwt_secret", ""),
        expires_in=86400 * 7,
    )
    return {"access_token": token, "token_type": "bearer", "user": user}

@app.get("/auth/me")
async def me(user=Depends(require_auth)):
    return user

@app.post("/auth/change-password")
async def change_password(req: ChangePasswordRequest, user=Depends(require_auth)):
    auth.change_password(user["id"], req.new_password)
    return {"status": "updated"}


# ── User management (admin only) ─────────────────────────────────────────────

@app.get("/admin/users")
async def list_users(user=Depends(require_admin)):
    return auth.list_users()

@app.post("/admin/users")
async def create_user(req: CreateUserRequest, user=Depends(require_admin)):
    try:
        return auth.create_user(req.username, req.password, req.role)
    except Exception as e:
        raise HTTPException(400, str(e))

@app.patch("/admin/users/{user_id}")
async def update_user(user_id: str, req: UpdateUserRequest, user=Depends(require_admin)):
    updates = {}
    if req.role is not None:
        updates["role"] = req.role
    if req.is_active is not None:
        updates["is_active"] = int(req.is_active)
    auth.update_user(user_id, updates)
    return {"status": "updated"}

@app.delete("/admin/users/{user_id}")
async def delete_user(user_id: str, user=Depends(require_admin)):
    auth.delete_user(user_id)
    return {"status": "deleted"}

@app.post("/admin/users/{user_id}/change-password")
async def admin_change_password(user_id: str, req: ChangePasswordRequest, user=Depends(require_admin)):
    auth.change_password(user_id, req.new_password)
    return {"status": "updated"}


# ── Permissions (admin only) ──────────────────────────────────────────────────

@app.get("/admin/permissions")
async def list_permissions(user=Depends(require_admin)):
    return auth.get_all_permissions()

@app.get("/admin/permissions/{user_id}")
async def user_permissions(user_id: str, user=Depends(require_admin)):
    return auth.get_permissions(user_id)

@app.post("/admin/permissions")
async def set_permission(req: PermissionRequest, user=Depends(require_admin)):
    auth.set_permission(req.user_id, req.collection, req.can_read, req.can_write, req.can_delete)
    return {"status": "set"}

@app.delete("/admin/permissions/{perm_id}")
async def delete_permission(perm_id: str, user=Depends(require_admin)):
    auth.delete_permission(perm_id)
    return {"status": "deleted"}


# ── API Keys ──────────────────────────────────────────────────────────────────

@app.get("/admin/api-keys")
async def list_api_keys(user=Depends(require_admin)):
    return auth.list_api_keys()

@app.post("/admin/api-keys")
async def create_api_key(req: ApiKeyRequest, user=Depends(require_admin)):
    return auth.create_api_key(req.name, req.user_id, req.scopes)

@app.delete("/admin/api-keys/{key_id}")
async def revoke_api_key(key_id: str, user=Depends(require_admin)):
    auth.revoke_api_key(key_id)
    return {"status": "revoked"}


# ── Collections ───────────────────────────────────────────────────────────────

@app.get("/collections")
async def list_collections(user=Depends(get_current_user)):
    return db.list_collections()

@app.post("/collections/{name}")
async def create_collection(name: str, user=Depends(require_auth)):
    if user.get("role") != "admin":
        raise HTTPException(403, "Admin access required to create collections")
    try:
        db.create_collection(name)
        return {"status": "created", "collection": name}
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.delete("/collections/{name}")
async def delete_collection(name: str, user=Depends(require_admin)):
    db.drop_collection(name)
    return {"status": "deleted"}


# ── Documents ─────────────────────────────────────────────────────────────────

def _check_perm(user, collection: str, action: str):
    if not user:
        raise HTTPException(401, "Authentication required")
    if user.get("role") == "admin":
        return
    if not auth.check_permission(user["id"], collection, action, user.get("role")):
        raise HTTPException(403, f"No {action} permission on '{collection}'")


@app.get("/collections/{collection}/docs")
async def get_docs(collection: str, limit: int = 100, offset: int = 0, user=Depends(get_current_user)):
    _check_perm(user, collection, "read")
    try:
        docs = db.query_collection(collection, [], None, "ASC", limit, offset)
        total = db.count_collection(collection)
        return {"docs": docs, "total": total, "limit": limit, "offset": offset}
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.post("/collections/{collection}/docs")
async def add_doc(collection: str, data: dict = Body(...), user=Depends(get_current_user)):
    _check_perm(user, collection, "write")
    try:
        doc_id = db.insert_document(collection, data)
        return {"status": "created", "id": doc_id}
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.post("/collections/{collection}/docs/{doc_id}")
async def upsert_doc(collection: str, doc_id: str, data: dict = Body(...), user=Depends(get_current_user)):
    _check_perm(user, collection, "write")
    try:
        db.upsert_document(collection, doc_id, data)
        return {"status": "ok", "id": doc_id}
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.get("/collections/{collection}/docs/{doc_id}")
async def get_doc(collection: str, doc_id: str, user=Depends(get_current_user)):
    _check_perm(user, collection, "read")
    try:
        doc = db.get_document(collection, doc_id)
        if not doc:
            raise HTTPException(404, "Document not found")
        return doc
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.patch("/collections/{collection}/docs/{doc_id}")
async def patch_doc(collection: str, doc_id: str, data: dict = Body(...), user=Depends(get_current_user)):
    _check_perm(user, collection, "write")
    try:
        doc = db.patch_document(collection, doc_id, data)
        if not doc:
            raise HTTPException(404, "Document not found")
        return doc
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.delete("/collections/{collection}/docs/{doc_id}")
async def delete_doc(collection: str, doc_id: str, user=Depends(get_current_user)):
    _check_perm(user, collection, "delete")
    try:
        if not db.delete_document(collection, doc_id):
            raise HTTPException(404, "Document not found")
        return {"status": "deleted"}
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.post("/collections/{collection}/query")
async def query_docs(collection: str, req: QueryRequest, user=Depends(get_current_user)):
    _check_perm(user, collection, "read")
    try:
        filters = [f.model_dump() for f in req.filters]
        docs = db.query_collection(collection, filters, req.sort_field, req.sort_direction, req.limit, req.offset)
        total = db.count_collection(collection)
        return {"docs": docs, "total": total}
    except Exception as e:
        raise HTTPException(500, str(e))


# ── Legacy doc endpoints (backward compat) ────────────────────────────────────

@app.post("/doc/{collection}")
async def add_doc_legacy(collection: str, data: dict = Body(...), user=Depends(get_current_user)):
    _check_perm(user, collection, "write")
    doc_id = db.insert_document(collection, data)
    return {"status": "created", "id": doc_id}

@app.post("/doc/{collection}/{doc_id}")
async def upsert_doc_legacy(collection: str, doc_id: str, data: dict = Body(...), user=Depends(get_current_user)):
    _check_perm(user, collection, "write")
    db.upsert_document(collection, doc_id, data)
    return {"status": "ok", "id": doc_id}

@app.get("/doc/{collection}/{doc_id}")
async def get_doc_legacy(collection: str, doc_id: str, user=Depends(get_current_user)):
    _check_perm(user, collection, "read")
    doc = db.get_document(collection, doc_id)
    return doc if doc else JSONResponse(status_code=404, content={"detail": "Not found"})

@app.patch("/doc/{collection}/{doc_id}")
async def patch_doc_legacy(collection: str, doc_id: str, data: dict = Body(...), user=Depends(get_current_user)):
    _check_perm(user, collection, "write")
    doc = db.patch_document(collection, doc_id, data)
    if not doc:
        raise HTTPException(404, "Not found")
    return doc

@app.delete("/doc/{collection}/{doc_id}")
async def delete_doc_legacy(collection: str, doc_id: str, user=Depends(get_current_user)):
    _check_perm(user, collection, "delete")
    db.delete_document(collection, doc_id)
    return {"status": "deleted"}


# ── Images ────────────────────────────────────────────────────────────────────

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp", "image/svg+xml"}
MAX_IMAGE_SIZE = 50 * 1024 * 1024  # 50 MB

@app.post("/images/upload")
async def upload_image(file: UploadFile = File(...), user=Depends(require_auth)):
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(400, f"Unsupported type: {file.content_type}")
    
    content = await file.read()
    if len(content) > MAX_IMAGE_SIZE:
        raise HTTPException(413, "File too large (max 50MB)")
    
    img_id = str(uuid.uuid4())
    ext = os.path.splitext(file.filename or "")[1] or ".jpg"
    filename = f"{img_id}{ext}"
    file_path = os.path.join(UPLOAD_DIR, filename)
    
    with open(file_path, "wb") as f:
        f.write(content)
    
    db.save_image_record(img_id, filename, file.filename or filename, file.content_type, len(content), file_path)
    
    return {
        "status": "success",
        "id": img_id,
        "url": f"/images/{img_id}",
        "size": len(content),
        "filename": file.filename,
    }

@app.get("/images")
async def list_images(limit: int = 50, offset: int = 0, user=Depends(require_auth)):
    images = db.list_images(limit, offset)
    return {"images": images, "limit": limit, "offset": offset}

@app.get("/images/{img_id}")
async def get_image(img_id: str):
    record = db.get_image_record(img_id)
    if record and os.path.exists(record["path"]):
        return FileResponse(record["path"], media_type=record.get("mime_type", "image/jpeg"))
    raise HTTPException(404, "Image not found")

@app.delete("/images/{img_id}")
async def delete_image(img_id: str, user=Depends(require_admin)):
    record = db.get_image_record(img_id)
    if not record:
        raise HTTPException(404, "Image not found")
    try:
        if os.path.exists(record["path"]):
            os.remove(record["path"])
    except Exception:
        pass
    conn = db.get_db()
    try:
        conn.execute("DELETE FROM images WHERE id=?", (img_id,))
        conn.commit()
    finally:
        conn.close()
    return {"status": "deleted"}


# ── Server runner ─────────────────────────────────────────────────────────────

_server_instance = None

def run_server(port: int = 8000):
    global _server_instance
    cfg = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=port,
        loop="asyncio",
        log_level="warning",
    )
    _server_instance = uvicorn.Server(cfg)
    _server_instance.install_signal_handlers = lambda: None
    _server_instance.run()