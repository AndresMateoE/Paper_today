@echo off
cd /d "%~dp0"
echo Iniciando Paper Today en tu navegador...
uv run python scripts/run_app.py
pause
