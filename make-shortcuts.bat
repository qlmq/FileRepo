@echo off
rem Creates a shortcut in this folder.
rem   make-shortcuts              FileRepo itself
rem   make-shortcuts mix          a new Mix window (or dock, grid)
rem   make-shortcuts mix Videos   the Mix window named "Videos"
cd /d "%~dp0"
rem Not "uv run": it may try to replace the programs, which fails while FileRepo is running
if not exist .venv\Scripts\filerepo-tray.exe uv sync
.venv\Scripts\python.exe tools\make_shortcuts.py %*
if errorlevel 1 pause
