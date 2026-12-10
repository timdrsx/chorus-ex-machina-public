"""PP-OCR du navigateur (chantier 07, navigateur/py/ocr_web.py) : le pont qui envoie le calcul du réseau ailleurs
(onnxruntime-web dans la page) rend au moteur exactement ce que rend sa propre session onnxruntime."""
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from conftest import RACINE
from moteur import ocr_paroles

sys.path.insert(0, str(RACINE / 'navigateur' / 'py'))
import ocr_web  # noqa: E402

pytestmark = pytest.mark.skipif(ocr_paroles.PPOCR is None,
                                reason='modèle PP-OCR absent (appli/outils/ppocr ou livraisons/05b/ppocr, hors git)')


def _ligne(texte):
    """Ligne de texte noir sur blanc, recadrée sur l'encre (comme les zones que découpe le moteur)."""
    try:
        police = ImageFont.truetype('DejaVuSans.ttf' if sys.platform != 'win32' else 'arial.ttf', 40)
    except OSError:
        police = ImageFont.load_default(size=40)
    im = Image.new('RGB', (600, 100), 'white')
    d = ImageDraw.Draw(im)
    d.text((20, 20), texte, fill='black', font=police)
    x0, y0, x1, y1 = d.textbbox((20, 20), texte, font=police)
    return im.crop((x0 - 6, y0 - 6, x1 + 6, y1 + 6))


@pytest.fixture
def pont(monkeypatch):
    """PP-OCR branché sur ocr_web avec, derrière l'appel, la vraie session du moteur ; rend (appels, chemin du
    modèle d'origine)."""
    origine = ocr_paroles.PPOCR
    sess, alphabet = ocr_paroles._ppocr_session()
    meta = sess.get_modelmeta().custom_metadata_map
    appels = []

    def appel(x):
        assert x.dtype == np.float32 and x.flags['C_CONTIGUOUS'] and x.shape[:3] == (1, 3, 48)
        appels.append(x.shape)
        return sess.run(None, {'x': x})[0]
    monkeypatch.setattr(ocr_paroles, 'PPOCR', ocr_paroles.PPOCR)
    monkeypatch.setattr(ocr_paroles, '_SESSIONS', dict(ocr_paroles._SESSIONS))
    ocr_web.installe(meta['character'], appel, chemin='/fictif/ppocr.onnx')
    assert ocr_paroles._SESSIONS[ocr_paroles.PPOCR][1] == alphabet
    return appels, origine


def test_memes_lettres_que_le_moteur(pont):
    images = [_ligne('= 90'), _ligne('Allegro = 72')]
    appels, origine = pont
    direct = ocr_paroles.ppocr_lignes(images, modele=origine)
    par_le_pont = ocr_paroles.ppocr_lignes(images)
    assert len(appels) == 2
    assert par_le_pont == direct
    assert '90' in ''.join(c for c, *_ in par_le_pont[0])
