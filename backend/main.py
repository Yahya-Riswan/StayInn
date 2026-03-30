"""
ZahiHost — Main GUI Entry Point
Anthropic-inspired dark interface with smooth loading animations.
"""
import os
import sys
import json
import socket
import threading
import logging
import time
import tkinter as tk
from tkinter import messagebox, ttk, font as tkfont

import customtkinter as ctk

import config as cfg_module
from config import load_config, save_config, APP_DIR, DB_FILE

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(os.path.join(APP_DIR, "zahihost.log")),
    ],
)
logger = logging.getLogger("ZahiHost")

# ── Theme constants ──────────────────────────────────────────────────────────
BG        = "#09090b"   # Deepest cool black
SURFACE   = "#121215"   # Sidebar (slightly lighter)
SURFACE2  = "#1a1a1f"   # Cards & panels
SURFACE3  = "#27272f"   # Inputs & sub-elements
BORDER    = "#363640"   # Subtle separators
ACCENT    = "#037ffc"   # Vibrant Blue (Primary)
ACCENT2   = "#3a9cff"   # Lighter Blue (Hover state)
SUCCESS   = "#10b981"   # Emerald
WARNING   = "#f59e0b"   # Amber
ERROR     = "#ef4444"   # Rose
TEXT      = "#ffffff"   # Pure white
TEXT2     = "#a1a1aa"   # Light gray
TEXT3     = "#71717a"   # Muted gray

FONT_TITLE  = ("SF Pro Display", 22, "bold")
FONT_H1     = ("SF Pro Display", 16, "bold")
FONT_H2     = ("SF Pro Display", 13, "bold")
FONT_BODY   = ("SF Pro Text",    12)
FONT_SMALL  = ("SF Pro Text",    10)
FONT_MONO   = ("SF Mono",        11)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# ── Helpers ──────────────────────────────────────────────────────────────────

def get_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# ── Reusable widgets ─────────────────────────────────────────────────────────

