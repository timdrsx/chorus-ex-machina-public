"""Installe le lecteur de lignes de paroles (entrainement/ocr_crnn.py exporte) dans l'appli : appli/outils/ocr_paroles/.

Contenu : ocr_paroles.onnx (le réseau) et ocr_paroles.json (alphabet, hauteur des lignes, pas), copiés de
livraisons/05/ ; ocr_paroles.MODELE les trouve là en premier. Sans ce dossier ni livraisons/05/, l'appli relit les
paroles avec Tesseract « best » s'il est installé, sinon garde celles d'Audiveris. Hors git (appli/outils/ n'est pas
dans la liste blanche du .gitignore).

Usage : .venv/Scripts/python.exe -X utf8 entrainement/installe_ocr_paroles.py [dossier_source]
"""
import shutil
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SOURCE = RACINE / 'livraisons' / '05'
CIBLE = RACINE / 'appli' / 'outils' / 'ocr_paroles'


def main():
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE
    fichiers = [source / 'ocr_paroles.onnx', source / 'ocr_paroles.json']
    manque = [f for f in fichiers if not f.exists()]
    if manque:
        raise SystemExit(f'manque {manque} : entraîner puis exporter (entrainement/ocr_crnn.py entraine, exporte)')
    CIBLE.mkdir(parents=True, exist_ok=True)
    for f in fichiers:
        shutil.copy2(f, CIBLE / f.name)
    (CIBLE / 'LISEZ-MOI.txt').write_text(
        'Lecteur de lignes de paroles des scans (chantier 05) : réseau appris sur les PDF numériques du réglage.\n'
        'Réinstaller : entrainement/installe_ocr_paroles.py ; refaire : entrainement/lignes_paroles.py, '
        'entrainement/ocr_crnn.py entraine puis exporte.\n', encoding='utf-8')
    print('installé :', CIBLE / 'ocr_paroles.onnx')


if __name__ == '__main__':
    main()
