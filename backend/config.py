import os
import sys
import json
import logging

logger = logging.getLogger("ZahiHost")

APP_NAME = "ZahiHost"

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
DB_FILE = os.path.join(APP_DIR, "zahihost.db")
CONFIG_FILE = os.path.join(APP_DIR, "config.json")

os.makedirs(UPLOAD_DIR, exist_ok=True)

DEFAULT_CONFIG = {
    "ngrok_token": "",
    "property_id": "my_property",
    "admin_password": "admin123",
    "auto_start_server": False,
    "run_on_boot": False,
    "jwt_secret": os.urandom(32).hex(),
    "port": 8000,
}

def load_config() -> dict:
    cfg = DEFAULT_CONFIG.copy()
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                cfg.update(json.load(f))
        except Exception as e:
            logger.error(f"Failed to load config: {e}")
    return cfg

def save_config(data: dict):
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(data, f, indent=2)
        set_run_on_boot(data.get("run_on_boot", False))
    except Exception as e:
        logger.error(f"Failed to save config: {e}")

def set_run_on_boot(enable: bool):
    if sys.platform != "win32":
        return
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        app_key = "ZahiHost"
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
        if enable:
            exec_path = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{sys.executable}" "{os.path.abspath(__file__)}"'
            winreg.SetValueEx(key, app_key, 0, winreg.REG_SZ, exec_path)
        else:
            try:
                winreg.DeleteValue(key, app_key)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
    except Exception as e:
        logger.error(f"Registry error: {e}")