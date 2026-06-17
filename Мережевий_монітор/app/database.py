"""
database.py
Модуль роботи з SQLite базою даних.
Таблиці:
- users: авторизація (ролі admin/user)
- devices: пристрої для моніторингу
- events: журнал подій (зміни статусу, дії)
- settings: ключ-значення для конфігурації (інтервал, таймаут тощо)

Використовується для практичної частини: опис структури БД, ER-діаграма (див. роботу).
"""

import sqlite3
import os
import hashlib
import secrets
from datetime import datetime
from typing import List, Dict, Optional, Any

DB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
DB_PATH = os.path.join(DB_DIR, "netmon.db")

def get_conn() -> sqlite3.Connection:
    os.makedirs(DB_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Ініціалізація схеми + початкові дані (seed)."""
    conn = get_conn()
    cur = conn.cursor()

    # Users
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',  -- 'admin' | 'user'
            created_at TEXT NOT NULL
        )
    """)

    # Devices
    cur.execute("""
        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ip TEXT NOT NULL,
            name TEXT NOT NULL,
            mac TEXT,
            device_type TEXT DEFAULT 'Інше',  -- PC, Router, Switch, Printer, Server, Інше
            description TEXT,
            added_at TEXT NOT NULL,
            last_seen TEXT,
            status TEXT DEFAULT 'unknown',    -- online | offline | unknown
            last_rtt REAL,
            monitor_enabled INTEGER DEFAULT 1
        )
    """)

    # Events log
    cur.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            device_id INTEGER,
            ip TEXT,
            name TEXT,
            event_type TEXT NOT NULL,   -- STATUS_UP, STATUS_DOWN, ADDED, REMOVED, SCANNED, MANUAL_PING, INFO
            details TEXT,
            rtt REAL,
            FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE SET NULL
        )
    """)

    # Settings (simple KV)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    conn.commit()

    # Seed default settings
    defaults = {
        "monitor_interval_sec": "30",
        "ping_timeout_ms": "1500",
        "max_concurrent_pings": "10",
        "theme": "dark",
        "data_retention_days": "30"
    }
    for k, v in defaults.items():
        cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
    conn.commit()

    # Seed admin user if none
    cur.execute("SELECT COUNT(*) FROM users")
    if cur.fetchone()[0] == 0:
        create_user("admin", "admin", "admin")  # default credentials - change after first run!
        log_event(None, "0.0.0.0", "SYSTEM", "INFO", "Створено користувача admin за замовчуванням (пароль: admin)")

    # Seed a few demo devices if empty (localhost + common)
    cur.execute("SELECT COUNT(*) FROM devices")
    if cur.fetchone()[0] == 0:
        now = datetime.now().isoformat(timespec="seconds")
        demo = [
            ("127.0.0.1", "Localhost", "", "PC", "Цей комп'ютер"),
            ("8.8.8.8", "Google DNS", "", "Server", "Тестовий публічний хост (ICMP)"),
            ("1.1.1.1", "Cloudflare DNS", "", "Server", "Швидкий DNS"),
            ("192.168.1.1", "Роутер (приклад)", "", "Router", "Типовий шлюз локальної мережі"),
        ]
        for ip, name, mac, dtype, desc in demo:
            cur.execute("""
                INSERT INTO devices (ip, name, mac, device_type, description, added_at, status, monitor_enabled)
                VALUES (?, ?, ?, ?, ?, ?, 'unknown', 1)
            """, (ip, name, mac, dtype, desc, now))
        conn.commit()
        log_event(None, "127.0.0.1", "Localhost", "ADDED", "Додано демонстраційні пристрої (редагуйте під свою мережу)")

    conn.close()

def hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    if salt is None:
        salt = secrets.token_hex(16)
    h = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return h, salt

def create_user(username: str, password: str, role: str = "user") -> int:
    conn = get_conn()
    cur = conn.cursor()
    ph, salt = hash_password(password)
    now = datetime.now().isoformat(timespec="seconds")
    cur.execute("""
        INSERT INTO users (username, password_hash, salt, role, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (username, ph, salt, role, now))
    uid = cur.lastrowid
    conn.commit()
    conn.close()
    return uid