class Card(ctk.CTkFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(
            parent,
            fg_color=SURFACE2,
            corner_radius=12,
            border_width=1,
            border_color=BORDER,
            **kwargs,
        )

class SectionLabel(ctk.CTkLabel):
    def __init__(self, parent, text, **kwargs):
        super().__init__(
            parent,
            text=text.upper(),
            font=("SF Pro Text", 10, "bold"),
            text_color=TEXT3,
            **kwargs,
        )

class PillBadge(ctk.CTkLabel):
    def __init__(self, parent, text, color=SUCCESS, **kwargs):
        super().__init__(
            parent,
            text=f"  {text}  ",
            font=("SF Pro Text", 10, "bold"),
            text_color=color,
            fg_color=color + "22",
            corner_radius=20,
            **kwargs,
        )

class URLBar(ctk.CTkFrame):
    def __init__(self, parent, label_text, url="", **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        ctk.CTkLabel(self, text=label_text, font=FONT_SMALL, text_color=TEXT3, width=160, anchor="w").pack(side="left")
        self._var = tk.StringVar(value=url)
        self._entry = ctk.CTkEntry(
            self, textvariable=self._var, state="readonly",
            font=FONT_MONO, fg_color=SURFACE3, border_color=BORDER,
            text_color=TEXT2, height=32
        )
        self._entry.pack(side="left", fill="x", expand=True, padx=(8, 8))
        self._btn = ctk.CTkButton(self, text="Copy", width=60, height=32,
                                   fg_color=SURFACE3, hover_color=SURFACE,
                                   text_color=TEXT2, border_width=1, border_color=BORDER,
                                   font=FONT_SMALL, corner_radius=8,
                                   command=self._copy)
        self._btn.pack(side="right")

    def set(self, url: str):
        self._var.set(url)

    def get(self) -> str:
        return self._var.get()

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self._var.get())
        self._btn.configure(text="✓ Copied", text_color=SUCCESS)
        self.after(1500, lambda: self._btn.configure(text="Copy", text_color=TEXT2))


class LoadingSpinner(ctk.CTkCanvas):
    """Animated arc spinner."""
    def __init__(self, parent, size=32, color=ACCENT, **kwargs):
        super().__init__(parent, width=size, height=size, bg=BG, highlightthickness=0, **kwargs)
        self._size = size
        self._color = color
        self._angle = 0
        self._running = False
        self._arc = None

    def start(self):
        self._running = True
        self._tick()

    def stop(self):
        self._running = False
        self.delete("all")

    def _tick(self):
        if not self._running:
            return
        self.delete("all")
        pad = 4
        self.create_arc(
            pad, pad, self._size - pad, self._size - pad,
            start=self._angle, extent=280,
            outline=self._color, width=3, style="arc"
        )
        self._angle = (self._angle + 12) % 360
        self.after(30, self._tick)


# ── NoSQL Viewer ─────────────────────────────────────────────────────────────

class NoSQLViewer(ctk.CTkFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self._collection = None
        self._docs = []
        self._offset = 0
        self._limit = 50
        self._total = 0
        self._filter_field = tk.StringVar()
        self._filter_op = tk.StringVar(value="=")
        self._filter_val = tk.StringVar()
        self._build()

    def _build(self):
        # Top toolbar
        toolbar = ctk.CTkFrame(self, fg_color=SURFACE2, corner_radius=10, border_width=1, border_color=BORDER)
        toolbar.pack(fill="x", pady=(0, 10))
        toolbar.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(toolbar, text="Collection", font=FONT_SMALL, text_color=TEXT3).grid(row=0, column=0, padx=(14, 6), pady=10)
        self._coll_menu = ctk.CTkOptionMenu(toolbar, values=["—"], command=self._on_collection_select,
                                             fg_color=SURFACE3, button_color=SURFACE3, button_hover_color=BORDER,
                                             dropdown_fg_color=SURFACE2, text_color=TEXT, font=FONT_BODY,
                                             width=180)
        self._coll_menu.grid(row=0, column=1, padx=6, pady=10, sticky="w")

        ctk.CTkButton(toolbar, text="↻ Refresh", width=90, height=30,
                      fg_color=SURFACE3, hover_color=BORDER, text_color=TEXT2,
                      border_width=1, border_color=BORDER, font=FONT_SMALL, corner_radius=8,
                      command=self._load_docs).grid(row=0, column=2, padx=6, pady=10)

        ctk.CTkButton(toolbar, text="+ New Doc", width=90, height=30,
                      fg_color=ACCENT, hover_color=ACCENT2, text_color="#000",
                      font=FONT_SMALL, corner_radius=8,
                      command=self._new_doc).grid(row=0, column=3, padx=(0, 14), pady=10)

        # Filter row
        filter_row = ctk.CTkFrame(self, fg_color=SURFACE2, corner_radius=10, border_width=1, border_color=BORDER)
        filter_row.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(filter_row, text="Filter", font=FONT_SMALL, text_color=TEXT3).pack(side="left", padx=(14, 8))
        ctk.CTkEntry(filter_row, textvariable=self._filter_field, placeholder_text="field",
                     width=120, height=30, fg_color=SURFACE3, border_color=BORDER, text_color=TEXT, font=FONT_MONO).pack(side="left", padx=4)
        ctk.CTkOptionMenu(filter_row, variable=self._filter_op, values=["=", "!=", ">", ">=", "<", "<=", "LIKE"],
                          fg_color=SURFACE3, button_color=SURFACE3, dropdown_fg_color=SURFACE2,
                          text_color=TEXT, font=FONT_MONO, width=80).pack(side="left", padx=4)
        ctk.CTkEntry(filter_row, textvariable=self._filter_val, placeholder_text="value",
                     width=140, height=30, fg_color=SURFACE3, border_color=BORDER, text_color=TEXT, font=FONT_MONO).pack(side="left", padx=4)
        ctk.CTkButton(filter_row, text="Apply", width=70, height=30,
                      fg_color=SURFACE3, hover_color=BORDER, text_color=ACCENT, border_width=1, border_color=ACCENT,
                      font=FONT_SMALL, corner_radius=8, command=self._apply_filter).pack(side="left", padx=4)
        ctk.CTkButton(filter_row, text="Clear", width=60, height=30,
                      fg_color=SURFACE3, hover_color=BORDER, text_color=TEXT3, border_width=1, border_color=BORDER,
                      font=FONT_SMALL, corner_radius=8, command=self._clear_filter).pack(side="left", padx=4)
        self._lbl_count = ctk.CTkLabel(filter_row, text="", font=FONT_SMALL, text_color=TEXT3)
        self._lbl_count.pack(side="right", padx=14)

        # Treeview
        tree_frame = ctk.CTkFrame(self, fg_color=SURFACE2, corner_radius=10, border_width=1, border_color=BORDER)
        tree_frame.pack(fill="both", expand=True, pady=(0, 10))

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("ZahiTree.Treeview",
                        background=SURFACE2, foreground=TEXT, fieldbackground=SURFACE2,
                        borderwidth=0, font=("SF Pro Text", 11), rowheight=32)
        style.configure("ZahiTree.Treeview.Heading",
                        background=SURFACE3, foreground=TEXT2, borderwidth=0,
                        font=("SF Pro Text", 10, "bold"))
        style.map("ZahiTree.Treeview", background=[("selected", ACCENT)], foreground=[("selected", ACCENT2)])

        cols = ("id", "preview", "created_at")
        self._tree = ttk.Treeview(tree_frame, columns=cols, show="headings", style="ZahiTree.Treeview")
        self._tree.heading("id", text="ID")
        self._tree.heading("preview", text="Document Preview")
        self._tree.heading("created_at", text="Created At")
        self._tree.column("id", width=260, minwidth=180)
        self._tree.column("preview", width=500, minwidth=300)
        self._tree.column("created_at", width=160, minwidth=120)

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=vsb.set)
        self._tree.pack(side="left", fill="both", expand=True, padx=2, pady=2)
        vsb.pack(side="right", fill="y", pady=2)

        self._tree.bind("<Double-1>", self._on_double_click)
        self._tree.bind("<Button-3>", self._on_right_click)

        # Pagination
        pag = ctk.CTkFrame(self, fg_color="transparent")
        pag.pack(fill="x")
        ctk.CTkButton(pag, text="← Prev", width=80, height=28,
                      fg_color=SURFACE2, hover_color=BORDER, text_color=TEXT2,
                      border_width=1, border_color=BORDER, font=FONT_SMALL, corner_radius=8,
                      command=self._prev_page).pack(side="left", padx=(0, 8))
        self._lbl_page = ctk.CTkLabel(pag, text="Page 1", font=FONT_SMALL, text_color=TEXT3)
        self._lbl_page.pack(side="left")
        ctk.CTkButton(pag, text="Next →", width=80, height=28,
                      fg_color=SURFACE2, hover_color=BORDER, text_color=TEXT2,
                      border_width=1, border_color=BORDER, font=FONT_SMALL, corner_radius=8,
                      command=self._next_page).pack(side="left", padx=8)

        # Context menu
        self._ctx_menu = tk.Menu(self, tearoff=0, bg=SURFACE2, fg=TEXT, activebackground=ACCENT,
                                  activeforeground=TEXT, bd=0, font=("SF Pro Text", 11))
        self._ctx_menu.add_command(label="  ✏  Edit Document", command=self._edit_selected)
        self._ctx_menu.add_command(label="  👁  View Raw JSON", command=self._view_raw)
        self._ctx_menu.add_separator()
        self._ctx_menu.add_command(label="  🗑  Delete Document", command=self._delete_selected)

    def refresh_collections(self, collections):
        cols = collections if collections else ["—"]
        self._coll_menu.configure(values=cols)
        if cols and cols[0] != "—":
            self._coll_menu.set(cols[0])
            self._collection = cols[0]
            self._load_docs()

    def _on_collection_select(self, val):
        self._collection = val
        self._offset = 0
        self._load_docs()

    def _load_docs(self):
        if not self._collection or self._collection == "—":
            return
        try:
            import database as db
            filters = []
            if self._filter_field.get() and self._filter_val.get():
                filters = [{
                    "field": self._filter_field.get(),
                    "operator": self._filter_op.get(),
                    "value": self._filter_val.get()
                }]
            docs = db.query_collection(self._collection, filters, None, "ASC", self._limit, self._offset)
            self._total = db.count_collection(self._collection)
            self._docs = docs
            self._tree.delete(*self._tree.get_children())
            for doc in docs:
                preview = {k: v for k, v in doc.items() if not k.startswith("_") and k != "id"}
                preview_str = json.dumps(preview)
                if len(preview_str) > 120:
                    preview_str = preview_str[:117] + "..."
                self._tree.insert("", "end", iid=doc["id"], values=(doc["id"], preview_str, doc.get("_created_at", "")))
            page = self._offset // self._limit + 1
            pages = max(1, (self._total + self._limit - 1) // self._limit)
            self._lbl_page.configure(text=f"Page {page} / {pages}")
            self._lbl_count.configure(text=f"{self._total} documents")
        except Exception as e:
            logger.error(f"Load docs failed: {e}")

    def _apply_filter(self):
        self._offset = 0
        self._load_docs()

    def _clear_filter(self):
        self._filter_field.set("")
        self._filter_val.set("")
        self._offset = 0
        self._load_docs()

    def _prev_page(self):
        if self._offset >= self._limit:
            self._offset -= self._limit
            self._load_docs()

    def _next_page(self):
        if self._offset + self._limit < self._total:
            self._offset += self._limit
            self._load_docs()

    def _on_double_click(self, event):
        self._edit_selected()

    def _on_right_click(self, event):
        row = self._tree.identify_row(event.y)
        if row:
            self._tree.selection_set(row)
            self._ctx_menu.tk_popup(event.x_root, event.y_root)

    def _get_selected_doc(self):
        sel = self._tree.selection()
        if not sel:
            return None, None
        doc_id = sel[0]
        doc = next((d for d in self._docs if d["id"] == doc_id), None)
        return doc_id, doc

    def _edit_selected(self):
        doc_id, doc = self._get_selected_doc()
        if not doc:
            return
        DocEditDialog(self, doc_id, doc, self._collection, on_save=self._load_docs)

    def _view_raw(self):
        doc_id, doc = self._get_selected_doc()
        if not doc:
            return
        RawJsonDialog(self, doc_id, doc)

    def _delete_selected(self):
        doc_id, doc = self._get_selected_doc()
        if not doc:
            return
        if messagebox.askyesno("Delete Document", f"Delete document {doc_id[:8]}...?\nThis cannot be undone.", parent=self):
            import database as db
            db.delete_document(self._collection, doc_id)
            self._load_docs()

    def _new_doc(self):
        if not self._collection or self._collection == "—":
            messagebox.showwarning("No Collection", "Please select a collection first.")
            return
        DocEditDialog(self, None, {}, self._collection, on_save=self._load_docs)


class DocEditDialog(ctk.CTkToplevel):
    def __init__(self, parent, doc_id, doc, collection, on_save=None):
        super().__init__(parent)
        self._doc_id = doc_id
        self._collection = collection
        self._on_save = on_save
        self.title(f"{'Edit' if doc_id else 'New'} Document — {collection}")
        self.geometry("640x520")
        self.configure(fg_color=BG)
        self.grab_set()

        ctk.CTkLabel(self, text=f"{'Edit' if doc_id else 'New'} Document", font=FONT_H1, text_color=TEXT).pack(pady=(20, 4), padx=24, anchor="w")
        if doc_id:
            ctk.CTkLabel(self, text=f"ID: {doc_id}", font=FONT_SMALL, text_color=TEXT3).pack(padx=24, anchor="w")

        ctk.CTkLabel(self, text="JSON", font=FONT_SMALL, text_color=TEXT3).pack(padx=24, pady=(14, 4), anchor="w")
        self._text = ctk.CTkTextbox(self, fg_color=SURFACE2, border_color=BORDER, border_width=1,
                                     text_color=TEXT, font=FONT_MONO, corner_radius=10)
        self._text.pack(fill="both", expand=True, padx=24, pady=(0, 12))
        d = {k: v for k, v in doc.items() if not k.startswith("_") and k != "id"}
        self._text.insert("1.0", json.dumps(d, indent=2))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=24, pady=(0, 20))
        ctk.CTkButton(btn_row, text="Cancel", width=100, fg_color=SURFACE2, hover_color=BORDER,
                       text_color=TEXT2, border_width=1, border_color=BORDER, corner_radius=8,
                       command=self.destroy).pack(side="left")
        ctk.CTkButton(btn_row, text="Save", width=100, fg_color=ACCENT, hover_color=ACCENT2,
                       text_color="#000", font=("SF Pro Text", 12, "bold"), corner_radius=8,
                       command=self._save).pack(side="right")

    def _save(self):
        import database as db
        raw = self._text.get("1.0", "end").strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            messagebox.showerror("Invalid JSON", str(e), parent=self)
            return
        if self._doc_id:
            db.upsert_document(self._collection, self._doc_id, data)
        else:
            db.insert_document(self._collection, data)
        if self._on_save:
            self._on_save()
        self.destroy()


class RawJsonDialog(ctk.CTkToplevel):
    def __init__(self, parent, doc_id, doc):
        super().__init__(parent)
        self.title(f"Raw JSON — {doc_id[:16]}")
        self.geometry("600x480")
        self.configure(fg_color=BG)
        self.grab_set()
        ctk.CTkLabel(self, text="Raw JSON", font=FONT_H1, text_color=TEXT).pack(pady=(20, 4), padx=24, anchor="w")
        tb = ctk.CTkTextbox(self, fg_color=SURFACE2, border_color=BORDER, border_width=1,
                             text_color=TEXT, font=FONT_MONO, corner_radius=10)
        tb.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        tb.insert("1.0", json.dumps(doc, indent=2))
        tb.configure(state="disabled")


# ── Users & Permissions Panel ────────────────────────────────────────────────

class UsersPanel(ctk.CTkFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self._build()

    def _build(self):
        # Users list card
        users_card = Card(self)
        users_card.pack(fill="both", expand=True, pady=(0, 10))
        
        header = ctk.CTkFrame(users_card, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(14, 8))
        ctk.CTkLabel(header, text="Users", font=FONT_H2, text_color=TEXT).pack(side="left")
        ctk.CTkButton(header, text="+ Add User", width=90, height=28,
                      fg_color=ACCENT, hover_color=ACCENT2, text_color="#000",
                      font=FONT_SMALL, corner_radius=8, command=self._add_user).pack(side="right")

        style = ttk.Style()
        style.configure("Users.Treeview", background=SURFACE2, foreground=TEXT,
                        fieldbackground=SURFACE2, rowheight=30, font=("SF Pro Text", 11))
        style.configure("Users.Treeview.Heading", background=SURFACE3, foreground=TEXT2,
                        font=("SF Pro Text", 10, "bold"))
        style.map("Users.Treeview", background=[("selected", ACCENT)], foreground=[("selected", ACCENT2)])

        self._user_tree = ttk.Treeview(users_card, columns=("username", "role", "active", "created"), show="headings", style="Users.Treeview", height=8)
        for col, w in [("username", 160), ("role", 80), ("active", 70), ("created", 160)]:
            self._user_tree.heading(col, text=col.title())
            self._user_tree.column(col, width=w)
        self._user_tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._user_tree.bind("<Double-1>", lambda e: self._edit_user())

        btn_row = ctk.CTkFrame(users_card, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 12))
        for text, cmd in [("Edit", self._edit_user), ("Delete", self._delete_user), ("Change Password", self._change_pw)]:
            ctk.CTkButton(btn_row, text=text, width=110, height=28,
                          fg_color=SURFACE3, hover_color=BORDER, text_color=TEXT2,
                          border_width=1, border_color=BORDER, font=FONT_SMALL, corner_radius=8,
                          command=cmd).pack(side="left", padx=(0, 8))

        # Permissions card
        perm_card = Card(self)
        perm_card.pack(fill="both", expand=True)
        
        ph = ctk.CTkFrame(perm_card, fg_color="transparent")
        ph.pack(fill="x", padx=16, pady=(14, 8))
        ctk.CTkLabel(ph, text="Permissions", font=FONT_H2, text_color=TEXT).pack(side="left")
        ctk.CTkButton(ph, text="+ Grant", width=80, height=28,
                      fg_color=ACCENT, hover_color=ACCENT2, text_color="#000",
                      font=FONT_SMALL, corner_radius=8, command=self._grant_perm).pack(side="right")

        self._perm_tree = ttk.Treeview(perm_card, columns=("user", "collection", "read", "write", "delete"), show="headings", style="Users.Treeview", height=6)
        for col, w in [("user", 140), ("collection", 160), ("read", 60), ("write", 60), ("delete", 60)]:
            self._perm_tree.heading(col, text=col.title())
            self._perm_tree.column(col, width=w)
        self._perm_tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        ctk.CTkButton(perm_card, text="Revoke Selected", width=130, height=28,
                      fg_color=SURFACE3, hover_color=ERROR, text_color=ERROR,
                      border_width=1, border_color=ERROR, font=FONT_SMALL, corner_radius=8,
                      command=self._revoke_perm).pack(anchor="w", padx=16, pady=(0, 12))

        self.refresh()

    def refresh(self):
        import auth
        self._user_tree.delete(*self._user_tree.get_children())
        for u in auth.list_users():
            active = "✓ Active" if u["is_active"] else "✗ Inactive"
            self._user_tree.insert("", "end", iid=u["id"], values=(u["username"], u["role"], active, u["created_at"][:16]))

        self._perm_tree.delete(*self._perm_tree.get_children())
        for p in auth.get_all_permissions():
            r = "✓" if p["can_read"] else "✗"
            w = "✓" if p["can_write"] else "✗"
            d = "✓" if p["can_delete"] else "✗"
            self._perm_tree.insert("", "end", iid=p["id"], values=(p["username"], p["collection"], r, w, d))

    def _get_selected_user(self):
        sel = self._user_tree.selection()
        return sel[0] if sel else None

    def _add_user(self):
        UserDialog(self, on_save=self.refresh)

    def _edit_user(self):
        uid = self._get_selected_user()
        if not uid:
            return
        import auth
        users = auth.list_users()
        user = next((u for u in users if u["id"] == uid), None)
        if user:
            UserDialog(self, user=user, on_save=self.refresh)

    def _delete_user(self):
        uid = self._get_selected_user()
        if not uid:
            return
        if messagebox.askyesno("Delete User", "Delete this user? This will also remove all their permissions.", parent=self):
            import auth
            auth.delete_user(uid)
            self.refresh()

    def _change_pw(self):
        uid = self._get_selected_user()
        if not uid:
            return
        dialog = ctk.CTkInputDialog(text="New password:", title="Change Password")
        pw = dialog.get_input()
        if pw:
            import auth
            auth.change_password(uid, pw)
            messagebox.showinfo("Success", "Password changed.")

    def _grant_perm(self):
        uid = self._get_selected_user()
        PermissionDialog(self, user_id=uid, on_save=self.refresh)

    def _revoke_perm(self):
        sel = self._perm_tree.selection()
        if not sel:
            return
        if messagebox.askyesno("Revoke Permission", "Remove this permission?", parent=self):
            import auth
            auth.delete_permission(sel[0])
            self.refresh()


class UserDialog(ctk.CTkToplevel):
    def __init__(self, parent, user=None, on_save=None):
        super().__init__(parent)
        self._user = user
        self._on_save = on_save
        is_edit = user is not None
        self.title("Edit User" if is_edit else "Add User")
        self.geometry("400x360")
        self.configure(fg_color=BG)
        self.grab_set()

        ctk.CTkLabel(self, text=("Edit User" if is_edit else "Add User"), font=FONT_H1, text_color=TEXT).pack(pady=(20, 16), padx=24, anchor="w")

        self._username = ctk.CTkEntry(self, placeholder_text="Username", fg_color=SURFACE2, border_color=BORDER, text_color=TEXT)
        self._username.pack(fill="x", padx=24, pady=(0, 10))
        if is_edit:
            self._username.insert(0, user["username"])
            self._username.configure(state="disabled")

        if not is_edit:
            self._password = ctk.CTkEntry(self, placeholder_text="Password", show="*", fg_color=SURFACE2, border_color=BORDER, text_color=TEXT)
            self._password.pack(fill="x", padx=24, pady=(0, 10))

        ctk.CTkLabel(self, text="Role", font=FONT_SMALL, text_color=TEXT3).pack(padx=24, anchor="w")
        self._role = ctk.CTkOptionMenu(self, values=["user", "admin"],
                                        fg_color=SURFACE2, button_color=SURFACE2, dropdown_fg_color=SURFACE2,
                                        text_color=TEXT)
        self._role.pack(fill="x", padx=24, pady=(4, 10))
        if is_edit:
            self._role.set(user["role"])

        if is_edit:
            self._active = ctk.CTkSwitch(self, text="Active", font=FONT_BODY, text_color=TEXT2)
            if user.get("is_active"):
                self._active.select()
            self._active.pack(padx=24, pady=(0, 10), anchor="w")

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=24, pady=(8, 20))
        ctk.CTkButton(btn_row, text="Cancel", width=90, fg_color=SURFACE2, hover_color=BORDER,
                       text_color=TEXT2, border_width=1, border_color=BORDER, corner_radius=8,
                       command=self.destroy).pack(side="left")
        ctk.CTkButton(btn_row, text="Save", width=90, fg_color=ACCENT, hover_color=ACCENT2,
                       text_color="#000", font=("SF Pro Text", 12, "bold"), corner_radius=8,
                       command=self._save).pack(side="right")

    def _save(self):
        import auth
        if self._user:
            updates = {"role": self._role.get(), "is_active": int(self._active.get())}
            auth.update_user(self._user["id"], updates)
        else:
            uname = self._username.get().strip()
            pw = self._password.get()
            if not uname or not pw:
                messagebox.showerror("Error", "Username and password required.", parent=self)
                return
            try:
                auth.create_user(uname, pw, self._role.get())
            except Exception as e:
                messagebox.showerror("Error", str(e), parent=self)
                return
        if self._on_save:
            self._on_save()
        self.destroy()


