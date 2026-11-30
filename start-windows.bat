@echo off
setlocal
cd /d "%~dp0"
if not exist "backend\.venv\Scripts\python.exe" (
  echo Python environment missing. See README.md for first-time setup.
  pause
  exit /b 1
)
if not exist "frontend\node_modules\.bin\vite.cmd" (
  echo Frontend dependencies missing. Run npm install in frontend once.
  pause
  exit /b 1
)
start "FolioIQ Backend" /D "%~dp0backend" cmd /k ".venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000"
start "FolioIQ Frontend" /D "%~dp0frontend" cmd /k "npm run dev"
echo Open http://localhost:5173/ when both servers are ready.
echo API documentation: http://localhost:8000/docs
endlocal
