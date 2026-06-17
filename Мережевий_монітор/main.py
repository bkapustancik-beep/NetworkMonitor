#!/usr/bin/env python3
"""
main.py
Точка входу програми "Програмний засіб моніторингу стану локальної комп'ютерної мережі".

Запуск:
    python main.py

Або через run.bat / run.ps1 (рекомендовано — автоматично ставить залежності).

Структура відповідає опису в кваліфікаційній роботі:
- database, auth, monitor, scanner — серверна / логічна частина
- ui/* — клієнтська частина (графічний інтерфейс)
- Чіткий поділ відповідальності, використання черг для потоків, SQLite як локальна БД.
"""

import os
import sys

# Додати поточну папку в path (щоб працювало як пакет і як скрипт)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import customtkinter as ctk
from app.database import init_db
from app.ui.login_window import LoginWindow
from app.ui.main_window import MainWindow

def main():
    # Ініціалізація БД + seed (користувачі, приклади пристроїв, налаштування)
    init_db()

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    root = ctk.CTk()
    root.withdraw()  # приховуємо головне вікно поки не увійшли

    def on_login_success(user):
        # Hide the temporary login root.
        # We deliberately do NOT call root.destroy() here.
        # Destroying it while CustomTkinter still has pending internal after() jobs
        # (click animations, DPI scaling checks, etc.) causes the repeated
        # "bgerror ... application has been destroyed" spam you see.
        # Leaving it withdrawn is safe; it will be garbage-collected on exit.
        root.withdraw()
        app = MainWindow(user)
        app.mainloop()

    # Показуємо модальне вікно логіну
    login = LoginWindow(root, on_success=on_login_success)
    root.mainloop()

if __name__ == "__main__":
    main()