class PermissionDialog(ctk.CTkToplevel):
    def __init__(self, parent, user_id=None, on_save=None):
        super().__init__(parent)
        self._on_save = on_save
        self.title("Grant Permission")
        self.geometry("400x380")
        self.configure(fg_color=BG)
        self.grab_set()

        import auth, database as db
        users = auth.list_users()
        collections = db.list_collections()

        ctk.CTkLabel(self, text="Grant Permission", font=FONT_H1, text_color=TEXT).pack(pady=(20, 16), padx=24, anchor="w")

        ctk.CTkLabel(self, text="User", font=FONT_SMALL, text_color=TEXT3).pack(padx=24, anchor="w")
        user_names = [u["username"] for u in users]
        self._users = users
        self._user_menu = ctk.CTkOptionMenu(self, values=user_names or ["—"],
                                             fg_color=SURFACE2, button_color=SURFACE2, dropdown_fg_color=SURFACE2, text_color=TEXT)
        self._user_menu.pack(fill="x", padx=24, pady=(4, 10))
        if user_id:
            user = next((u for u in users if u["id"] == user_id), None)
            if user:
                self._user_menu.set(user["username"])

        ctk.CTkLabel(self, text="Collection (* = all)", font=FONT_SMALL, text_color=TEXT3).pack(padx=24, anchor="w")
        self._coll = ctk.CTkEntry(self, placeholder_text="collection_name or *",
                                   fg_color=SURFACE2, border_color=BORDER, text_color=TEXT)
        self._coll.pack(fill="x", padx=24, pady=(4, 10))
        if collections:
            self._coll.insert(0, collections[0])

        sw_row = ctk.CTkFrame(self, fg_color="transparent")
        sw_row.pack(fill="x", padx=24, pady=(0, 14))
        self._read = ctk.CTkSwitch(sw_row, text="Read", font=FONT_BODY, text_color=TEXT2)
        self._read.select()
        self._read.pack(side="left", padx=(0, 20))
        self._write = ctk.CTkSwitch(sw_row, text="Write", font=FONT_BODY, text_color=TEXT2)
        self._write.pack(side="left", padx=(0, 20))
        self._delete = ctk.CTkSwitch(sw_row, text="Delete", font=FONT_BODY, text_color=TEXT2)
        self._delete.pack(side="left")

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=24, pady=(0, 20))
        ctk.CTkButton(btn_row, text="Cancel", width=90, fg_color=SURFACE2, hover_color=BORDER,
                       text_color=TEXT2, border_width=1, border_color=BORDER, corner_radius=8,
                       command=self.destroy).pack(side="left")
        ctk.CTkButton(btn_row, text="Grant", width=90, fg_color=ACCENT, hover_color=ACCENT2,
                       text_color="#000", font=("SF Pro Text", 12, "bold"), corner_radius=8,
                       command=self._save).pack(side="right")

    def _save(self):
        import auth
        uname = self._user_menu.get()
        user = next((u for u in self._users if u["username"] == uname), None)
        if not user:
            return
        coll = self._coll.get().strip()
        if not coll:
            messagebox.showerror("Error", "Collection name required.", parent=self)
            return
        auth.set_permission(user["id"], coll, bool(self._read.get()), bool(self._write.get()), bool(self._delete.get()))
        if self._on_save:
            self._on_save()
        self.destroy()


