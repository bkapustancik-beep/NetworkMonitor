"""
login_window.py
Сучасне вікно авторизації з CustomTkinter.
Підтримує логін і (для першого запуску) простий "створити адміна".
"""

import customtkinter as ctk
from tkinter import messagebox
from ..auth import login
from ..database import create_user, get_all_users

class LoginWindow(ctk.CTkToplevel):
    def __init__(self, master, on_success):
        super().__init__(master)
        self.on_success = on_success
        self.user = None

        self.title("NetMon — Вхід у систему")
        self.geometry("420x520")
        self.resizable(False, False)

        # Dark modern look
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self._build_ui()
        self.grab_set()  # modal
        self.focus()

    def _build_ui(self):
        frame = ctk.CTkFrame(self, corner_radius=16)
        frame.pack(fill="both", expand=True, padx=20, pady=20)

        # Logo / Title
        ctk.CTkLabel(frame, text="🌐", font=ctk.CTkFont(size=64)).pack(pady=(20, 0))
        ctk.CTkLabel(frame, text="Мережевий Монітор", font=ctk.CTkFont(size=22, weight="bold")).pack(pady=4)
        ctk.CTkLabel(frame, text="Моніторинг стану локальної мережі", font=ctk.CTkFont(size=13), text_color="gray70").pack()

        # Form
        self.username_var = ctk.StringVar(value="admin")
        self.pass_var = ctk.StringVar(value="admin")

        ctk.CTkLabel(frame, text="Користувач", anchor="w").pack(fill="x", padx=30, pady=(30, 2))
        self.user_entry = ctk.CTkEntry(frame, textvariable=self.username_var, height=38, placeholder_text="username")
        self.user_entry.pack(fill="x", padx=30)

        ctk.CTkLabel(frame, text="Пароль", anchor="w").pack(fill="x", padx=30, pady=(12, 2))
        self.pass_entry = ctk.CTkEntry(frame, textvariable=self.pass_var, height=38, show="•", placeholder_text="password")
        self.pass_entry.pack(fill="x", padx=30)

        # Login button
        self.login_btn = ctk.CTkButton(frame, text="УВІЙТИ", height=42, font=ctk.CTkFont(size=15, weight="bold"),
                                       command=self._do_login)
        self.login_btn.pack(fill="x", padx=30, pady=(24, 8))

        # Hint
        ctk.CTkLabel(frame, text="За замовчуванням: admin / admin\n(змініть пароль після першого входу)", 
                     font=ctk.CTkFont(size=11), text_color="gray60").pack(pady=8)

        # Register helper (if no users - but we always have admin)
        ctk.CTkButton(frame, text="Створити нового користувача (адмін)", fg_color="transparent",
                      text_color=("gray70", "gray70"), hover_color="gray25",
                      command=self._show_register).pack(pady=6)

        self.bind("<Return>", lambda e: self._do_login())

    def _do_login(self):
        u = self.username_var.get().strip()
        p = self.pass_var.get()
        if not u or not p:
            messagebox.showwarning("Вхід", "Введіть логін і пароль")
            return
        user = login(u, p)
        if user:
            self.user = user
            self.destroy()
            self.on_success(user)
        else:
            messagebox.showerror("Помилка входу", "Невірний логін або пароль")

    def _show_register(self):
        dlg = ctk.CTkToplevel(self)
        dlg.title("Новий користувач")
        dlg.geometry("340x280")
        dlg.grab_set()

        ctk.CTkLabel(dlg, text="Створення користувача", font=ctk.CTkFont(size=16, weight="bold")).pack(pady=16)

        uname = ctk.CTkEntry(dlg, placeholder_text="Логін")
        uname.pack(pady=6, padx=20, fill="x")

        pw = ctk.CTkEntry(dlg, placeholder_text="Пароль (мін. 4 символи)", show="•")
        pw.pack(pady=6, padx=20, fill="x")

        role_var = ctk.StringVar(value="user")
        ctk.CTkOptionMenu(dlg, values=["user", "admin"], variable=role_var).pack(pady=6)

        def do_create():
            if len(pw.get()) < 4:
                messagebox.showwarning("Пароль", "Мінімум 4 символи")
                return
            try:
                create_user(uname.get().strip(), pw.get(), role_var.get())
                messagebox.showinfo("Готово", "Користувача створено. Тепер увійдіть.")
                dlg.destroy()
            except Exception as e:
                messagebox.showerror("Помилка", str(e))

        ctk.CTkButton(dlg, text="Створити", command=do_create).pack(pady=16)
