@echo off
rem Lance Chorus ex machina DANS CETTE FENETRE (sortie visible, Ctrl+C pour arreter), puis ouvre
rem http://127.0.0.1:8642. Pour un lancement sans fenetre : Lancer.vbs (raccourci du Bureau).
cd /d "%~dp0"
set "PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Python introuvable : %PY%
    echo Creer l'environnement a la racine du projet :
    echo   python -m venv .venv
    echo   .venv\Scripts\python -m pip install -r requirements.txt
    pause
    exit /b 1
)
"%PY%" -X utf8 serveur.py
pause
