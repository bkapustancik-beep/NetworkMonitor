"""
main_window.py
Головне вікно програми з сучасним дизайном (sidebar + content area).
Використовує перемикання фреймів для сторінок: Dashboard, Devices, Scanner, Events, NetInfo, Settings.
"""

import customtkinter as ctk
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import threading
from datetime import datetime
from typing import Optional, Dict

from ..database import (
    init_db, get_all_devices, add_device, update_device, delete_device,
    get_events, clear_old_events, export_events_csv, get_all_settings, set_setting,
    log_event, get_device
)
from ..auth import is_admin, get_users, remove_user, update_user_password
from ..monitor import MonitorEngine
from ..scanner import scan_network, get_local_subnet
from ..utils import get_local_network_info, export_devices_csv as export_dev_csv, format_rtt, format_status, now_str

# --- Color palette (modern dark) ---
ACCENT = "#2563eb"
BG = "#0f172a"
CARD = "#1e2937"
SUCCESS = "#22c55e"
DANGER = "#ef4444"
WARNING = "#eab308"
TEXT = "#e2e8f0"

class MainWindow(ctk.CTk):
    def __init__(self, user: Dict):
        super().__init__()
        self.user = user
        self.monitor: Optional[MonitorEngine] = None
        self.current_page = None
        self._frames: Dict[str, ctk.CTkFrame] = {}
        self._scanning = False
        self._device_cards = []
        self._ui_ready = False   # becomes True only after deferred startup settles

        # Create settings variables early but with explicit master=self to avoid
        # "Too early to create variable" when _create_settings_page runs during build.
        self.interval_var = ctk.IntVar(master=self, value=30)
        self.timeout_var = ctk.IntVar(master=self, value=1500)

        self.title("NetMon — Моніторинг локальної мережі")
        self.geometry("1280x780")
        self.minsize(1100, 680)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self._style_treeviews()
        self._build_layout()

        # IMPORTANT: Do NOT call show_page, _refresh_*, _init_monitor or schedule after() here.
        # CustomTkinter + Tk root initialization is not complete yet.
        # Everything that touches widgets / fonts / StringVar / after callbacks
        # must be deferred until the window is mapped and the event loop has run.
        self.after(120, self._deferred_startup)

    def _deferred_startup(self):
        """Called via after() after the CTk root is fully ready.
        This prevents "Too early to use font / create variable / no default root" errors.
        """
        try:
            self._init_monitor()

            # Show the first page with a tiny extra delay to be absolutely sure the root is ready
            self.after(30, lambda: self.show_page("dashboard"))

            # Start background monitor after UI is visible
            if self.monitor:
                self.monitor.update_config()
                # Do not auto-start monitor on launch (user can click the button)
                # self.monitor.start()
                self._update_monitor_status_label()

            # First real data refresh (graph + stats) after the page is packed
            self.after(150, self._refresh_dashboard)

            # DO NOT pre-populate devices here anymore — it was causing "too early" font errors.
            # Devices will be populated safely when the user actually clicks the tab.

            # Start the safe polling loops
            self.after(800, self._poll_monitor_updates)
            self.after(8000, self._auto_refresh)

            # Mark UI as fully ready — only after this we allow heavy widget creation like device cards
            self._ui_ready = True

        except Exception as e:
            print("Deferred startup error:", e)

    def _build_layout(self):
        # Top bar
        top = ctk.CTkFrame(self, height=56, corner_radius=0, fg_color=BG)
        top.pack(fill="x", side="top")
        top.pack_propagate(False)

        ctk.CTkLabel(top, text="🌐  NetMon", font=ctk.CTkFont(size=18, weight="bold")).pack(side="left", padx=16)
        ctk.CTkLabel(top, text="Програмний засіб моніторингу стану ЛКМ", text_color="gray60").pack(side="left", padx=8)

        # User info + logout
        user_box = ctk.CTkFrame(top, fg_color="transparent")
        user_box.pack(side="right", padx=12)
        ctk.CTkLabel(user_box, text=f"{self.user['username']} ({self.user['role']})", text_color="gray70").pack(side="left", padx=8)
        ctk.CTkButton(user_box, text="Вийти", width=80, fg_color="#334155", hover_color="#475569",
                      command=self._logout).pack(side="left")

        # Main split: sidebar | content
        main = ctk.CTkFrame(self, fg_color=BG)
        main.pack(fill="both", expand=True)

        # Sidebar
        self.sidebar = ctk.CTkFrame(main, width=220, corner_radius=0, fg_color=CARD)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        nav_items = [
            ("📊  Головна", "dashboard"),
            ("🖥️  Пристрої", "devices"),
            ("🔍  Сканування", "scanner"),
            ("📜  Журнал подій", "events"),
            ("🌐  Параметри мережі", "netinfo"),
            ("⚙️  Налаштування", "settings"),
        ]

        ctk.CTkLabel(self.sidebar, text="НАВІГАЦІЯ", text_color="gray50", font=ctk.CTkFont(size=11)).pack(pady=(16, 8), padx=16, anchor="w")

        for label, key in nav_items:
            btn = ctk.CTkButton(self.sidebar, text=label, anchor="w", height=42,
                                fg_color="transparent", text_color=TEXT,
                                hover_color="#334155", command=lambda k=key: self.show_page(k))
            btn.pack(fill="x", padx=8, pady=2)
            setattr(self, f"nav_{key}", btn)

        # Status bar at bottom of sidebar
        self.status_label = ctk.CTkLabel(self.sidebar, text="● Моніторинг: вимкнено", text_color="gray60", font=ctk.CTkFont(size=11))
        self.status_label.pack(side="bottom", pady=12)

        # Content container
        self.content = ctk.CTkFrame(main, fg_color=BG, corner_radius=0)
        self.content.pack(side="right", fill="both", expand=True)

        # Build all pages (lazy show/hide)
        self._create_dashboard()
        self._create_devices_page()
        self._create_scanner_page()
        self._create_events_page()
        self._create_netinfo_page()
        self._create_settings_page()

    # ---------- Pages ----------

    def _create_dashboard(self):
        f = ctk.CTkFrame(self.content, fg_color=BG)
        self._frames["dashboard"] = f

        # Header
        hdr = ctk.CTkFrame(f, fg_color="transparent")
        hdr.pack(fill="x", padx=20, pady=(16, 8))
        ctk.CTkLabel(hdr, text="Головна панель", font=ctk.CTkFont(size=22, weight="bold")).pack(side="left")
        self.dash_monitor_btn = ctk.CTkButton(hdr, text="▶ Запустити моніторинг", width=180, command=self._toggle_monitor)
        self.dash_monitor_btn.pack(side="right")

        # Stats cards
        cards = ctk.CTkFrame(f, fg_color="transparent")
        cards.pack(fill="x", padx=20, pady=8)

        self.card_total = self._make_stat_card(cards, "Всього пристроїв", "0")
        self.card_online = self._make_stat_card(cards, "Доступні", "0", SUCCESS)
        self.card_offline = self._make_stat_card(cards, "Недоступні", "0", DANGER)
        self.card_avg = self._make_stat_card(cards, "Середній RTT", "—")

        # Quick actions + recent events
        body = ctk.CTkFrame(f, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=20, pady=8)

        left = ctk.CTkFrame(body, fg_color=CARD, corner_radius=12)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))

        ctk.CTkLabel(left, text="Швидкі дії", font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=16, pady=10)
        ctk.CTkButton(left, text="Сканувати локальну мережу", command=lambda: self.show_page("scanner")).pack(fill="x", padx=16, pady=4)
        ctk.CTkButton(left, text="Ping всіх пристроїв", command=self._manual_ping_all).pack(fill="x", padx=16, pady=4)
        ctk.CTkButton(left, text="Оновити дані", command=self._refresh_dashboard).pack(fill="x", padx=16, pady=4)

        # Recent events list
        right = ctk.CTkFrame(body, fg_color=CARD, corner_radius=12)
        right.pack(side="right", fill="both", expand=True)

        ctk.CTkLabel(right, text="Останні події", font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=16, pady=10)
        self.recent_tree = ttk.Treeview(right, columns=("ts", "name", "type"), show="headings", height=8)
        self.recent_tree.heading("ts", text="Час")
        self.recent_tree.heading("name", text="Пристрій")
        self.recent_tree.heading("type", text="Подія")
        self.recent_tree.column("ts", width=140)
        self.recent_tree.column("name", width=160)
        self.recent_tree.column("type", width=120)
        self.recent_tree.pack(fill="both", expand=True, padx=12, pady=8)

        # Chart placeholder (matplotlib)
        chart_frame = ctk.CTkFrame(f, fg_color=CARD, corner_radius=12, height=220)
        chart_frame.pack(fill="x", padx=20, pady=8)
        ctk.CTkLabel(chart_frame, text="Статистика статусів (оновлюється)", font=ctk.CTkFont(size=13)).pack(anchor="w", padx=12, pady=6)

        try:
            import matplotlib.pyplot as plt
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            self._fig = plt.Figure(figsize=(6, 2.2), facecolor="#1e2937")
            self._ax = self._fig.add_subplot(111)
            self._ax.set_facecolor("#1e2937")
            self.canvas = FigureCanvasTkAgg(self._fig, master=chart_frame)
            self.canvas.get_tk_widget().pack(fill="x", padx=10, pady=4)
            self._has_chart = True
            # no loading label when success
        except Exception:
            self._has_chart = False
            self.chart_label = ctk.CTkLabel(chart_frame, text="Встановіть matplotlib для діаграм (або перезапустіть)")
            self.chart_label.pack(pady=20)

    def _make_stat_card(self, parent, title: str, value: str, color=TEXT):
        c = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=10, width=200, height=90)
        c.pack(side="left", padx=8)
        c.pack_propagate(False)
        ctk.CTkLabel(c, text=title, text_color="gray60", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=14, pady=(10, 0))
        val = ctk.CTkLabel(c, text=value, font=ctk.CTkFont(size=28, weight="bold"), text_color=color)
        val.pack(anchor="w", padx=14, pady=(0, 10))
        return val

    def _create_devices_page(self):
        f = ctk.CTkFrame(self.content, fg_color=BG)
        self._frames["devices"] = f

        hdr = ctk.CTkFrame(f, fg_color="transparent")
        hdr.pack(fill="x", padx=20, pady=12)
        ctk.CTkLabel(hdr, text="Пристрої мережі", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")

        btns = ctk.CTkFrame(hdr, fg_color="transparent")
        btns.pack(side="right")
        ctk.CTkButton(btns, text="+ Додати", width=110, command=self._add_device_dialog).pack(side="left", padx=4)
        ctk.CTkButton(btns, text="Ping вибрані", width=120, 
                      command=lambda: self.after(10, self._ping_selected) if getattr(self, 'current_page', None) == "devices" else None
                     ).pack(side="left", padx=4)
        ctk.CTkButton(btns, text="Видалити", fg_color=DANGER, hover_color="#b91c1c", width=90, command=self._delete_selected).pack(side="left", padx=4)
        ctk.CTkButton(btns, text="⟳ Оновити", width=90, fg_color="#475569", 
                      command=lambda: self.after(10, self._refresh_devices) if getattr(self, 'current_page', None) == "devices" else None
                     ).pack(side="left", padx=4)

        # Search
        search_frame = ctk.CTkFrame(f, fg_color="transparent")
        search_frame.pack(fill="x", padx=20)
        self.dev_search = ctk.CTkEntry(search_frame, placeholder_text="Пошук за назвою або IP...", width=300)
        self.dev_search.pack(side="left")
        self.dev_search.bind("<KeyRelease>", lambda e: self._refresh_devices())

        # Devices as modern cards in scrollable
        self.dev_scroll = ctk.CTkScrollableFrame(f, fg_color="transparent", label_text="")
        self.dev_scroll.pack(fill="both", expand=True, padx=16, pady=8)

        # Give it a reasonable starting size so cards are visible immediately when the tab is shown
        self.dev_scroll.configure(height=520)

        self._device_cards = []

    def _create_scanner_page(self):
        f = ctk.CTkFrame(self.content, fg_color=BG)
        self._frames["scanner"] = f

        hdr = ctk.CTkFrame(f, fg_color="transparent")
        hdr.pack(fill="x", padx=20, pady=12)
        ctk.CTkLabel(hdr, text="Сканування локальної мережі", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")

        info = ctk.CTkFrame(f, fg_color=CARD, corner_radius=10)
        info.pack(fill="x", padx=20, pady=4)
        self.scan_subnet_label = ctk.CTkLabel(info, text="Підмережа: визначення...", text_color="gray70")
        self.scan_subnet_label.pack(side="left", padx=12, pady=8)

        ctk.CTkButton(info, text="Сканувати", width=140, command=self._do_scan).pack(side="right", padx=12, pady=6)

        self.scan_progress = ctk.CTkProgressBar(f, mode="indeterminate")
        self.scan_progress.pack(fill="x", padx=20, pady=4)
        self.scan_progress.set(0)

        self.scan_results = ctk.CTkScrollableFrame(f, fg_color=CARD)
        self.scan_results.pack(fill="both", expand=True, padx=20, pady=8)

        ctk.CTkButton(f, text="Додати вибрані до моніторингу", command=self._add_selected_from_scan).pack(pady=8)

        self._scan_checkboxes = []

    def _create_events_page(self):
        f = ctk.CTkFrame(self.content, fg_color=BG)
        self._frames["events"] = f

        hdr = ctk.CTkFrame(f, fg_color="transparent")
        hdr.pack(fill="x", padx=20, pady=10)
        ctk.CTkLabel(hdr, text="Журнал подій", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")

        filt = ctk.CTkFrame(hdr, fg_color="transparent")
        filt.pack(side="right")
        self.event_filter_device = ctk.CTkOptionMenu(filt, values=["Всі"], width=140, command=lambda v: self._refresh_events())
        self.event_filter_device.pack(side="left", padx=4)
        self.event_filter_type = ctk.CTkOptionMenu(filt, values=["Всі", "STATUS_UP", "STATUS_DOWN", "ADDED", "INFO"], width=110, command=lambda v: self._refresh_events())
        self.event_filter_type.pack(side="left", padx=4)
        ctk.CTkButton(filt, text="Експорт CSV", width=100, command=self._export_events).pack(side="left", padx=4)
        ctk.CTkButton(filt, text="Очистити старі", fg_color="#475569", command=self._clear_old_events).pack(side="left", padx=4)

        self.events_tree = ttk.Treeview(f, columns=("ts", "ip", "name", "type", "details", "rtt"), show="headings", height=22)
        for col, txt, w in [("ts", "Час", 150), ("ip", "IP", 110), ("name", "Пристрій", 140), ("type", "Тип", 100), ("details", "Деталі", 380), ("rtt", "RTT", 60)]:
            self.events_tree.heading(col, text=txt)
            self.events_tree.column(col, width=w, anchor="w")
        self.events_tree.pack(fill="both", expand=True, padx=16, pady=8)

    def _create_netinfo_page(self):
        f = ctk.CTkFrame(self.content, fg_color=BG)
        self._frames["netinfo"] = f

        hdr = ctk.CTkFrame(f, fg_color="transparent")
        hdr.pack(fill="x", padx=20, pady=10)
        ctk.CTkLabel(hdr, text="Параметри локальної мережі", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
        ctk.CTkButton(hdr, text="Оновити", command=self._refresh_netinfo).pack(side="right")

        self.netinfo_box = ctk.CTkScrollableFrame(f, fg_color=CARD)
        self.netinfo_box.pack(fill="both", expand=True, padx=20, pady=8)

    def _create_settings_page(self):
        f = ctk.CTkFrame(self.content, fg_color=BG)
        self._frames["settings"] = f

        hdr = ctk.CTkFrame(f, fg_color="transparent")
        hdr.pack(fill="x", padx=20, pady=10)
        ctk.CTkLabel(hdr, text="Налаштування", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")

        # Monitor settings
        mon = ctk.CTkFrame(f, fg_color=CARD, corner_radius=12)
        mon.pack(fill="x", padx=20, pady=8)

        ctk.CTkLabel(mon, text="Моніторинг", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=16, pady=8)

        ctk.CTkLabel(mon, text="Інтервал перевірки (сек):").pack(anchor="w", padx=16)
        ctk.CTkSlider(mon, from_=5, to=120, number_of_steps=23, variable=self.interval_var, command=self._save_settings).pack(fill="x", padx=16, pady=4)
        self.interval_label = ctk.CTkLabel(mon, text="30 сек")
        self.interval_label.pack(anchor="w", padx=16)

        ctk.CTkLabel(mon, text="Таймаут ping (мс):").pack(anchor="w", padx=16, pady=(8,0))
        ctk.CTkSlider(mon, from_=200, to=5000, number_of_steps=24, variable=self.timeout_var, command=self._save_settings).pack(fill="x", padx=16, pady=4)

        ctk.CTkButton(mon, text="Зберегти налаштування моніторингу", command=self._save_settings).pack(padx=16, pady=10)

        # User management (admin only)
        if is_admin(self.user):
            um = ctk.CTkFrame(f, fg_color=CARD, corner_radius=12)
            um.pack(fill="x", padx=20, pady=8)
            ctk.CTkLabel(um, text="Керування користувачами (адмін)", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=16, pady=8)

            self.users_tree = ttk.Treeview(um, columns=("id", "user", "role", "created"), show="headings", height=6)
            for c, t, w in [("id","ID",40), ("user","Користувач",140), ("role","Роль",80), ("created","Створено",160)]:
                self.users_tree.heading(c, text=t)
                self.users_tree.column(c, width=w)
            self.users_tree.pack(fill="x", padx=16, pady=4)

            ub = ctk.CTkFrame(um, fg_color="transparent")
            ub.pack(fill="x", padx=16, pady=4)
            ctk.CTkButton(ub, text="Оновити список", width=110, command=self._refresh_users).pack(side="left", padx=4)
            ctk.CTkButton(ub, text="Змінити пароль вибраного", width=160, command=self._change_selected_user_pass).pack(side="left", padx=4)
            ctk.CTkButton(ub, text="Видалити (крім admin)", fg_color=DANGER, width=130, command=self._delete_selected_user).pack(side="left", padx=4)

            ctk.CTkButton(um, text="+ Додати користувача", command=self._add_user_dialog).pack(padx=16, pady=8)

        # About
        about = ctk.CTkFrame(f, fg_color=CARD, corner_radius=12)
        about.pack(fill="x", padx=20, pady=8)
        ctk.CTkLabel(about, text="Про програму", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=16, pady=6)
        ctk.CTkLabel(about, text="NetMon v1.0 — Програмний засіб моніторингу стану локальної комп'ютерної мережі\n"
                                "Python + CustomTkinter + SQLite + ICMP (ping3/subprocess)\n"
                                "Розроблено для кваліфікаційної роботи, 2026").pack(anchor="w", padx=16, pady=4)

        # Initial load of persisted settings into the controls
        self._load_settings()

    def _style_treeviews(self):
        """Стиль для ttk.Treeview щоб пасував до темної теми CustomTkinter (для скріншотів у роботі)."""
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview",
                        background=CARD,
                        foreground=TEXT,
                        fieldbackground=CARD,
                        rowheight=22,
                        borderwidth=0)
        style.configure("Treeview.Heading",
                        background="#334155",
                        foreground=TEXT,
                        relief="flat",
                        font=("Segoe UI", 10, "bold"))
        style.map("Treeview",
                  background=[("selected", ACCENT)],
                  foreground=[("selected", "white")])

    # ---------- Navigation & polling ----------

    def show_page(self, key: str):
        if not self.winfo_exists():
            self.after(50, lambda: self.show_page(key))
            return

        for k, fr in self._frames.items():
            fr.pack_forget()
        fr = self._frames[key]
        fr.pack(fill="both", expand=True)
        self.current_page = key

        if key == "dashboard":
            self.after(20, self._refresh_dashboard)
        elif key == "devices":
            if not getattr(self, '_ui_ready', False):
                self.after(100, lambda: self.show_page("devices"))
                return
            # Pack first, then give the scrollable frame time to map, then populate.
            self.update_idletasks()
            self.after(60, lambda: self._refresh_devices() if getattr(self, 'current_page', None) == "devices" else None)
        elif key == "events":
            self.after(20, self._refresh_events)
        elif key == "netinfo":
            self.after(20, self._refresh_netinfo)
        elif key == "settings":
            self.after(20, self._load_settings)
            if is_admin(self.user):
                self.after(30, self._refresh_users)

    def _poll_monitor_updates(self):
        if not self.winfo_exists() or not getattr(self, '_ui_ready', False):
            self.after(900, self._poll_monitor_updates)
            return
        if self.monitor:
            updates = self.monitor.drain_updates()
            for u in updates:
                if u["type"] == "device_update":
                    if self.current_page in ("dashboard", "devices"):
                        self._refresh_dashboard(silent=True)
                        if self.current_page == "devices":
                            self._refresh_devices(silent=True)
                elif u["type"] == "refresh_all":
                    if self.current_page in ("dashboard", "devices"):
                        self._refresh_dashboard(silent=True)
                        if self.current_page == "devices":
                            self._refresh_devices(silent=True)
        self.after(900, self._poll_monitor_updates)

    def _auto_refresh(self):
        if not self.winfo_exists() or not getattr(self, '_ui_ready', False):
            self.after(8000, self._auto_refresh)
            return
        if self.current_page == "dashboard":
            self._refresh_dashboard(silent=True)
        elif self.current_page == "devices":
            self._refresh_devices(silent=True)
        self.after(8000, self._auto_refresh)

    # ---------- Monitor control ----------

    def _init_monitor(self):
        self.monitor = MonitorEngine(update_callback=None)
        self._update_monitor_status_label()

    def _toggle_monitor(self):
        if not self.monitor:
            return
        if self.monitor.is_running():
            self.monitor.stop()
        else:
            self.monitor.update_config()
            self.monitor.start()
        self._update_monitor_status_label()
        if self.current_page == "dashboard":
            self._refresh_dashboard()

    def _update_monitor_status_label(self):
        if not self.winfo_exists() or not hasattr(self, "status_label"):
            return
        running = self.monitor.is_running() if self.monitor else False
        txt = "● Моніторинг: увімкнено" if running else "● Моніторинг: вимкнено"
        color = SUCCESS if running else "gray60"
        self.status_label.configure(text=txt, text_color=color)
        if hasattr(self, "dash_monitor_btn"):
            self.dash_monitor_btn.configure(text="⏹ Зупинити" if running else "▶ Запустити моніторинг")

    def _manual_ping_all(self):
        if not self.monitor:
            return
        devices = get_all_devices()
        for d in devices:
            status, rtt = self.monitor.ping_once(d["ip"])
            from ..database import set_device_status, log_event
            set_device_status(d["id"], status, rtt)
            if status != d.get("status"):
                log_event(d["id"], d["ip"], d["name"], "STATUS_UP" if status == "online" else "STATUS_DOWN",
                          f"Ручна перевірка: {status}", rtt)
        self._refresh_dashboard()
        self._refresh_devices()
        messagebox.showinfo("Готово", f"Перевірено {len(devices)} пристроїв")

    # ---------- Devices page (cards) ----------

    def _refresh_devices(self, silent=False):
        """Rebuilds the list of device cards from DB.
        Extremely defensive: only allowed after full UI ready + only when tab is active.
        """
        # Strict readiness check — this is the key to stop "too early to use font"
        if not getattr(self, '_ui_ready', False):
            self.after(120, self._refresh_devices)
            return
        if not self.winfo_exists():
            return
        if getattr(self, 'current_page', None) != "devices":
            return
        if not hasattr(self, "dev_scroll") or not self.dev_scroll.winfo_exists():
            self.after(80, self._refresh_devices)
            return

        try:
            # Clear previous cards safely
            try:
                for w in list(self.dev_scroll.winfo_children()):
                    w.destroy()
            except Exception:
                pass

            self._device_cards = []

            q = ""
            if hasattr(self, "dev_search") and self.dev_search.winfo_exists():
                try:
                    q = self.dev_search.get().lower().strip()
                except Exception:
                    q = ""

            devices = get_all_devices()
            if q:
                devices = [d for d in devices if q in d["name"].lower() or q in d["ip"].lower()]

            if not devices:
                try:
                    ctk.CTkLabel(self.dev_scroll,
                                 text="Немає пристроїв. Натисніть «+ Додати» або виконайте сканування.",
                                 text_color="gray60").pack(pady=20)
                except Exception:
                    pass
                if not silent:
                    print("[Devices] No devices to show")
                return

            # To avoid "Too early to use font" during rapid widget creation,
            # add cards one by one with small delays. This serializes the font initialization.
            self._device_cards = []
            def _add_next_card(index):
                if index >= len(devices):
                    if not silent:
                        print(f"[Devices] Populated {len(self._device_cards)} device card(s) successfully")
                    # scroll to top
                    try:
                        if hasattr(self.dev_scroll, '_parent_canvas'):
                            self.dev_scroll._parent_canvas.yview_moveto(0)
                    except Exception:
                        pass
                    return
                d = devices[index]
                try:
                    card = self._make_device_card(self.dev_scroll, d)
                    card.pack(fill="x", pady=4, padx=4)
                    self._device_cards.append(card)
                except Exception as card_err:
                    if "too early" in str(card_err).lower() or "font" in str(card_err).lower():
                        # Retry this card later
                        self.after(30, lambda: _add_next_card(index))
                        return
                    else:
                        print("Error building one device card:", card_err)
                # Schedule next
                self.after(8, lambda: _add_next_card(index + 1))

            _add_next_card(0)

        except Exception as e:
            print("refresh_devices error:", e)

    def _make_device_card(self, parent, d: Dict):
        c = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=10)
        c.device = d  # attach

        top = ctk.CTkFrame(c, fg_color="transparent")
        top.pack(fill="x", padx=12, pady=(8, 2))

        name = ctk.CTkLabel(top, text=f"{d['name']}", font=ctk.CTkFont(size=15, weight="bold"))
        name.pack(side="left")
        ctk.CTkLabel(top, text=f"  {d['ip']}", text_color="gray70").pack(side="left")

        status_color = SUCCESS if d["status"] == "online" else (DANGER if d["status"] == "offline" else "gray50")
        st = ctk.CTkLabel(top, text=format_status(d["status"]), text_color=status_color, font=ctk.CTkFont(size=13, weight="bold"))
        st.pack(side="right")

        mid = ctk.CTkFrame(c, fg_color="transparent")
        mid.pack(fill="x", padx=12, pady=2)
        last_seen = (d.get("last_seen") or "—")[:19]
        ctk.CTkLabel(mid, text=f"Тип: {d.get('device_type','')}   |   Останній RTT: {format_rtt(d.get('last_rtt'))}   |   {last_seen}",
                     text_color="gray60", font=ctk.CTkFont(size=11)).pack(anchor="w")

        if d.get("description"):
            ctk.CTkLabel(mid, text=d["description"], text_color="gray50", font=ctk.CTkFont(size=11)).pack(anchor="w")

        btns = ctk.CTkFrame(c, fg_color="transparent")
        btns.pack(fill="x", padx=8, pady=6)
        ctk.CTkButton(btns, text="Ping", width=70, command=lambda dd=d: self._ping_one_device(dd, c)).pack(side="left", padx=3)
        ctk.CTkButton(btns, text="Редагувати", width=90, fg_color="#475569", command=lambda dd=d: self._edit_device_dialog(dd)).pack(side="left", padx=3)
        ctk.CTkButton(btns, text="Видалити", width=80, fg_color="#7f1d1d", command=lambda dd=d: self._delete_one(dd)).pack(side="left", padx=3)

        # monitor toggle
        mon_var = ctk.BooleanVar(master=self, value=bool(d.get("monitor_enabled", 1)))
        ctk.CTkCheckBox(btns, text="Моніторити", variable=mon_var, command=lambda: self._toggle_monitor_dev(d["id"], mon_var.get())).pack(side="left", padx=8)

        return c

    def _ping_one_device(self, d, card):
        if not self.monitor:
            return
        status, rtt = self.monitor.ping_once(d["ip"])
        from ..database import set_device_status, log_event
        set_device_status(d["id"], status, rtt)
        log_event(d["id"], d["ip"], d["name"], "MANUAL_PING", f"Ручний ping: {status}", rtt)
        # update only if we are on the devices page
        if getattr(self, 'current_page', None) == "devices":
            self.after(10, self._refresh_devices)

    def _toggle_monitor_dev(self, did, enabled: bool):
        update_device(did, monitor_enabled=1 if enabled else 0)
        # No immediate UI refresh needed — the background monitor will pick it up next cycle.

    def _add_device_dialog(self):
        dlg = ctk.CTkToplevel(self)
        dlg.title("Додати пристрій")
        dlg.geometry("420x340")
        dlg.grab_set()

        # Defer actual content creation. Creating widgets (especially those using fonts)
        # immediately after Toplevel can still hit "too early" errors in some CTk versions / DPI situations.
        def _build_dialog_content():
            try:
                vars_ = {
                    "ip": ctk.StringVar(master=dlg),
                    "name": ctk.StringVar(master=dlg),
                    "mac": ctk.StringVar(master=dlg),
                    "type": ctk.StringVar(master=dlg, value="Інше"),
                    "desc": ctk.StringVar(master=dlg)
                }

                for lbl, key in [("IP-адреса *", "ip"), ("Назва *", "name"), ("MAC (опц.)", "mac"), ("Опис", "desc")]:
                    ctk.CTkLabel(dlg, text=lbl).pack(anchor="w", padx=16, pady=(8,0))
                    ctk.CTkEntry(dlg, textvariable=vars_[key]).pack(fill="x", padx=16)

                ctk.CTkLabel(dlg, text="Тип пристрою").pack(anchor="w", padx=16, pady=(8,0))
                ctk.CTkOptionMenu(dlg, values=["PC", "Ноутбук", "Router", "Switch", "Printer", "Server", "IoT", "Інше"],
                                  variable=vars_["type"]).pack(fill="x", padx=16)

                def save():
                    try:
                        if not vars_["ip"].get() or not vars_["name"].get():
                            messagebox.showwarning("Помилка", "IP і Назва обов'язкові")
                            return
                        add_device(vars_["ip"].get().strip(), vars_["name"].get().strip(),
                                   vars_["mac"].get().strip(), vars_["type"].get(), vars_["desc"].get().strip())
                        dlg.destroy()
                        # Safe refresh only if we are on the devices page
                        if getattr(self, 'current_page', None) == "devices":
                            self.after(30, self._refresh_devices)
                    except Exception as save_err:
                        print("Add device save error:", save_err)

                ctk.CTkButton(dlg, text="Зберегти", command=save).pack(pady=16)
            except Exception as build_err:
                print("Error building add dialog content:", build_err)
                try:
                    ctk.CTkLabel(dlg, text="Помилка створення форми. Спробуйте ще раз.").pack(pady=20)
                except:
                    pass

        # Schedule content creation shortly after the toplevel is created
        dlg.after(15, _build_dialog_content)

    def _edit_device_dialog(self, d):
        dlg = ctk.CTkToplevel(self)
        dlg.title(f"Редагувати {d['name']}")
        dlg.geometry("420x300")
        dlg.grab_set()

        def _build_edit_content():
            try:
                ip = ctk.StringVar(master=dlg, value=d["ip"])
                name = ctk.StringVar(master=dlg, value=d["name"])
                desc = ctk.StringVar(master=dlg, value=d.get("description") or "")
                dtype = ctk.StringVar(master=dlg, value=d.get("device_type") or "Інше")

                for lbl, var in [("IP", ip), ("Назва", name), ("Опис", desc)]:
                    ctk.CTkLabel(dlg, text=lbl).pack(anchor="w", padx=16, pady=4)
                    ctk.CTkEntry(dlg, textvariable=var).pack(fill="x", padx=16)

                ctk.CTkOptionMenu(dlg, values=["PC","Ноутбук","Router","Switch","Printer","Server","IoT","Інше"], variable=dtype).pack(padx=16, pady=6)

                def save():
                    try:
                        update_device(d["id"], ip=ip.get().strip(), name=name.get().strip(),
                                      description=desc.get().strip(), device_type=dtype.get())
                        dlg.destroy()
                        if getattr(self, 'current_page', None) == "devices":
                            self.after(30, self._refresh_devices)
                    except Exception as save_err:
                        print("Edit device save error:", save_err)

                ctk.CTkButton(dlg, text="Зберегти зміни", command=save).pack(pady=10)
            except Exception as build_err:
                print("Error building edit dialog content:", build_err)

        dlg.after(15, _build_edit_content)

    def _delete_one(self, d):
        if messagebox.askyesno("Видалити", f"Видалити {d['name']} ({d['ip']}) ?"):
            delete_device(d["id"])
            if getattr(self, 'current_page', None) == "devices":
                self.after(10, self._refresh_devices)

    def _delete_selected(self):
        # Ensure we are looking at the current devices view
        self.show_page("devices")
        self._refresh_devices()
        if messagebox.askyesno("Видалити всі видимі?", "Це видалить пристрої, що відображаються зараз (після пошуку)."):
            for c in list(self._device_cards):
                if hasattr(c, "device"):
                    delete_device(c.device["id"])
            self._refresh_devices()

    def _ping_selected(self):
        self.show_page("devices")
        self._refresh_devices()
        count = 0
        for c in self._device_cards:
            if hasattr(c, "device"):
                d = c.device
                if self.monitor:
                    st, r = self.monitor.ping_once(d["ip"])
                    from ..database import set_device_status, log_event
                    set_device_status(d["id"], st, r)
                    count += 1
        self._refresh_devices()
        if count:
            messagebox.showinfo("Ping вибраних", f"Перевірено {count} пристроїв зі списку.")

    # ---------- Scanner ----------

    def _do_scan(self):
        if getattr(self, "_scanning", False):
            return
        self._scanning = True
        self.scan_progress.start()
        self.scan_subnet_label.configure(text=f"Підмережа: {get_local_subnet() or 'визначення...'} | Сканування... (зачекайте)")

        def worker():
            hosts = []
            try:
                hosts = scan_network()
            except Exception as e:
                def _safe_error():
                    if self.winfo_exists():
                        messagebox.showerror("Скан", f"Помилка сканування: {e}")
                self.after(50, _safe_error)
            self.after(0, lambda: self._show_scan_results(hosts))

        threading.Thread(target=worker, daemon=True).start()

    def _show_scan_results(self, hosts: list):
        # Guard: window may not be ready yet (called via after(0) from thread)
        if not self.winfo_exists():
            self.after(80, lambda: self._show_scan_results(hosts))
            return

        self.scan_progress.stop()
        self.scan_progress.set(1.0)
        self._scanning = False
        for w in self.scan_results.winfo_children():
            w.destroy()
        self._scan_checkboxes = []

        if not hosts:
            ctk.CTkLabel(self.scan_results, text="Активні хости не знайдено (або потрібно Npcap для повного ARP-скану). Використовується ping sweep.").pack(pady=20)
            self.scan_subnet_label.configure(text="Скан завершено — результатів немає")
            return

        for h in hosts:
            # Use explicit master when creating the variable (more robust)
            var = ctk.BooleanVar(master=self, value=True)
            row = ctk.CTkFrame(self.scan_results, fg_color="transparent")
            row.pack(fill="x", pady=2)
            cb = ctk.CTkCheckBox(row, text=f"{h['ip']}  {h.get('hostname','')}  {h.get('mac','')}", variable=var)
            cb.pack(side="left", padx=8)
            ctk.CTkLabel(row, text=f"RTT {format_rtt(h.get('rtt'))}", text_color="gray60").pack(side="right", padx=8)
            self._scan_checkboxes.append((var, h))

        self.scan_subnet_label.configure(text=f"Знайдено активних: {len(hosts)} — позначте та натисніть «Додати вибрані»")

    def _add_selected_from_scan(self):
        added = 0
        for var, h in self._scan_checkboxes:
            if var.get():
                try:
                    add_device(h["ip"], h.get("hostname") or h["ip"], h.get("mac", ""), "Інше", "Знайдено скануванням")
                    added += 1
                except Exception:
                    pass  # duplicate IP etc.
        messagebox.showinfo("Готово", f"Додано {added} пристроїв")
        self.show_page("devices")

    # ---------- Events ----------

    def _refresh_events(self):
        if not self.winfo_exists():
            return
        for i in self.events_tree.get_children():
            self.events_tree.delete(i)

        dev_filter = self.event_filter_device.get() if hasattr(self, "event_filter_device") else "Всі"
        type_filter = self.event_filter_type.get() if hasattr(self, "event_filter_type") else "Всі"

        events = get_events(limit=400)
        devices = {d["id"]: d for d in get_all_devices()}

        # populate device filter once
        if hasattr(self, "event_filter_device") and self.event_filter_device.cget("values") == ["Всі"]:
            names = ["Всі"] + sorted({d["name"] for d in devices.values()})
            self.event_filter_device.configure(values=names)

        for e in events:
            if dev_filter != "Всі" and e.get("name") != dev_filter:
                continue
            if type_filter != "Всі" and e.get("event_type") != type_filter:
                continue
            self.events_tree.insert("", "end", values=(
                e["ts"][:19], e["ip"], e["name"], e["event_type"], e.get("details","")[:70], format_rtt(e.get("rtt"))
            ))

    def _export_events(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        n = export_events_csv(path)
        messagebox.showinfo("Експорт", f"Експортовано {n} записів у {path}")

    def _clear_old_events(self):
        days = int(get_all_settings().get("data_retention_days", 30))
        n = clear_old_events(days)
        messagebox.showinfo("Очищено", f"Видалено {n} старих подій (> {days} днів)")
        self._refresh_events()

    # ---------- Net info ----------

    def _refresh_netinfo(self):
        if not self.winfo_exists():
            return
        for w in self.netinfo_box.winfo_children():
            w.destroy()

        try:
            info = get_local_network_info()
        except Exception as e:
            ctk.CTkLabel(self.netinfo_box, text=f"Помилка отримання інформації про мережу: {e}", text_color=DANGER).pack(padx=12, pady=12)
            return

        ctk.CTkLabel(self.netinfo_box, text=f"Hostname: {info.get('hostname', 'невідомо')}", font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=12, pady=4)

        if info.get("default_gateway"):
            ctk.CTkLabel(self.netinfo_box, text=f"Шлюз за замовчуванням: {info['default_gateway']}").pack(anchor="w", padx=12)
        dns = info.get("dns_servers") or []
        if dns:
            ctk.CTkLabel(self.netinfo_box, text=f"DNS: {', '.join(dns)}").pack(anchor="w", padx=12)

        interfaces = info.get("interfaces", []) or []
        if not interfaces:
            ctk.CTkLabel(self.netinfo_box, text="Інтерфейси не виявлено (або потрібні права/пакети).", text_color="gray60").pack(anchor="w", padx=12, pady=8)
        else:
            for iface in interfaces:
                f = ctk.CTkFrame(self.netinfo_box, fg_color="#334155", corner_radius=8)
                f.pack(fill="x", padx=8, pady=4)
                ctk.CTkLabel(f, text=f"Інтерфейс: {iface.get('name','?')}   MAC: {iface.get('mac','')}", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=2)
                for a in iface.get("ipv4", []):
                    ctk.CTkLabel(f, text=f"  IPv4: {a.get('ip','')} / {a.get('netmask','')}").pack(anchor="w", padx=12)

        if "raw_ipconfig" in info:
            ctk.CTkLabel(self.netinfo_box, text="ipconfig /all (скорочено):", text_color="gray50").pack(anchor="w", padx=12, pady=(8,0))
            ctk.CTkLabel(self.netinfo_box, text=info["raw_ipconfig"][:800], justify="left", font=ctk.CTkFont(size=10, family="Consolas")).pack(anchor="w", padx=12)

    # ---------- Settings ----------

    def _load_settings(self):
        if not self.winfo_exists():
            return
        s = get_all_settings()
        try:
            self.interval_var.set(int(s.get("monitor_interval_sec", 30)))
            self.timeout_var.set(int(s.get("ping_timeout_ms", 1500)))
        except:
            pass
        if hasattr(self, "interval_label"):
            self.interval_label.configure(text=f"{self.interval_var.get()} сек")

    def _save_settings(self, _=None):
        set_setting("monitor_interval_sec", str(self.interval_var.get()))
        set_setting("ping_timeout_ms", str(self.timeout_var.get()))
        if hasattr(self, "interval_label"):
            self.interval_label.configure(text=f"{self.interval_var.get()} сек")
        if self.monitor:
            self.monitor.update_config()
        # refresh label
        if hasattr(self, "interval_label"):
            self.interval_label.configure(text=f"{self.interval_var.get()} сек")

    def _refresh_users(self):
        if not self.winfo_exists() or not hasattr(self, "users_tree"):
            return
        for i in self.users_tree.get_children():
            self.users_tree.delete(i)
        for u in get_users():
            self.users_tree.insert("", "end", values=(u["id"], u["username"], u["role"], u["created_at"][:10]))

    def _change_selected_user_pass(self):
        sel = self.users_tree.selection()
        if not sel:
            return
        uid = int(self.users_tree.item(sel[0])["values"][0])
        newp = simpledialog.askstring("Пароль", "Новий пароль (мін 4 символи):", show="*")
        if newp and len(newp) >= 4:
            if update_user_password(uid, newp):
                messagebox.showinfo("Готово", "Пароль змінено")
            else:
                messagebox.showerror("Помилка", "Не вдалося змінити")

    def _delete_selected_user(self):
        sel = self.users_tree.selection()
        if not sel:
            return
        uid, uname = self.users_tree.item(sel[0])["values"][0:2]
        if uname == "admin":
            messagebox.showwarning("Заборонено", "Не можна видалити admin")
            return
        if messagebox.askyesno("Видалити", f"Видалити користувача {uname}?"):
            if remove_user(int(uid)):
                self._refresh_users()

    def _add_user_dialog(self):
        dlg = ctk.CTkToplevel(self)
        dlg.title("Новий користувач")
        dlg.geometry("320x220")
        dlg.grab_set()

        u = ctk.CTkEntry(dlg, placeholder_text="Логін")
        u.pack(pady=10, padx=20, fill="x")
        p = ctk.CTkEntry(dlg, placeholder_text="Пароль", show="•")
        p.pack(pady=6, padx=20, fill="x")
        r = ctk.StringVar(master=dlg, value="user")
        ctk.CTkOptionMenu(dlg, values=["user", "admin"], variable=r).pack(pady=6)

        def create():
            if len(p.get()) < 4:
                messagebox.showwarning("", "Пароль ≥4 символів")
                return
            try:
                from ..database import create_user
                create_user(u.get().strip(), p.get(), r.get())
                dlg.destroy()
                self._refresh_users()
            except Exception as e:
                messagebox.showerror("Помилка", str(e))

        ctk.CTkButton(dlg, text="Створити", command=create).pack(pady=10)

    # ---------- Misc ----------

    def _refresh_dashboard(self, silent=False):
        if not self.winfo_exists():
            return
        devices = get_all_devices()
        total = len(devices)
        online = sum(1 for d in devices if d["status"] == "online")
        offline = sum(1 for d in devices if d["status"] == "offline")

        self.card_total.configure(text=str(total))
        self.card_online.configure(text=str(online))
        self.card_offline.configure(text=str(offline))

        rtts = [d["last_rtt"] for d in devices if d.get("last_rtt")]
        avg = sum(rtts) / len(rtts) if rtts else 0
        self.card_avg.configure(text=f"{avg:.0f} мс" if avg else "—")

        # recent
        if hasattr(self, "recent_tree"):
            for i in self.recent_tree.get_children():
                self.recent_tree.delete(i)
            for e in get_events(limit=6):
                self.recent_tree.insert("", "end", values=(e["ts"][11:19], e["name"][:18], e["event_type"]))

        # simple pie via matplotlib
        if getattr(self, "_has_chart", False):
            try:
                self.update_idletasks()
                self._ax.clear()
                self._ax.set_facecolor("#1e2937")
                labels = ["Доступні", "Недоступні", "Невідомо"]
                sizes = [online, offline, total - online - offline]
                colors = [SUCCESS, DANGER, "gray"]
                non_zero = [(s, l, c) for s, l, c in zip(sizes, labels, colors) if s > 0]
                if non_zero:
                    self._ax.pie([s for s,l,c in non_zero], labels=[l for s,l,c in non_zero],
                                 colors=[c for s,l,c in non_zero], autopct="%1.0f%%")
                else:
                    self._ax.text(0.5, 0.5, "Немає даних для діаграми", ha="center", va="center", color="white")
                self._fig.tight_layout()
                self.canvas.draw()
            except Exception:
                pass

    def _logout(self):
        if self.monitor and self.monitor.is_running():
            self.monitor.stop()
        self.destroy()
        # Re-open login would require re-creating, for simplicity just exit
        # In real use: root = MainApp(); root.mainloop() wrapper
        import sys
        sys.exit(0)
