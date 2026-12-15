@echo off
setlocal
cd /d "%~dp0"
cl /std:c++17 /utf-8 /permissive- /EHsc /O2 /MT /DNDEBUG /nologo deepgpu.cpp /Fe:deepgpu.exe /link /DYNAMICBASE /NXCOMPAT
exit /b %errorlevel%
