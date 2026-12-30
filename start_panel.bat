@echo off
title LLM Bench Panel
cd /d "%~dp0"
set "PY=python"
"%PY%" "scripts\panel_server.py"
echo.
pause