def verify_user(username: str, password: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE username = ?", (username,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    ph, _ = hash_password(password, row["salt"])
    if ph == row["password_hash"]:
        return dict(row)
    return None

def get_all_users() -> List[Dict[str, Any]]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, username, role, created_at FROM users ORDER BY id")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows

def delete_user(user_id: int) -> bool:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM users WHERE id = ? AND username != 'admin'", (user_id,))
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    return ok

def change_password(user_id: int, new_password: str) -> bool:
    conn = get_conn()
    cur = conn.cursor()
    ph, salt = hash_password(new_password)
    cur.execute("UPDATE users SET password_hash=?, salt=? WHERE id=?", (ph, salt, user_id))
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    return ok

# --- Devices ---

def add_device(ip: str, name: str, mac: str = "", device_type: str = "Інше", description: str = "") -> int:
    conn = get_conn()
    cur = conn.cursor()
    now = datetime.now().isoformat(timespec="seconds")
    cur.execute("""
        INSERT INTO devices (ip, name, mac, device_type, description, added_at, status, monitor_enabled)
        VALUES (?, ?, ?, ?, ?, ?, 'unknown', 1)
    """, (ip, name, mac, device_type, description, now))
    did = cur.lastrowid
    conn.commit()
    conn.close()
    log_event(did, ip, name, "ADDED", f"Додано пристрій {name} ({ip})")
    return did

def update_device(did: int, **fields) -> bool:
    if not fields:
        return False
    conn = get_conn()
    cur = conn.cursor()
    sets = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [did]
    cur.execute(f"UPDATE devices SET {sets} WHERE id=?", vals)
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    return ok

def delete_device(did: int) -> bool:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT ip, name FROM devices WHERE id=?", (did,))
    row = cur.fetchone()
    cur.execute("DELETE FROM devices WHERE id=?", (did,))
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    if ok and row:
        log_event(None, row["ip"], row["name"], "REMOVED", f"Видалено пристрій {row['name']}")
    return ok

def get_all_devices() -> List[Dict[str, Any]]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM devices ORDER BY status='online' DESC, name")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows

def get_device(did: int) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM devices WHERE id=?", (did,))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None

def set_device_status(did: int, status: str, rtt: Optional[float] = None):
    conn = get_conn()
    cur = conn.cursor()
    now = datetime.now().isoformat(timespec="seconds")
    if rtt is not None:
        cur.execute("""
            UPDATE devices SET status=?, last_seen=?, last_rtt=? WHERE id=?
        """, (status, now, rtt, did))
    else:
        cur.execute("""
            UPDATE devices SET status=?, last_seen=? WHERE id=?
        """, (status, now, did))
    conn.commit()
    conn.close()

# --- Events ---

def log_event(device_id: Optional[int], ip: str, name: str, event_type: str, details: str = "", rtt: Optional[float] = None):
    conn = get_conn()
    cur = conn.cursor()
    ts = datetime.now().isoformat(timespec="seconds")
    cur.execute("""
        INSERT INTO events (ts, device_id, ip, name, event_type, details, rtt)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (ts, device_id, ip, name, event_type, details, rtt))
    conn.commit()
    conn.close()

def get_events(limit: int = 500, device_id: Optional[int] = None, event_type: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_conn()
    cur = conn.cursor()
    sql = "SELECT * FROM events WHERE 1=1"
    params = []
    if device_id is not None:
        sql += " AND device_id = ?"
        params.append(device_id)
    if event_type:
        sql += " AND event_type = ?"
        params.append(event_type)
    sql += " ORDER BY ts DESC LIMIT ?"
    params.append(limit)
    cur.execute(sql, params)
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows

def clear_old_events(days: int = 30):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        DELETE FROM events WHERE ts < datetime('now', ?)
    """, (f"-{days} days",))
    deleted = cur.rowcount
    conn.commit()
    conn.close()
    return deleted

def export_events_csv(path: str) -> int:
    import csv
    events = get_events(limit=10000)
    if not events:
        return 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=events[0].keys())
        w.writeheader()
        w.writerows(events)
    return len(events)

# --- Settings ---

def get_setting(key: str, default: Any = None) -> Any:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT value FROM settings WHERE key=?", (key,))
    row = cur.fetchone()
    conn.close()
    return row["value"] if row else default

def set_setting(key: str, value: str):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()

def get_all_settings() -> Dict[str, str]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT key, value FROM settings")
    res = {r["key"]: r["value"] for r in cur.fetchall()}
    conn.close()
    return res
