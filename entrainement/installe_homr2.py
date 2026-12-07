"""Installe un lecteur exporté (entrainement/exporte.py) comme troisième lecteur de l'appli : appli/outils/homr2/.

Contenu : modele/ (copie de livraisons/01/lecteurs/<nom> : paquet homr du modèle 465, AGPL-3.0, et ses poids ONNX),
venv/ (environnement Python des dépendances de homr, versions bloquées, celles de livraisons/01/venv_homr_main) et
homr2.cmd (même interface que homr.exe : une image en entrée, un .musicxml à côté), que lecture.HOMR2 trouve.
Sans ce dossier, l'appli lit les scans avec Audiveris et homr 0.7.0 seulement.

Usage : .venv/Scripts/python.exe -X utf8 entrainement/installe_homr2.py nom
"""
import shutil
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
LECTEURS = RACINE / 'livraisons' / '01' / 'lecteurs'
CIBLE = RACINE / 'appli' / 'outils' / 'homr2'
# dépendances de homr (branche principale, modèle 465), relevées dans livraisons/01/venv_homr_main
PAQUETS = ['certifi==2026.10.23', 'charset-normalizer==3.5.2', 'colorama==0.4.6', 'colorlog==6.12.0',
           'flatbuffers==25.12.19', 'idna==3.20', 'numpy==2.5.4', 'omegaconf==2.4.0', 'onnxruntime==1.31.1',
           'opencv-python-headless==4.14.0.94', 'packaging==26.3', 'pillow==12.3.0', 'protobuf==7.36.2',
           'pyclipper==1.4.0', 'pypdfium2==5.14.0', 'pyyaml==6.0.3', 'rapidocr==3.10.0', 'requests==2.34.2',
           'shapely==2.2.0', 'six==1.17.0', 'tqdm==4.70.1', 'typing-extensions==4.16.0', 'urllib3==2.8.0']
LANCEUR = r'''@echo off
rem troisième lecteur de l'appli : homr (code du modèle 465) avec les poids {nom} (entrainement/installe_homr2.py)
set PYTHONUTF8=1
"%~dp0venv\Scripts\python.exe" -X utf8 -c "import sys; sys.path.insert(0, sys.argv.pop(1)); sys.argv = ['homr', '--no-title'] + sys.argv[1:]; from homr.main import main; main()" "%~dp0modele" %*
'''


def main():
    nom = sys.argv[1]
    source = LECTEURS / nom
    if not (source / 'homr' / 'main.py').exists():
        raise SystemExit(f'{source} : pas un lecteur exporté par entrainement/exporte.py')
    CIBLE.mkdir(parents=True, exist_ok=True)
    modele = CIBLE / 'modele'
    if modele.exists():
        shutil.rmtree(modele)
    shutil.copytree(source, modele, ignore=shutil.ignore_patterns('__pycache__'))
    venv = CIBLE / 'venv'
    if not (venv / 'Scripts' / 'python.exe').exists():
        subprocess.run(['uv', 'venv', '-p', '3.12', str(venv)], check=True)
    subprocess.run(['uv', 'pip', 'install', '-p', str(venv)] + PAQUETS, check=True)
    (CIBLE / 'homr2.cmd').write_text(LANCEUR.format(nom=nom), encoding='utf-8', newline='\r\n')
    (CIBLE / 'LISEZ-MOI.txt').write_text(
        f'Troisième lecteur des scans : homr (AGPL-3.0, https://github.com/liebharc/homr), code du modèle 465,\n'
        f'poids « {nom} » (chantier 01). Réinstaller : entrainement/installe_homr2.py {nom}\n', encoding='utf-8')
    print('installé :', CIBLE / 'homr2.cmd')


if __name__ == '__main__':
    main()
