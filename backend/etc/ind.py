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
from tkinter import messagebox, filedialog
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Body, File, UploadFile
from fastapi.staticfiles import StaticFiles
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
logger = logging.getLogger("StayyInn_Host")

APP_NAME = "StayyInn"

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

config_data = {
    "ngrok_token": "",
    "property_id": "hotel_001",
    "admin_password": "admin",
    "auto_start_server": False,
    "run_on_boot": False,
    "custom_data_dir": ""  
}

if os.path.exists(CONFIG_FILE):
    try:
        with open(CONFIG_FILE, "r") as f:
            config_data.update(json.load(f))
    except Exception as e:
        logger.error(f"Failed to load config: {e}")

DATA_DIR = config_data.get("custom_data_dir", "").strip()
if not DATA_DIR or not os.path.exists(DATA_DIR):
    DATA_DIR = BASE_APP_DIR  

UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
DB_FILE = os.path.join(DATA_DIR, "ZahiHost.db")

try:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
except Exception as e:
    logger.error(f"Failed to create data directories: {e}")

def save_config(token, prop_id, password, auto_server, run_boot, custom_dir):
    config_data["ngrok_token"] = token
    config_data["property_id"] = prop_id
    config_data["admin_password"] = password
    config_data["auto_start_server"] = auto_server
    config_data["run_on_boot"] = run_boot
    config_data["custom_data_dir"] = custom_dir
    
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(config_data, f, indent=4)
        set_run_on_boot(run_boot) 
        return True
    except Exception as e:
        logger.error(f"Failed to save config: {e}")
        return False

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

app.mount("/static_images", StaticFiles(directory=UPLOAD_DIR), name="static")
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

def get_db():
    try:
        conn = sqlite3.connect(DB_FILE, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception as e:
        logger.error(f"Database Connection Error: {e}")
        raise HTTPException(500, f"Database access failed: {e}")

def validate_name(name: str):
    if not re.match(r"^[a-zA-Z0-9_]+$", name):
        raise HTTPException(400, "Invalid characters in collection name.")
    return name

def validate_field(name: str):
    if not re.match(r"^[a-zA-Z0-9_.]+$", name):
        raise HTTPException(400, "Invalid characters in field name.")
    return name

def create_table_if_missing(conn, table_name: str):
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            id TEXT PRIMARY KEY, 
            doc TEXT, 
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)

# ==========================================
# 7. API ENDPOINTS 
# ==========================================
@app.get("/")
async def root(): 
    return {"message": "Welcome to Zahi Connect API", "property_id": config_data.get("property_id")}

