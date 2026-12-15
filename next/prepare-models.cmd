@echo off
cd /d "%~dp0"
py -3 prepare_models.py %*
exit /b %ERRORLEVEL%
