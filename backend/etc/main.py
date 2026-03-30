import os
import sys
import json
import socket
import threading
import sqlite3
import re
import uuid
import logging
from typing import List, Optional

import customtkinter as ctk
from tkinter import messagebox
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Body, File, UploadFile
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import FileResponse
from pydantic import BaseModel
from pyngrok import ngrok

# ==========================================
# 1. LOGGING & OS PATH SETUP
# ==========================================
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("StayyInn_Host")

APP_NAME = "StayyInn"

def get_app_data_dir():
    if sys.platform == "win32":
        base_dir = os.getenv("LOCALAPPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base_dir = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base_dir = os.path.join(os.path.expanduser("~"), ".config")
    
    app_dir = os.path.join(base_dir, APP_NAME)
    os.makedirs(app_dir, exist_ok=True)
    return app_dir

APP_DIR = get_app_data_dir()
UPLOAD_DIR = os.path.join(APP_DIR, "uploads")
DB_FILE = os.path.join(APP_DIR, "ZahiHost.db")
CONFIG_FILE = os.path.join(APP_DIR, "config.json")

os.makedirs(UPLOAD_DIR, exist_ok=True)

# ==========================================
# 2. CONFIGURATION MANAGER
# ==========================================
config_data = {
    "ngrok_token": "",
    "property_id": "hotel_001",
    "admin_password": "admin",
    "auto_start_server": False, # New: Start API automatically when app opens
    "run_on_boot": False        # New: Start app automatically when Windows boots
}

if os.path.exists(CONFIG_FILE):
    with open(CONFIG_FILE, "r") as f:
        config_data.update(json.load(f))

def save_config(token, prop_id, password, auto_server, run_boot):
    config_data["ngrok_token"] = token
    config_data["property_id"] = prop_id
    config_data["admin_password"] = password
    config_data["auto_start_server"] = auto_server
    config_data["run_on_boot"] = run_boot
    with open(CONFIG_FILE, "w") as f:
        json.dump(config_data, f)
        
    # Apply Windows Registry Changes
    set_run_on_boot(run_boot)

# ==========================================
# 3. WINDOWS REGISTRY LOGIC (SYSTEM BOOT)
# ==========================================
def set_run_on_boot(enable: bool):
    """Silently adds or removes the app from Windows Startup"""
    if sys.platform != "win32":
        return # Only supported on Windows

    import winreg
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    app_registry_name = "ZahiConnectHost"
    
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
        if enable:
            # Check if running as a compiled .exe or a .py script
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
                pass # Already removed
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

# ==========================================
# 5. FASTAPI & NGROK LIFESPAN
# ==========================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    global PUBLIC_URL
    token = config_data.get("ngrok_token")
    
    if token:
        ngrok.set_auth_token(token)
        try:
            http_tunnel = ngrok.connect(8000)
            PUBLIC_URL = http_tunnel.public_url
            logger.info(f"✅ TUNNEL LIVE AT: {PUBLIC_URL}")
            app_gui.update_status(PUBLIC_URL, "Online")
        except Exception as e:
            logger.error(f"❌ NGROK FAILED: {e}")
            app_gui.update_status(f"Ngrok Error: Check Token", "Error")
    else:
        app_gui.update_status("No Ngrok Token Found in Settings", "Warning")
        
    yield 
    ngrok.kill() 

app = FastAPI(lifespan=lifespan)

app.mount("/static_images", StaticFiles(directory=UPLOAD_DIR), name="static")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

# ==========================================
# 6. DATABASE HELPERS & MODELS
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

def get_db():
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def validate_name(name: str):
    if not re.match(r"^[a-zA-Z0-9_]+$", name):
        raise HTTPException(400, "Invalid name")
    return name

# ==========================================
# 7. API ENDPOINTS
# ==========================================
@app.get("/")
async def root(): return {"message": "Welcome to Zahi Connect API", "property_id": config_data.get("property_id")}

@app.post("/collections/{name}")
async def add_collection(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, doc TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP);")
        conn.commit()
        return {"status": "success"}
    finally: conn.close()

@app.get("/collections/{name}")
async def read_collection(name: str, limit: int = 100):
    table = validate_name(name)
    conn = get_db()
    try:
        if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone(): return []
        rows = conn.execute(f"SELECT id, doc FROM {table} LIMIT ?", (limit,)).fetchall()
        return [{**json.loads(row['doc']), "id": row['id']} for row in rows]
    finally: conn.close()

@app.delete("/collections/{name}")
async def delete_collection(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.commit()
        return {"status": "success"}
    finally: conn.close()

@app.post("/doc/{collection}")
async def add_document_auto(collection: str, data: dict = Body(...)):
    table = validate_name(collection)
    doc_id = str(uuid.uuid4()) 
    conn = get_db()
    try:
        conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, doc TEXT)")
        conn.execute(f"INSERT INTO {table} (id, doc) VALUES (?, ?)", (doc_id, json.dumps(data)))
        conn.commit()
        return {"status": "created", "id": doc_id}
    finally: conn.close()

@app.post("/doc/{collection}/{doc_id}")
async def add_document(collection: str, doc_id: str, data: dict = Body(...)):
    table = validate_name(collection)
    conn = get_db()
    try:
        conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, doc TEXT)")
        conn.execute(f"INSERT INTO {table} (id, doc) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET doc=excluded.doc", (doc_id, json.dumps(data)))
        conn.commit()
        return {"status": "success", "id": doc_id}
    finally: conn.close()

