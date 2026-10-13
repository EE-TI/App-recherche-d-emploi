@echo off
rem Lance l'application sous Windows. Double-cliquez sur ce fichier.
cd /d "%~dp0"
if not exist .venv (
  echo Installation des dependances, une seule fois...
  py -m venv .venv || python -m venv .venv
  call .venv\Scripts\activate.bat
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
)
if not exist .env (
  copy .env.example .env >nul
  echo Le fichier .env a ete cree. Ajoutez-y vos cles puis relancez.
  notepad .env
  exit /b
)
start "" http://localhost:8000
uvicorn app.main:app --port 8000
