"""
auth.py
Проста система авторизації з ролями.
Використовується для опису в роботі: "реалізація авторизації та адмін-панелі".
"""

from typing import Optional, Dict, Any
from .database import verify_user, create_user, get_all_users, delete_user, change_password

def login(username: str, password: str) -> Optional[Dict[str, Any]]:
    """Повертає dict користувача при успіху або None."""
    user = verify_user(username.strip(), password)
    if user:
        # Не повертаємо хеші
        return {k: user[k] for k in ("id", "username", "role", "created_at")}
    return None

def register_first_user_if_needed() -> bool:
    """Для першого запуску (вже обробляється в БД)."""
    return True

def is_admin(user: Optional[Dict[str, Any]]) -> bool:
    return bool(user and user.get("role") == "admin")

def get_users() -> list:
    return get_all_users()

def remove_user(user_id: int) -> bool:
    return delete_user(user_id)

def update_user_password(user_id: int, new_pass: str) -> bool:
    if not new_pass or len(new_pass) < 4:
        return False
    return change_password(user_id, new_pass)