@app.get("/doc/{collection}/{doc_id}")
async def read_document(collection: str, doc_id: str):
    table = validate_name(collection)
    conn = get_db()
    try:
        row = conn.execute(f"SELECT doc FROM {table} WHERE id=?", (doc_id,)).fetchone()
        return json.loads(row['doc']) if row else None
    finally: conn.close()

@app.patch("/doc/{collection}/{doc_id}")
async def edit_document(collection: str, doc_id: str, data: dict = Body(...)):
    table = validate_name(collection)
    conn = get_db()
    try:
        row = conn.execute(f"SELECT doc FROM {table} WHERE id=?", (doc_id,)).fetchone()
        if not row: raise HTTPException(404, "Not found")
        current_data = json.loads(row['doc'])
        current_data.update(data)
        conn.execute(f"UPDATE {table} SET doc=? WHERE id=?", (json.dumps(current_data), doc_id))
        conn.commit()
        return {"status": "updated", "id": doc_id}
    finally: conn.close()

@app.delete("/doc/{collection}/{doc_id}")
async def delete_document(collection: str, doc_id: str):
    table = validate_name(collection)
    conn = get_db()
    try:
        conn.execute(f"DELETE FROM {table} WHERE id=?", (doc_id,))
        conn.commit()
        return {"status": "deleted"}
    finally: conn.close()

@app.post("/query/{collection}")
async def query_collection(collection: str, query: QueryRequest):
    table = validate_name(collection)
    conn = get_db()
    try:
        if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone(): return []
        sql, params, where_clauses = f"SELECT id, doc FROM {table}", [], []
        allowed_ops = {"==": "=", "=": "=", "!=": "!=", ">": ">", ">=": ">=", "<": "<", "<=": "<="}
        for f in query.filters:
            if op := allowed_ops.get(f.operator):
                where_clauses.append(f"json_extract(doc, '$.{f.field}') {op} ?")
                params.append(f.value)
        if where_clauses: sql += " WHERE " + " AND ".join(where_clauses)
        if query.sort_field: sql += f" ORDER BY json_extract(doc, '$.{query.sort_field}') {'DESC' if query.sort_direction.upper() == 'DESC' else 'ASC'}"
        sql += " LIMIT ?"
        params.append(query.limit)
        return [{**json.loads(row['doc']), "id": row['id']} for row in conn.execute(sql, params).fetchall()]
    except Exception as e: raise HTTPException(500, str(e))
    finally: conn.close()

