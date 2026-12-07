@echo off
rem Python ARM64 de Linux, dans WSL 2 (essais\installe_wsl.py) : lance python dans le dossier courant.
rem   essais\wsl.cmd -X utf8 essais/eval_vect.py      (depuis la racine du projet ; chemins relatifs, avec /)
rem Smart App Control ne s'applique pas à WSL ; opencv y existe.
setlocal
set "R=%~dp0..\.venv-wsl"
if not exist "%R%\interpreteur.txt" set "R=%~dp0..\..\..\..\.venv-wsl"
set /p PY=<"%R%\interpreteur.txt"
set "D=Ubuntu"
if exist "%R%\distribution.txt" set /p D=<"%R%\distribution.txt"
wsl.exe -d %D% --cd "%CD%" --exec env PYTHONUTF8=1 %PY% %*
