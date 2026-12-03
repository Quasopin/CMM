@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Запуск программы energo_calc без окна консоли: pythonw из .venv, иначе системный.
rem Ошибки старта пишутся в %USERPROFILE%\.energo_calc\energo_calc.log.
rem Запуск с консолью для отладки: Запуск energo_calc.bat /console
set "PYW=pythonw"
set "PY=python"
if exist "venv\Scripts\pythonw.exe" set "PYW=venv\Scripts\pythonw.exe" & set "PY=venv\Scripts\python.exe"
if exist ".venv\Scripts\pythonw.exe" set "PYW=.venv\Scripts\pythonw.exe" & set "PY=.venv\Scripts\python.exe"

if /i "%~1"=="/console" (
    shift
    "%PY%" -m energo_calc.ui.shell %2 %3 %4 %5 %6 %7 %8 %9
    if errorlevel 1 pause
    exit /b
)

start "" "%PYW%" -m energo_calc.ui.shell %*
