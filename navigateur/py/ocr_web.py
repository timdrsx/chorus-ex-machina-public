"""PP-OCR dans le navigateur (chantier 07) : la reconnaissance de lignes de texte du moteur
(appli/moteur/ocr_paroles.ppocr_lignes, PP-OCRv5 « latin », reconnaissance seule) calculée par onnxruntime-web.

Le moteur ne fait jamais de détection de texte : il découpe lui-même les zones à lire (metronome.lit_image : le signe
« = » et le nombre à sa droite, ou les lignes de texte au-dessus de la première portée ; ocr_paroles : les lignes de
paroles). Seul le calcul du réseau change de place ; le prétraitement (PIL) et le décodage CTC restent ceux du moteur,
en Python. Le module sert à tout ce qui appelle ocr_paroles.ppocr_lignes ou ppocr_decodeur (tempo écrit des PDF en
contours, vectoriel._tempo_image ; paroles et étiquettes des scans).

Le modèle est le même fichier que le moteur natif (prepare_modeles.py ppocr : livraisons/04/modeles/web/ppocr.onnx et
son alphabet ppocr.json). Il n'est téléchargé qu'au premier appel (synthese.mjs, chorusOcr.ppocr).

  installe(character, appel) : appel(x float32 [1, 3, 48, L]) -> probabilités float32 [1, colonnes, classes]
  installe_navigateur(character) : appel = globalThis.chorusOcr.ppocr (onnxruntime-web), attendu par run_sync (JSPI)
"""
from pathlib import Path

import numpy as np

# chemin fictif : la clé de la session dans ocr_paroles._SESSIONS (aucun fichier n'est lu en Python)
CHEMIN = Path('/travail/modeles/ppocr.onnx')


class SessionWeb:
    """Ce dont ocr_paroles.ppocr_lignes se sert d'une session onnxruntime : run(None, {'x': x})."""

    def __init__(self, appel):
        self.appel = appel

    def run(self, noms, feed, options=None):
        return [self.appel(np.ascontiguousarray(feed['x'], dtype=np.float32))]


def installe(character, appel, chemin=CHEMIN):
    """Branche PP-OCR sur appel ; character : la métadonnée « character » du modèle (une lettre par ligne)."""
    import importlib.util
    import sys
    import types
    from moteur import ocr_paroles
    # ocr_paroles._ppocr_session commence par « import onnxruntime » : dans une page qui lit sans chanter
    # (synthese_web.installe non appelé), une coquille vide suffit, la session étant déjà dans _SESSIONS
    if 'onnxruntime' not in sys.modules and importlib.util.find_spec('onnxruntime') is None:
        sys.modules['onnxruntime'] = types.ModuleType('onnxruntime')
    chemin = Path(chemin)
    ocr_paroles.PPOCR = chemin
    # même alphabet que ocr_paroles._ppocr_session : 0 = blanc, puis l'alphabet, puis l'espace
    ocr_paroles._SESSIONS[chemin] = (SessionWeb(appel), [''] + character.splitlines() + [' '])


def installe_navigateur(character):
    import js
    from pyodide.ffi import run_sync

    def appel(x):
        r = run_sync(js.chorusOcr.ppocr(x))
        return np.frombuffer(r.data.to_bytes(), dtype=np.float32).reshape([int(d) for d in r.dims])
    installe(character, appel)
