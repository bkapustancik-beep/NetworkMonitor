"""
scanner.py
Виявлення пристроїв у локальній мережі.
- Визначення своєї підмережі (з psutil або socket)
- Ping-sweep (швидкий, без залежностей)
- Опціональний ARP scan через scapy (MAC + hostname) - fallback якщо немає Npcap

Повертає список discovered: [{"ip": , "mac": , "hostname": , "rtt": }]
"""

import socket
import subprocess
import platform
import concurrent.futures
from typing import List, Dict, Optional
import ipaddress

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

try:
    from scapy.all import ARP, Ether, srp, conf
    HAS_SCAPY = True
except Exception:
    HAS_SCAPY = False

from .monitor import MonitorEngine  # reuse ping logic

def get_local_subnet() -> Optional[str]:
    """Повертає '192.168.1.0/24' або None. Пропускає link-local 169.254."""
    try:
        candidates = []
        if HAS_PSUTIL:
            for iface, addrs in psutil.net_if_addrs().items():
                for a in addrs:
                    if a.family == socket.AF_INET and not a.address.startswith("127."):
                        ip = a.address
                        if not ip.startswith("169.254"):
                            net = ipaddress.ip_network(f"{ip}/24", strict=False)
                            candidates.append(str(net))
        if candidates:
            return candidates[0]
        # fallback
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip.startswith("169.254"):
            return "192.168.1.0/24"  # sensible default for demo
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
        return str(net)
    except Exception:
        return "192.168.1.0/24"

def _arp_scan_scapy(network: str, timeout: int = 2) -> Dict[str, str]:
    """{ip: mac}"""
    if not HAS_SCAPY:
        return {}
    try:
        conf.verb = 0
        ans, _ = srp(Ether(dst="ff:ff:ff:ff:ff:ff")/ARP(pdst=network), timeout=timeout, retry=1)
        result = {}
        for _, r in ans:
            result[r.psrc] = r.hwsrc
        return result
    except Exception:
        return {}

def _arp_table_windows() -> Dict[str, str]:
    """Парсить arp -a на Windows"""
    try:
        raw = subprocess.check_output(["arp", "-a"], stderr=subprocess.STDOUT)
        out = raw.decode("cp866", errors="ignore")
        result = {}
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].count(".") == 3:
                ip = parts[0]
                mac = parts[1].replace("-", ":")
                result[ip] = mac
        return result
    except Exception:
        return {}

def scan_network(network: Optional[str] = None, max_workers: int = 40) -> List[Dict]:
    """
    Головна функція сканування.
    Повертає список хостів з полями ip, mac, hostname, rtt (якщо online).
    """
    if network is None:
        network = get_local_subnet() or "192.168.1.0/24"

    net = ipaddress.ip_network(network, strict=False)
    hosts = [str(h) for h in net.hosts()]

    # 1. ARP (найшвидший + MAC)
    arp_map = {}
    if HAS_SCAPY:
        arp_map = _arp_scan_scapy(str(net))
    if not arp_map and platform.system().lower().startswith("win"):
        arp_map = _arp_table_windows()

    # 2. Ping sweep (щоб знайти всіх хто відповідає, навіть без ARP)
    monitor = MonitorEngine()
    discovered = []

    def check(ip: str):
        status, rtt = monitor.ping_once(ip)
        if status == "online":
            mac = arp_map.get(ip, "")
            try:
                hostname = socket.getfqdn(ip) if ip else ""
            except:
                hostname = ""
            if hostname == ip:
                hostname = ""
            return {"ip": ip, "mac": mac, "hostname": hostname, "rtt": rtt}
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {ex.submit(check, ip): ip for ip in hosts}
        for fut in concurrent.futures.as_completed(futures):
            res = fut.result()
            if res:
                discovered.append(res)

    # Сортуємо за IP
    discovered.sort(key=lambda x: tuple(int(p) for p in x["ip"].split(".")))
    return discovered
