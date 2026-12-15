@echo off
cd /d "%~dp0"
py -3 matsux.py --config config.json %*
exit /b %ERRORLEVEL%