@app.post("/collections/{name}")
async def add_collection(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        create_table_if_missing(conn, table)
        conn.commit()
        return {"status": "success"}
    except Exception as e:
        logger.error(f"API Error (add_collection): {e}")
        raise HTTPException(500, f"Error creating collection: {e}")
    finally: conn.close()

@app.get("/collections/{name}")
async def read_collection(name: str, limit: int = 100):
    table = validate_name(name)
    conn = get_db()
    try:
        if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone(): 
            return []
        rows = conn.execute(f"SELECT id, doc FROM {table} LIMIT ?", (limit,)).fetchall()
        
        result = []
        for row in rows:
            try:
                parsed_doc = json.loads(row['doc'])
                parsed_doc["id"] = row['id']
                result.append(parsed_doc)
            except json.JSONDecodeError:
                continue 
        return result
    except Exception as e:
        logger.error(f"API Error (read_collection): {e}")
        raise HTTPException(500, f"Error reading collection: {e}")
    finally: conn.close()

@app.delete("/collections/{name}")
async def delete_collection(name: str):
    table = validate_name(name)
    conn = get_db()
    try:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.commit()
        return {"status": "success"}
    except Exception as e:
        logger.error(f"API Error (delete_collection): {e}")
        raise HTTPException(500, f"Error deleting collection: {e}")
    finally: conn.close()

@app.post("/doc/{collection}")
async def add_document_auto(collection: str, data: dict = Body(...)):
    table = validate_name(collection)
    doc_id = str(uuid.uuid4()) 
    conn = get_db()
    try:
        create_table_if_missing(conn, table)
        conn.execute(f"INSERT INTO {table} (id, doc) VALUES (?, ?)", (doc_id, json.dumps(data)))
        conn.commit()
        return {"status": "created", "id": doc_id}
    except Exception as e:
        logger.error(f"API Error (add_document_auto): {e}")
        raise HTTPException(500, f"Error adding document: {e}")
    finally: conn.close()

@app.post("/doc/{collection}/{doc_id}")
async def add_document(collection: str, doc_id: str, data: dict = Body(...)):
    table = validate_name(collection)
    conn = get_db()
    try:
        create_table_if_missing(conn, table)
        conn.execute(f"INSERT INTO {table} (id, doc) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET doc=excluded.doc, updated_at=CURRENT_TIMESTAMP", (doc_id, json.dumps(data)))
        conn.commit()
        return {"status": "success", "id": doc_id}
    except Exception as e:
        logger.error(f"API Error (add_document): {e}")
        raise HTTPException(500, f"Error saving document: {e}")
    finally: conn.close()

@app.get("/doc/{collection}/{doc_id}")
async def read_document(collection: str, doc_id: str):
    table = validate_name(collection)
    conn = get_db()
    try:
        row = conn.execute(f"SELECT doc FROM {table} WHERE id=?", (doc_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Document not found")
        return json.loads(row['doc'])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (read_document): {e}")
        raise HTTPException(500, f"Error reading document: {e}")
    finally: conn.close()

@app.patch("/doc/{collection}/{doc_id}")
async def edit_document(collection: str, doc_id: str, data: dict = Body(...)):
    table = validate_name(collection)
    conn = get_db()
    try:
        row = conn.execute(f"SELECT doc FROM {table} WHERE id=?", (doc_id,)).fetchone()
        if not row: raise HTTPException(404, "Document not found")
        
        current_data = json.loads(row['doc'])
        current_data.update(data)
        conn.execute(f"UPDATE {table} SET doc=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (json.dumps(current_data), doc_id))
        conn.commit()
        return {"status": "updated", "id": doc_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"API Error (edit_document): {e}")
        raise HTTPException(500, f"Error updating document: {e}")
    finally: conn.close()

@app.delete("/doc/{collection}/{doc_id}")
async def delete_document(collection: str, doc_id: str):
    table = validate_name(collection)
    conn = get_db()
    try:
        conn.execute(f"DELETE FROM {table} WHERE id=?", (doc_id,))
        conn.commit()
        return {"status": "deleted"}
    except Exception as e:
        logger.error(f"API Error (delete_document): {e}")
        raise HTTPException(500, f"Error deleting document: {e}")
    finally: conn.close()

@app.post("/query/{collection}")
async def query_collection(collection: str, query: QueryRequest):
    table = validate_name(collection)
    conn = get_db()
    try:
        if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone(): 
            return []
            
        sql, params, where_clauses = f"SELECT id, doc FROM {table}", [], []
        allowed_ops = {"==": "=", "=": "=", "!=": "!=", ">": ">", ">=": ">=", "<": "<", "<=": "<="}
        
        for f in query.filters:
            safe_field = validate_field(f.field)
            if op := allowed_ops.get(f.operator):
                where_clauses.append(f"json_extract(doc, '$.{safe_field}') {op} ?")
                params.append(f.value)
                
        if where_clauses: 
            sql += " WHERE " + " AND ".join(where_clauses)
            
        if query.sort_field: 
            safe_sort = validate_field(query.sort_field)
            direction = 'DESC' if query.sort_direction.upper() == 'DESC' else 'ASC'
            sql += f" ORDER BY json_extract(doc, '$.{safe_sort}') {direction}"
            
        sql += " LIMIT ?"
        params.append(query.limit)
        
        rows = conn.execute(sql, params).fetchall()
        return [{**json.loads(row['doc']), "id": row['id']} for row in rows]
    except Exception as e: 
        logger.error(f"API Error (query_collection): {e}")
        raise HTTPException(500, f"Query execution failed: {e}")
    finally: conn.close()

@app.post("/images/upload")
async def upload_image(file: UploadFile = File(...)):
    try:
        img_id = str(uuid.uuid4())
        ext = os.path.splitext(file.filename)[1] or ".png"
        filename = f"{img_id}{ext}"
        file_path = os.path.join(UPLOAD_DIR, filename)
        
        with open(file_path, "wb") as buffer: 
            buffer.write(await file.read())
            
        conn = get_db()
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS images (id TEXT PRIMARY KEY, filename TEXT, path TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)")
            conn.execute("INSERT INTO images (id, filename, path) VALUES (?, ?, ?)", (img_id, filename, file_path))
            conn.commit()
            return {"status": "success", "id": img_id, "url": f"/images/{img_id}"}
        finally: conn.close()
    except Exception as e:
        logger.error(f"API Error (upload_image): {e}")
        raise HTTPException(500, f"Failed to upload image: {e}")

@app.get("/images/{img_id}")
async def get_image(img_id: str):
    conn = get_db()
    try:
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
    try:
        # log_config=None forces Uvicorn to use our root logger instead of overriding it
        config = uvicorn.Config(app, host="0.0.0.0", port=8000, log_config=None)
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None 
        server.run()
    except Exception as e:
        logger.error(f"Failed to start Uvicorn server: {e}")
        if 'app_gui' in globals():
            app_gui.after(0, app_gui.update_status, "Failed to start local server", "Error")

# ==========================================
# 9. DESKTOP GUI
# ==========================================
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

class AppGUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Zahi Connect - Local Host")
        self.geometry("650x600") # Made slightly larger to accommodate logs comfortably
        self.protocol("WM_DELETE_WINDOW", self.attempt_close)
        
        self.server_started = False

        self.tabview = ctk.CTkTabview(self)
        self.tabview.pack(padx=20, pady=20, fill="both", expand=True)
        
        self.tab_dashboard = self.tabview.add("Dashboard")
        self.tab_settings = self.tabview.add("Settings")
        self.tab_logs = self.tabview.add("Logs") # New Logs Tab

        self.build_dashboard()
        self.build_settings()
        self.build_logs()
        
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