@echo off
setlocal
where cl.exe >nul 2>nul || (echo Open the Visual Studio x64 Native Tools Command Prompt. & exit /b 1)
cd /d "%~dp0"
if not exist edax-reversi-4.6\src\all.c python -m zipfile -e edax-upstream-v4.6-source.zip .
if not exist edax-reversi-4.6\src\all.c exit /b 1
cl /std:c17 /utf-8 /D_CRT_SECURE_NO_DEPRECATE /O2 /fp:fast /MT /DNDEBUG /nologo /arch:AVX2 /experimental:c11atomics /D__POPCNT__ /D__CRC32__ /I"edax-reversi-4.6\include" /I"edax-reversi-4.6\src" adapter.c ws2_32.lib /Fe:..\edax46-bench.exe /link /DYNAMICBASE /NXCOMPAT
if errorlevel 1 exit /b 1
cl /std:c++17 /utf-8 /permissive- /EHsc /O2 /MT /DNDEBUG /nologo gpu\deepgpu.cpp /Fe:..\deepgpu.exe /link /DYNAMICBASE /NXCOMPAT
exit /b %ERRORLEVEL%
