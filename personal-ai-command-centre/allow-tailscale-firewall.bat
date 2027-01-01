@echo off
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Right-click this file and choose Run as administrator.
  pause
  exit /b 1
)
netsh advfirewall firewall add rule name="Personal AI Command Centre - Tailscale" dir=in action=allow protocol=TCP localport=8765 remoteip=100.64.0.0/10 profile=any
if %errorlevel%==0 (
  echo Firewall rule added for Tailscale CGNAT addresses only.
) else (
  echo Could not add firewall rule.
)
pause
