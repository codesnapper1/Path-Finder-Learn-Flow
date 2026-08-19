@echo off
cd /d "%~dp0"
set PATHFINDER_AI_PROVIDER_ORDER=ollama,gemini,openrouter,groq
where py >nul 2>nul
if %errorlevel%==0 (
  py scripts\launcher.py
) else (
  python scripts\launcher.py
)
