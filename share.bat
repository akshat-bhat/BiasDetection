@echo off
rem Share the app with testers through a temporary Cloudflare link. Double-click this file.
rem The app runs on this laptop; the link works only while this window is open and the laptop is
rem awake. Every trace and every piece of feedback stays in data\ on this laptop.
rem Guide: docs\user-test.md

cd /d "%~dp0"

findstr /r /c:"^APP_PASSWORD=..*" .env >nul
if errorlevel 1 (
  echo APP_PASSWORD is not set in .env.
  echo Add a line like  APP_PASSWORD=some-password  to .env before sharing the app publicly.
  pause
  exit /b 1
)

where cloudflared >nul 2>nul
if errorlevel 1 (
  echo cloudflared is not installed. Install it with:  winget install --id Cloudflare.cloudflared
  pause
  exit /b 1
)

start "Transparent Answer Engine - app (keep open)" /min .venv\Scripts\python -m streamlit run app.py --server.headless true --server.port 8501 --browser.gatherUsageStats false
echo Starting the app...
timeout /t 8 /nobreak >nul

echo.
echo ============================================================================
echo  Your link is the https://....trycloudflare.com address in the box below.
echo  Send it to your testers together with the password.
echo  Keep this window open and the laptop awake while they test.
echo  To stop: close this window and the minimised "app" window.
echo ============================================================================
echo.
cloudflared tunnel --url http://localhost:8501
