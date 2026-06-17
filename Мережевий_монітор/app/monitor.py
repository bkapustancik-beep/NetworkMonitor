"""
monitor.py
Фоновий моніторинг стану пристроїв.
- Окремий потік (threading)
- Періодичний ping всіх enabled пристроїв
- Оновлення БД + генерація подій при зміні статусу (UP/DOWN)
- Queue для неблокуючої передачі оновлень у UI (main thread)

Використовується ping3 (якщо є) + fallback на системний ping через subprocess (надійно на Windows).
"""

import threading
import time
import queue
import subprocess
import platform
from typing import Callable, Optional, Dict, List
from datetime import datetime
import logging

try:
    import ping3
    HAS_PING3 = True
except ImportError:
    HAS_PING3 = False

from .database import get_all_devices, set_device_status, log_event, get_setting

logger = logging.getLogger("netmon.monitor")

class MonitorEngine:
    def __init__(self, update_callback: Optional[Callable[[Dict], None]] = None):
        """
        update_callback: функція, яку викликаємо з main thread для оновлення UI.
        Викликається з after() після отримання з черги.
        """
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._queue: queue.Queue = queue.Queue()
        self.update_callback = update_callback
        self._last_status: Dict[int, str] = {}  # для детекту змін

        self.interval = int(get_setting("monitor_interval_sec", 30))
        self.timeout_ms = int(get_setting("ping_timeout_ms", 1500))

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="MonitorThread")
        self._thread.start()
        log_event(None, "", "MONITOR", "INFO", "Моніторинг запущено")

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=3)
        log_event(None, "", "MONITOR", "INFO", "Моніторинг зупинено")

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop_event.is_set())

    def update_config(self):
        """Перечитати налаштування з БД (викликається з UI при зміні)."""
        try:
            self.interval = int(get_setting("monitor_interval_sec", 30))
            self.timeout_ms = int(get_setting("ping_timeout_ms", 1500))
        except Exception:
            pass

    def _run(self):
        while not self._stop_event.is_set():
            try:
                self._ping_all()
            except Exception as e:
                logger.exception("Monitor loop error: %s", e)
            # sleep з можливістю швидкого зупину
            for _ in range(max(1, self.interval)):
                if self._stop_event.wait(1):
                    break

    def _ping_all(self):
        devices = [d for d in get_all_devices() if d.get("monitor_enabled")]
        if not devices:
            return

        for dev in devices:
            if self._stop_event.is_set():
                break
            status, rtt = self._ping_device(dev["ip"])
            prev = self._last_status.get(dev["id"], dev.get("status", "unknown"))
            changed = status != prev

            set_device_status(dev["id"], status, rtt)

            if changed:
                event_type = "STATUS_UP" if status == "online" else "STATUS_DOWN"
                details = f"Зміна статусу: {prev} → {status}" + (f", RTT={rtt:.1f}ms" if rtt else "")
                log_event(dev["id"], dev["ip"], dev["name"], event_type, details, rtt)
                self._last_status[dev["id"]] = status

            # Надіслати оновлення в UI
            self._queue.put({
                "type": "device_update",
                "device_id": dev["id"],
                "ip": dev["ip"],
                "name": dev["name"],
                "status": status,
                "rtt": rtt,
                "ts": datetime.now().isoformat(timespec="seconds")
            })

        # Після циклу - сигнал UI перечитати список
        self._queue.put({"type": "refresh_all"})

    def _ping_device(self, ip: str) -> tuple[str, Optional[float]]:
        """Повертає (status, rtt_ms or None)"""
        timeout_sec = max(0.5, self.timeout_ms / 1000.0)

        # 1. Спроба ping3 (чистий ICMP, точний RTT)
        if HAS_PING3:
            try:
                rtt = ping3.ping(ip, timeout=timeout_sec, unit="ms")
                if rtt is not None and rtt > 0:
                    return "online", round(rtt, 1)
            except Exception:
                pass  # fallback

        # 2. Fallback: системний ping (працює завжди, навіть без raw socket)
        try:
            if platform.system().lower().startswith("win"):
                cmd = ["ping", "-n", "1", "-w", str(self.timeout_ms), ip]
                # Windows часто cp866 / OEM для кирилиці в консолі
                proc = subprocess.run(cmd, capture_output=True, timeout=timeout_sec + 1.5)
                out = (proc.stdout or b"").decode("cp866", errors="ignore") + (proc.stderr or b"").decode("cp866", errors="ignore")
            else:
                cmd = ["ping", "-c", "1", "-W", str(int(timeout_sec)), ip]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec + 1.5)
                out = (proc.stdout or "") + (proc.stderr or "")
            if proc.returncode == 0:
                # Парсимо RTT (підтримка укр/англ Windows)
                rtt = self._parse_rtt(out)
                return "online", rtt
            else:
                return "offline", None
        except Exception:
            return "offline", None

    @staticmethod
    def _parse_rtt(output: str) -> Optional[float]:
        import re
        # time=12ms або час=12мс або time<1ms
        patterns = [
            r"time[=<]?\s*([0-9.]+)\s*ms",
            r"час[=<]?\s*([0-9.]+)\s*мс",
            r"TTL=.*time[=<]?\s*([0-9.]+)"
        ]
        for p in patterns:
            m = re.search(p, output, re.IGNORECASE)
            if m:
                try:
                    return round(float(m.group(1)), 1)
                except:
                    pass
        return None

    def drain_updates(self) -> List[Dict]:
        """Викликається з main thread (через after) щоб забрати всі накопичені оновлення."""
        updates = []
        while True:
            try:
                u = self._queue.get_nowait()
                updates.append(u)
            except queue.Empty:
                break
        return updates

    def ping_once(self, ip: str) -> tuple[str, Optional[float]]:
        """Для ручного ping з UI (синхронно)."""
        return self._ping_device(ip)
