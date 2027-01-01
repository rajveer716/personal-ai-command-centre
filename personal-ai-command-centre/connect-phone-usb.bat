@echo off
set ADB=%USERPROFILE%\Downloads\platform-tools-latest-windows\platform-tools\adb.exe
if not exist "%ADB%" (
  echo Could not find ADB at:
  echo %ADB%
  echo Edit this file if your platform-tools folder is elsewhere.
  pause
  exit /b 1
)
"%ADB%" devices
"%ADB%" reverse tcp:8765 tcp:8765
echo.
echo USB fallback is ready. Open Chrome on your Vivo at:
echo http://127.0.0.1:8765
echo Keep this laptop server running and the USB cable connected.
pause
