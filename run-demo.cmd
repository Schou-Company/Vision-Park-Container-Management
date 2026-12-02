@echo off
rem Double-click to run the Vision Park demo on this PC. Arguments are passed on, e.g.: run-demo.cmd -WithHistory
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run-demo.ps1" %*
pause
