@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Запуск программы energo_calc: python из .venv, иначе системный
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if exist "venv\Scripts\python.exe" if not exist ".venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"

"%PY%" -m energo_calc.ui.shell %*
if errorlevel 1 (
    echo.
    echo Программа завершилась с ошибкой, код %errorlevel%.
    pause
)