# ── API Keys Panel ────────────────────────────────────────────────────────────

class ApiKeysPanel(ctk.CTkFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self._build()

    def _build(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(header, text="API Keys", font=FONT_H1, text_color=TEXT).pack(side="left")
        ctk.CTkButton(header, text="+ Generate Key", width=120, height=30,
                      fg_color=ACCENT, hover_color=ACCENT2, text_color="#000",
                      font=FONT_SMALL, corner_radius=8, command=self._create_key).pack(side="right")

        card = Card(self)
        card.pack(fill="both", expand=True)

        style = ttk.Style()
        style.configure("Keys.Treeview", background=SURFACE2, foreground=TEXT,
                        fieldbackground=SURFACE2, rowheight=30, font=("SF Pro Text", 11))
        style.configure("Keys.Treeview.Heading", background=SURFACE3, foreground=TEXT2,
                        font=("SF Pro Text", 10, "bold"))
        style.map("Keys.Treeview", background=[("selected", ACCENT)], foreground=[("selected", ACCENT2)])

        self._tree = ttk.Treeview(card, columns=("name", "user", "scopes", "active", "created", "last_used"),
                                   show="headings", style="Keys.Treeview")
        for col, w in [("name", 140), ("user", 100), ("scopes", 120), ("active", 70), ("created", 140), ("last_used", 140)]:
            self._tree.heading(col, text=col.replace("_", " ").title())
            self._tree.column(col, width=w)
        self._tree.pack(fill="both", expand=True, padx=8, pady=8)

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkButton(btn_row, text="Revoke Selected", width=120, height=28,
                      fg_color=SURFACE3, hover_color=ERROR, text_color=ERROR,
                      border_width=1, border_color=ERROR, font=FONT_SMALL, corner_radius=8,
                      command=self._revoke).pack(side="left")
        ctk.CTkButton(btn_row, text="↻ Refresh", width=90, height=28,
                      fg_color=SURFACE3, hover_color=BORDER, text_color=TEXT2,
                      border_width=1, border_color=BORDER, font=FONT_SMALL, corner_radius=8,
                      command=self.refresh).pack(side="left", padx=8)

        self.refresh()

    def refresh(self):
        import auth
        self._tree.delete(*self._tree.get_children())
        for k in auth.list_api_keys():
            active = "✓ Active" if k["is_active"] else "✗ Revoked"
            scopes = ", ".join(k.get("scopes", []))
            last = (k.get("last_used") or "Never")[:16]
            self._tree.insert("", "end", iid=k["id"], values=(k["name"], k.get("username") or "—", scopes, active, k["created_at"][:16], last))

    def _create_key(self):
        ApiKeyDialog(self, on_save=self.refresh)

    def _revoke(self):
        sel = self._tree.selection()
        if not sel:
            return
        if messagebox.askyesno("Revoke Key", "Revoke this API key? It will stop working immediately.", parent=self):
            import auth
            auth.revoke_api_key(sel[0])
            self.refresh()


class ApiKeyDialog(ctk.CTkToplevel):
    def __init__(self, parent, on_save=None):
        super().__init__(parent)
        self._on_save = on_save
        self.title("Generate API Key")
        self.geometry("420x360")
        self.configure(fg_color=BG)
        self.grab_set()

        import auth
        users = auth.list_users()
        self._users = users

        ctk.CTkLabel(self, text="Generate API Key", font=FONT_H1, text_color=TEXT).pack(pady=(20, 16), padx=24, anchor="w")

        ctk.CTkLabel(self, text="Key Name", font=FONT_SMALL, text_color=TEXT3).pack(padx=24, anchor="w")
        self._name = ctk.CTkEntry(self, placeholder_text="e.g. Mobile App Key", fg_color=SURFACE2, border_color=BORDER, text_color=TEXT)
        self._name.pack(fill="x", padx=24, pady=(4, 10))

        ctk.CTkLabel(self, text="Assign to User (optional)", font=FONT_SMALL, text_color=TEXT3).pack(padx=24, anchor="w")
        user_names = ["— No User —"] + [u["username"] for u in users]
        self._user_menu = ctk.CTkOptionMenu(self, values=user_names, fg_color=SURFACE2, button_color=SURFACE2, dropdown_fg_color=SURFACE2, text_color=TEXT)
        self._user_menu.pack(fill="x", padx=24, pady=(4, 10))

        ctk.CTkLabel(self, text="Scopes", font=FONT_SMALL, text_color=TEXT3).pack(padx=24, anchor="w")
        sw_row = ctk.CTkFrame(self, fg_color="transparent")
        sw_row.pack(fill="x", padx=24, pady=(4, 14))
        self._scope_read = ctk.CTkSwitch(sw_row, text="read", font=FONT_BODY, text_color=TEXT2)
        self._scope_read.select()
        self._scope_read.pack(side="left", padx=(0, 20))
        self._scope_write = ctk.CTkSwitch(sw_row, text="write", font=FONT_BODY, text_color=TEXT2)
        self._scope_write.pack(side="left", padx=(0, 20))
        self._scope_delete = ctk.CTkSwitch(sw_row, text="delete", font=FONT_BODY, text_color=TEXT2)
        self._scope_delete.pack(side="left")

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=24, pady=(0, 20))
        ctk.CTkButton(btn_row, text="Cancel", width=90, fg_color=SURFACE2, hover_color=BORDER,
                       text_color=TEXT2, border_width=1, border_color=BORDER, corner_radius=8,
                       command=self.destroy).pack(side="left")
        ctk.CTkButton(btn_row, text="Generate", width=100, fg_color=ACCENT, hover_color=ACCENT2,
                       text_color="#000", font=("SF Pro Text", 12, "bold"), corner_radius=8,
                       command=self._create).pack(side="right")

    def _create(self):
        import auth
        name = self._name.get().strip()
        if not name:
            messagebox.showerror("Error", "Name required.", parent=self)
            return
        uname = self._user_menu.get()
        user_id = None
        if uname != "— No User —":
            user = next((u for u in self._users if u["username"] == uname), None)
            if user:
                user_id = user["id"]
        scopes = []
        if self._scope_read.get():
            scopes.append("read")
        if self._scope_write.get():
            scopes.append("write")
        if self._scope_delete.get():
            scopes.append("delete")

        result = auth.create_api_key(name, user_id, scopes)
        if self._on_save:
            self._on_save()
        self.destroy()
        # Show key to user (only time it's shown)
        ShowKeyDialog(self.master, result["key"])


class ShowKeyDialog(ctk.CTkToplevel):
    def __init__(self, parent, key: str):
        super().__init__(parent)
        self.title("🔑 Your New API Key")
        self.geometry("520x260")
        self.configure(fg_color=BG)
        self.grab_set()

        ctk.CTkLabel(self, text="API Key Generated", font=FONT_H1, text_color=TEXT).pack(pady=(20, 4), padx=24, anchor="w")
        ctk.CTkLabel(self, text="Copy this key now — it will not be shown again.", font=FONT_SMALL, text_color=WARNING).pack(padx=24, anchor="w")

        key_frame = ctk.CTkFrame(self, fg_color=SURFACE2, corner_radius=10, border_width=1, border_color=ACCENT)
        key_frame.pack(fill="x", padx=24, pady=14)
        ctk.CTkLabel(key_frame, text=key, font=FONT_MONO, text_color=ACCENT2, wraplength=440).pack(padx=14, pady=14)

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=24, pady=(0, 20))
        ctk.CTkButton(btn_row, text="📋 Copy Key", width=110, fg_color=SURFACE2, hover_color=BORDER,
                       text_color=ACCENT2, border_width=1, border_color=ACCENT, corner_radius=8,
                       command=lambda: (self.clipboard_clear(), self.clipboard_append(key))).pack(side="left")
        ctk.CTkButton(btn_row, text="Done", width=80, fg_color=ACCENT, hover_color=ACCENT2,
                       text_color="#000", font=("SF Pro Text", 12, "bold"), corner_radius=8,
                       command=self.destroy).pack(side="right")


