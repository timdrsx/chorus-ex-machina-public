"""Installe la reconnaissance de texte PP-OCRv5 « latin » (PaddleOCR, Apache-2.0 ; conversion ONNX de RapidOCR,
Apache-2.0) dans appli/outils/ppocr/, pour la relecture des paroles des scans (moteur/place_paroles.py).

Le modèle (7,9 Mo) est téléchargé depuis le dépôt de modèles de RapidOCR et vérifié par son empreinte SHA-256
(celle que publie RapidOCR 3.10.0, default_models.yaml). S'il est déjà dans livraisons/05b/ppocr/, il est copié.

Usage : python -X utf8 entrainement/installe_ppocr.py
"""
import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
NOM = 'latin_PP-OCRv5_rec_mobile.onnx'
URL = f'https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/{NOM}'
SHA256 = 'b20bd37c168a570f583afbc8cd7925603890efbcdc000a59e22c269d160b5f5a'
DEST = RACINE / 'appli' / 'outils' / 'ppocr' / NOM
LIVRAISON = RACINE / 'livraisons' / '05b' / 'ppocr' / NOM


def empreinte(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


if __name__ == '__main__':
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if DEST.exists() and empreinte(DEST) == SHA256:
        print('déjà installé :', DEST)
        sys.exit(0)
    if LIVRAISON.exists() and empreinte(LIVRAISON) == SHA256:
        shutil.copyfile(LIVRAISON, DEST)
    else:
        tmp = DEST.with_suffix('.part')
        urllib.request.urlretrieve(URL, tmp)
        if empreinte(tmp) != SHA256:
            tmp.unlink()
            sys.exit('empreinte SHA-256 inattendue : modèle refusé')
        tmp.replace(DEST)
    print('installé :', DEST)
