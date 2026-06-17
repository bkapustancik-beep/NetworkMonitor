@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ============================================
echo   Мережевий монітор - запуск
echo ============================================

set VENV_DIR=.venv

if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo [1/3] Створення віртуального середовища...
    python -m venv %VENV_DIR%
    if errorlevel 1 (
        echo ПОМИЛКА: Не вдалося створити venv. Перевірте наявність Python 3.11+ у PATH.
        pause
        exit /b 1
    )
)

echo [2/3] Встановлення залежностей (може зайняти 1-2 хв)...
"%VENV_DIR%\Scripts\python.exe" -m pip install -r requirements.txt -q --disable-pip-version-check
if errorlevel 1 (
    echo ПОМИЛКА при встановленні пакетів.
    pause
    exit /b 1
)

echo [3/3] Запуск програми...
"%VENV_DIR%\Scripts\python.exe" main.py

echo.
echo Програму завершено.
pause
