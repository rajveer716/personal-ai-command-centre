@echo off
cd /d "%~dp0"
set COMMAND_CENTRE_HOST=127.0.0.1
where tailscale >nul 2>nul
if %errorlevel%==0 (
  for /f "tokens=1" %%i in ('tailscale ip -4 2^>nul') do set COMMAND_CENTRE_HOST=%%i
)
if "%COMMAND_CENTRE_HOST%"=="127.0.0.1" (
  echo Tailscale was not detected. Starting loopback-only mode.
  echo Install and sign in to Tailscale on both laptop and phone for remote access.
) else (
  echo Binding dashboard only to Tailscale IP: %COMMAND_CENTRE_HOST%
  echo On your phone, open http://%COMMAND_CENTRE_HOST%:8765 after connecting Tailscale.
)
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 server.py
) else (
  python server.py
)
pause