@app.post("/images/upload")
async def upload_image(file: UploadFile = File(...)):
    img_id = str(uuid.uuid4())
    filename = f"{img_id}{os.path.splitext(file.filename)[1]}"
    file_path = os.path.join(UPLOAD_DIR, filename)
    with open(file_path, "wb") as buffer: buffer.write(await file.read())
    conn = get_db()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS images (id TEXT PRIMARY KEY, filename TEXT, path TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO images (id, filename, path) VALUES (?, ?, ?)", (img_id, filename, file_path))
        conn.commit()
        return {"status": "success", "id": img_id, "url": f"/images/{img_id}"}
    finally: conn.close()

@app.get("/images/{img_id}")
async def get_image(img_id: str):
    conn = get_db()
    try:
        row = conn.execute("SELECT path FROM images WHERE id = ?", (img_id,)).fetchone()
        if row and os.path.exists(row['path']): return FileResponse(row['path'])
        raise HTTPException(status_code=404, detail="Image not found")
    finally: conn.close()

# ==========================================
# 8. SERVER RUNNER THREAD
# ==========================================
def run_fastapi():
    config = uvicorn.Config(app, host="0.0.0.0", port=8000)
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None 
    server.run()

# ==========================================
# 9. DESKTOP GUI
# ==========================================
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

class AppGUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Zahi Connect - Local Host")
        self.geometry("550x480") # Slightly taller to fit new settings
        self.protocol("WM_DELETE_WINDOW", self.attempt_close)
        
        self.server_started = False

        self.tabview = ctk.CTkTabview(self)
        self.tabview.pack(padx=20, pady=20, fill="both", expand=True)
        self.tab_dashboard = self.tabview.add("Dashboard")
        self.tab_settings = self.tabview.add("Settings")

        self.build_dashboard()
        self.build_settings()
        
        # Check if we should auto-start the server right after the UI loads
        if config_data.get("auto_start_server"):
            # Wait 500ms so the window actually appears before freezing to start the server
            self.after(500, self.start_server)

    def build_dashboard(self):
        self.lbl_status = ctk.CTkLabel(self.tab_dashboard, text="🔴 Server Offline", font=("Helvetica", 18, "bold"), text_color="gray")
        self.lbl_status.pack(pady=(10, 20))

        self.lbl_lan = ctk.CTkLabel(self.tab_dashboard, text="Ethernet / Wi-Fi URL (For local computers):", font=("Helvetica", 12))
        self.lbl_lan.pack(anchor="w", padx=20)
        
        lan_frame = ctk.CTkFrame(self.tab_dashboard, fg_color="transparent")
        lan_frame.pack(fill="x", padx=20, pady=(0, 15))
        self.entry_lan = ctk.CTkEntry(lan_frame, state="normal")
        self.entry_lan.insert(0, LAN_URL)
        self.entry_lan.configure(state="readonly")
        self.entry_lan.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ctk.CTkButton(lan_frame, text="Copy", width=60, command=lambda: self.copy_to_clip(LAN_URL)).pack(side="right")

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

    def build_settings(self):
        # Text Inputs
        self.inp_token = ctk.CTkEntry(self.tab_settings, placeholder_text="Ngrok Auth Token", width=400)
        self.inp_token.insert(0, config_data.get("ngrok_token", ""))
        self.inp_token.pack(pady=(15, 10))

        self.inp_prop = ctk.CTkEntry(self.tab_settings, placeholder_text="Property ID (e.g., hotel_001)", width=400)
        self.inp_prop.insert(0, config_data.get("property_id", ""))
        self.inp_prop.pack(pady=10)

        self.inp_pass = ctk.CTkEntry(self.tab_settings, placeholder_text="Admin Close Password", show="*", width=400)
        self.inp_pass.insert(0, config_data.get("admin_password", ""))
        self.inp_pass.pack(pady=10)

        # Automation Switches
        switches_frame = ctk.CTkFrame(self.tab_settings, fg_color="transparent")
        switches_frame.pack(fill="x", padx=45, pady=10)
        
        self.switch_auto_server = ctk.CTkSwitch(switches_frame, text="Auto-start server when app opens")
        if config_data.get("auto_start_server"): self.switch_auto_server.select()
        self.switch_auto_server.pack(anchor="w", pady=5)

        self.switch_run_boot = ctk.CTkSwitch(switches_frame, text="Run app automatically when Windows starts")
        if config_data.get("run_on_boot"): self.switch_run_boot.select()
        self.switch_run_boot.pack(anchor="w", pady=5)

        ctk.CTkButton(self.tab_settings, text="💾 Save Settings", command=self.save_settings).pack(pady=15)

    def save_settings(self):
        save_config(
            self.inp_token.get(), 
            self.inp_prop.get(), 
            self.inp_pass.get(),
            bool(self.switch_auto_server.get()),
            bool(self.switch_run_boot.get())
        )
        messagebox.showinfo("Saved", "Settings saved successfully!")

    def copy_to_clip(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def start_server(self):
        if not self.server_started:
            self.server_started = True
            self.btn_start.configure(state="disabled", text="Server is Running")
            self.lbl_status.configure(text="🟡 Booting Up...", text_color="#f59e0b")
            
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
            self.lbl_status.configure(text="🔴 Error Starting Tunnel", text_color="#ef4444")

    def attempt_close(self):
        dialog = ctk.CTkInputDialog(text="Enter Admin Password to close:", title="Security")
        pwd = dialog.get_input()
        
        if pwd == config_data.get("admin_password"):
            ngrok.kill()
            os._exit(0)
        elif pwd is not None:
            messagebox.showerror("Denied", "Incorrect Password. Server is still running.")

if __name__ == "__main__":
    app_gui = AppGUI()
    app_gui.mainloop()