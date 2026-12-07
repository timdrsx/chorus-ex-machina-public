@echo off
rem Python ARM64 natif du chantier H (essais\installe_arm64.py) : lance python avec les paquets de .venv-arm64.
rem   essais\arm64.cmd -X utf8 essais\eval_vect.py      (depuis la racine du projet)
rem CHORUS_ARM64_EXTRA=qnn : ajoute .venv-arm64\qnn (onnxruntime-qnn, essais du NPU, essais\acceleration.py).
rem CHORUS_ARM64_DOSSIER=<chemin> : un autre environnement (par exemple .venv-arm64-neuf, avant de l'échanger).
rem interpreteur.txt désigne le python.exe ; venv\ (installation actuelle) ou site-packages\ (ancienne) le complète.
setlocal
set "R=%~dp0..\.venv-arm64"
if defined CHORUS_ARM64_DOSSIER set "R=%CHORUS_ARM64_DOSSIER%"
set /p PY=<"%R%\interpreteur.txt"
set "PYTHONPATH=%R%\winml;%R%\site-packages"
if /I "%CHORUS_ARM64_EXTRA%"=="qnn" set "PYTHONPATH=%R%\site-packages;%R%\qnn"
"%PY%" %*