# ── Settings Panel ────────────────────────────────────────────────────────────

class SettingsPanel(ctk.CTkScrollableFrame):
    def __init__(self, parent, app_ref, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self._app = app_ref
        self._cfg = load_config()
        self._build()

    def _build(self):
        def section(title):
            ctk.CTkLabel(self, text=title.upper(), font=("SF Pro Text", 10, "bold"), text_color=TEXT3).pack(anchor="w", padx=2, pady=(18, 6))

        section("Connection")
        card1 = Card(self)
        card1.pack(fill="x", pady=(0, 4))

        self._ngrok = self._field(card1, "Ngrok Auth Token", self._cfg.get("ngrok_token", ""), show="*")
        self._prop = self._field(card1, "Property ID", self._cfg.get("property_id", ""))
        self._port = self._field(card1, "Port", str(self._cfg.get("port", 8000)))

        section("Security")
        card2 = Card(self)
        card2.pack(fill="x", pady=(0, 4))
        self._adminpw = self._field(card2, "Admin Close Password", self._cfg.get("admin_password", ""), show="*")

        section("Automation")
        card3 = Card(self)
        card3.pack(fill="x", pady=(0, 4))

        self._auto_server = ctk.CTkSwitch(card3, text="Auto-start server when app opens",
                                           font=FONT_BODY, text_color=TEXT2,
                                           button_color=ACCENT, button_hover_color=ACCENT2, progress_color=ACCENT)
        if self._cfg.get("auto_start_server"):
            self._auto_server.select()
        self._auto_server.pack(anchor="w", padx=16, pady=(14, 6))

        self._run_boot = ctk.CTkSwitch(card3, text="Launch app on Windows startup",
                                        font=FONT_BODY, text_color=TEXT2,
                                        button_color=ACCENT, button_hover_color=ACCENT2, progress_color=ACCENT)
        if self._cfg.get("run_on_boot"):
            self._run_boot.select()
        self._run_boot.pack(anchor="w", padx=16, pady=(0, 14))

        ctk.CTkButton(self, text="💾  Save Settings", height=40,
                      fg_color=ACCENT, hover_color=ACCENT2, text_color="#000",
                      font=("SF Pro Text", 13, "bold"), corner_radius=10,
                      command=self._save).pack(fill="x", pady=(14, 0))

        section("Data")
        card4 = Card(self)
        card4.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(card4, text=f"Database: {DB_FILE}", font=FONT_SMALL, text_color=TEXT3, wraplength=480, justify="left").pack(padx=16, pady=(12, 4), anchor="w")
        ctk.CTkLabel(card4, text=f"Data dir:  {APP_DIR}", font=FONT_SMALL, text_color=TEXT3, wraplength=480, justify="left").pack(padx=16, pady=(0, 12), anchor="w")
        ctk.CTkButton(card4, text="Open Data Folder", width=140, height=28,
                      fg_color=SURFACE3, hover_color=BORDER, text_color=TEXT2,
                      border_width=1, border_color=BORDER, font=FONT_SMALL, corner_radius=8,
                      command=lambda: os.startfile(APP_DIR) if sys.platform == "win32" else os.system(f"open {APP_DIR}")).pack(anchor="w", padx=16, pady=(0, 12))

    def _field(self, parent, label, value="", show=None):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(10, 0))
        ctk.CTkLabel(row, text=label, font=FONT_SMALL, text_color=TEXT3, width=180, anchor="w").pack(side="left")
        kw = {"show": show} if show else {}
        entry = ctk.CTkEntry(row, fg_color=SURFACE3, border_color=BORDER, text_color=TEXT, font=FONT_BODY, **kw)
        entry.insert(0, value)
        entry.pack(side="left", fill="x", expand=True, pady=0)
        return entry

    def _save(self):
        self._cfg["ngrok_token"] = self._ngrok.get()
        self._cfg["property_id"] = self._prop.get()
        self._cfg["admin_password"] = self._adminpw.get()
        self._cfg["auto_start_server"] = bool(self._auto_server.get())
        self._cfg["run_on_boot"] = bool(self._run_boot.get())
        try:
            self._cfg["port"] = int(self._port.get())
        except ValueError:
            pass
        save_config(self._cfg)
        messagebox.showinfo("Saved", "Settings saved. Restart the server to apply connection changes.")


