"""
utils.py
Допоміжні функції: отримання інформації про мережу, експорт, форматування.
"""

import socket
import subprocess
import platform
from typing import Dict, List, Optional
import csv
from datetime import datetime

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

def get_local_network_info() -> Dict:
    """Повертає структуровану інформацію про локальні інтерфейси, шлюз, DNS."""
    info = {
        "hostname": socket.gethostname(),
        "interfaces": [],
        "default_gateway": "",
        "dns_servers": [],
    }

    # Interfaces
    if HAS_PSUTIL:
        for name, addrs in psutil.net_if_addrs().items():
            iface = {"name": name, "ipv4": [], "ipv6": [], "mac": ""}
            for a in addrs:
                if a.family == socket.AF_INET:
                    iface["ipv4"].append({"ip": a.address, "netmask": a.netmask})
                elif a.family == socket.AF_INET6:
                    iface["ipv6"].append(a.address.split("%")[0])
                elif a.family == psutil.AF_LINK:
                    iface["mac"] = a.address
            if iface["ipv4"] or iface["mac"]:
                info["interfaces"].append(iface)
    else:
        # fallback Windows
        try:
            out = subprocess.check_output("ipconfig /all", text=True, encoding="cp866", errors="ignore")
            info["raw_ipconfig"] = out[:2000]
        except Exception:
            pass

    # Gateway & DNS (Windows)
    if platform.system().lower().startswith("win"):
        try:
            out = subprocess.check_output("ipconfig", text=True, encoding="cp866", errors="ignore")
            for line in out.splitlines():
                if "Шлюз" in line or "Default Gateway" in line:
                    parts = line.split(":")
                    if len(parts) > 1:
                        gw = parts[1].strip()
                        if gw and gw != "0.0.0.0":
                            info["default_gateway"] = gw
                if "DNS" in line and ":" in line:
                    d = line.split(":")[-1].strip()
                    if d and d not in info["dns_servers"]:
                        info["dns_servers"].append(d)
        except Exception:
            pass

    return info

def export_devices_csv(path: str, devices: List[Dict]) -> int:
    if not devices:
        return 0
    keys = ["id", "ip", "name", "mac", "device_type", "description", "status", "last_rtt", "last_seen"]
    rows = []
    for d in devices:
        rows.append({k: d.get(k, "") for k in keys})
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    return len(rows)

def format_rtt(rtt: Optional[float]) -> str:
    if rtt is None or rtt <= 0:
        return "—"
    return f"{rtt:.0f} мс"

def format_status(status: str) -> str:
    mapping = {
        "online": "● Доступний",
        "offline": "● Недоступний",
        "unknown": "● Невідомо"
    }
    return mapping.get(status, status)

def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