# ── Dashboard Panel ───────────────────────────────────────────────────────────

class DashboardPanel(ctk.CTkFrame):
    def __init__(self, parent, app_ref, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self._app = app_ref
        self._build()

    def _build(self):
        # Status hero
        hero = ctk.CTkFrame(self, fg_color=SURFACE2, corner_radius=16, border_width=1, border_color=BORDER)
        hero.pack(fill="x", pady=(0, 14))

        hero_inner = ctk.CTkFrame(hero, fg_color="transparent")
        hero_inner.pack(fill="x", padx=24, pady=20)

        left = ctk.CTkFrame(hero_inner, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(left, text="ZahiHost", font=("SF Pro Display", 26, "bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(left, text="Local NoSQL Database Server", font=FONT_BODY, text_color=TEXT3).pack(anchor="w", pady=(2, 0))

        self._lbl_status = ctk.CTkLabel(left, text="● Server Offline", font=FONT_H2, text_color=TEXT3)
        self._lbl_status.pack(anchor="w", pady=(12, 0))

        right = ctk.CTkFrame(hero_inner, fg_color="transparent")
        right.pack(side="right")

        self._spinner = LoadingSpinner(right, size=40, color=ACCENT)
        self._spinner.pack()

        self._btn_start = ctk.CTkButton(
            self, text="▶  Start Server", height=44,
            fg_color=SUCCESS, hover_color="#059669",
            text_color="#fff", font=("SF Pro Display", 14, "bold"),
            corner_radius=12, command=self._app.start_server
        )
        self._btn_start.pack(fill="x", pady=(0, 14))

        # URL bars
        urls_card = Card(self)
        urls_card.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(urls_card, text="Access URLs", font=FONT_H2, text_color=TEXT).pack(anchor="w", padx=16, pady=(14, 8))

        ip = get_lan_ip()
        cfg = load_config()
        port = cfg.get("port", 8000)

        self._url_lan = URLBar(urls_card, "LAN / Wi-Fi", f"http://{ip}:{port}")
        self._url_lan.pack(fill="x", padx=16, pady=(0, 8))

        self._url_public = URLBar(urls_card, "Public (Ngrok)", "Waiting for server…")
        self._url_public.pack(fill="x", padx=16, pady=(0, 14))

        # Quick stats
        self._stats_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._stats_frame.pack(fill="x")
        self._stats_frame.grid_columnconfigure((0, 1, 2), weight=1)

        self._stat_coll = self._stat_card("0", "Collections")
        self._stat_coll.grid(row=0, column=0, padx=(0, 6), sticky="ew")
        self._stat_docs = self._stat_card("0", "Total Docs")
        self._stat_docs.grid(row=0, column=1, padx=(0, 6), sticky="ew")
        self._stat_imgs = self._stat_card("0", "Images")
        self._stat_imgs.grid(row=0, column=2, sticky="ew")

    def _stat_card(self, value, label):
        card = Card(self._stats_frame)
        ctk.CTkLabel(card, text=value, font=("SF Pro Display", 28, "bold"), text_color=ACCENT2).pack(pady=(14, 2))
        ctk.CTkLabel(card, text=label, font=FONT_SMALL, text_color=TEXT3).pack(pady=(0, 14))
        return card

    def update_status(self, url: str, state: str):
        self._url_public.set(url)
        if state == "Online":
            self._lbl_status.configure(text="● Server Online", text_color=SUCCESS)
            self._spinner.stop()
        elif state == "Warning":
            self._lbl_status.configure(text="● LAN Only — No Ngrok", text_color=WARNING)
            self._spinner.stop()
        else:
            self._lbl_status.configure(text="● Tunnel Error", text_color=ERROR)
            self._spinner.stop()

    def set_starting(self):
        self._lbl_status.configure(text="● Starting…", text_color=WARNING)
        self._btn_start.configure(state="disabled", text="Server is Running", fg_color=SURFACE3, text_color=TEXT3)
        self._spinner.start()

    def refresh_stats(self):
        try:
            import database as db
            colls = db.list_collections()
            total_docs = sum(db.count_collection(c) for c in colls)
            images = db.list_images(limit=9999)
            # Update stat labels
            for widget in self._stat_coll.winfo_children():
                if isinstance(widget, ctk.CTkLabel) and widget.cget("font") == ("SF Pro Display", 28, "bold"):
                    widget.configure(text=str(len(colls)))
            for widget in self._stat_docs.winfo_children():
                if isinstance(widget, ctk.CTkLabel) and widget.cget("font") == ("SF Pro Display", 28, "bold"):
                    widget.configure(text=str(total_docs))
            for widget in self._stat_imgs.winfo_children():
                if isinstance(widget, ctk.CTkLabel) and widget.cget("font") == ("SF Pro Display", 28, "bold"):
                    widget.configure(text=str(len(images)))
        except Exception:
            pass


# ── Main Application Window ──────────────────────────────────────────────────

class ZahiHostApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("ZahiHost")
        self.geometry("960x680")
        self.minsize(820, 580)
        self.configure(fg_color=BG)
        self.protocol("WM_DELETE_WINDOW", self._attempt_close)
        self._server_started = False

        self._build_layout()
        self._init_db_async()

        if load_config().get("auto_start_server"):
            self.after(800, self.start_server)
        
        # Periodic stats refresh
        self._schedule_stats()

    def _build_layout(self):
        # Sidebar
        self._sidebar = ctk.CTkFrame(self, fg_color=SURFACE, width=200, corner_radius=0)
        self._sidebar.pack(side="left", fill="y")
        self._sidebar.pack_propagate(False)

        # Logo area
        logo_frame = ctk.CTkFrame(self._sidebar, fg_color="transparent")
        logo_frame.pack(fill="x", padx=18, pady=(20, 6))
        ctk.CTkLabel(logo_frame, text="⬡", font=("SF Pro Display", 28), text_color=ACCENT).pack(side="left")
        ctk.CTkLabel(logo_frame, text="ZahiHost", font=("SF Pro Display", 18, "bold"), text_color=TEXT).pack(side="left", padx=(8, 0))

        ctk.CTkLabel(self._sidebar, text="v2.0", font=FONT_SMALL, text_color=TEXT3).pack(anchor="w", padx=20, pady=(0, 20))

        # Nav buttons
        self._nav_btns = {}
        nav_items = [
            ("dashboard", "⊞  Dashboard"),
            ("database",  "⬡  Database"),
            ("users",     "◉  Users"),
            ("apikeys",   "⚿  API Keys"),
            ("settings",  "⚙  Settings"),
        ]
        for key, label in nav_items:
            btn = ctk.CTkButton(
                self._sidebar, text=label, anchor="w",
                height=38, corner_radius=8,
                fg_color="transparent", hover_color=SURFACE2,
                text_color=TEXT3, font=FONT_BODY,
                command=lambda k=key: self._switch_tab(k),
            )
            btn.pack(fill="x", padx=10, pady=2)
            self._nav_btns[key] = btn

        # Bottom status indicator
        self._sidebar_status = ctk.CTkLabel(self._sidebar, text="● Offline", font=FONT_SMALL, text_color=TEXT3)
        self._sidebar_status.pack(side="bottom", padx=20, pady=20, anchor="w")

        # Content area
        self._content = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self._content.pack(side="left", fill="both", expand=True)

        # Build all panels
        self._panels = {}
        self._panels["dashboard"] = DashboardPanel(self._content, app_ref=self)
        self._panels["database"]  = NoSQLViewer(self._content)
        self._panels["users"]     = UsersPanel(self._content)
        self._panels["apikeys"]   = ApiKeysPanel(self._content)
        self._panels["settings"]  = SettingsPanel(self._content, app_ref=self)

        for panel in self._panels.values():
            panel.pack_forget()

        self._switch_tab("dashboard")

    def _switch_tab(self, key: str):
        for k, btn in self._nav_btns.items():
            if k == key:
                btn.configure(fg_color=SURFACE2, text_color=ACCENT2)
            else:
                btn.configure(fg_color="transparent", text_color=TEXT3)

        for k, panel in self._panels.items():
            if k == key:
                panel.pack(fill="both", expand=True, padx=24, pady=20)
            else:
                panel.pack_forget()

        if key == "database":
            import database as db
            self._panels["database"].refresh_collections(db.list_collections())
        elif key == "users":
            self._panels["users"].refresh()
        elif key == "apikeys":
            self._panels["apikeys"].refresh()

    def _init_db_async(self):
        def _init():
            import database as db
            db.init_db()
            import auth
            auth.ensure_admin_exists()
        threading.Thread(target=_init, daemon=True).start()

    def start_server(self):
        if self._server_started:
            return
        self._server_started = True
        self._panels["dashboard"].set_starting()
        self._sidebar_status.configure(text="● Starting…", text_color=WARNING)

        from server import set_status_callback, run_server
        set_status_callback(self._on_server_status)

        cfg = load_config()
        threading.Thread(target=run_server, args=(cfg.get("port", 8000),), daemon=True).start()

    def _on_server_status(self, url: str, state: str):
        self.after(0, lambda: self._panels["dashboard"].update_status(url, state))
        if state == "Online":
            self.after(0, lambda: self._sidebar_status.configure(text="● Online", text_color=SUCCESS))
        elif state == "Warning":
            self.after(0, lambda: self._sidebar_status.configure(text="● LAN Only", text_color=WARNING))
        else:
            self.after(0, lambda: self._sidebar_status.configure(text="● Error", text_color=ERROR))

    def _schedule_stats(self):
        self._panels["dashboard"].refresh_stats()
        self.after(10_000, self._schedule_stats)

    def _attempt_close(self):
        dialog = ctk.CTkInputDialog(text="Enter admin password to quit:", title="🔒 ZahiHost")
        pwd = dialog.get_input()
        if pwd is None:
            return  # Cancelled
        cfg = load_config()
        if pwd == cfg.get("admin_password"):
            try:
                from pyngrok import ngrok
                ngrok.kill()
            except Exception:
                pass
            os._exit(0)
        else:
            messagebox.showerror("Access Denied", "Incorrect password.")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = ZahiHostApp()
    app.mainloop()