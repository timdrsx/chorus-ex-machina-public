"""Site : phrases courtes au modèle de hauteur (synthese_web.Bruit.hauteur) et message d'une erreur du moteur de
calcul (garde.pour_choriste). Chantier 07b-hauteur."""
import sys
from pathlib import Path

import numpy as np
import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'navigateur' / 'py'))
sys.path.insert(0, str(RACINE / 'appli'))

import synthese_web  # noqa: E402
from moteur import garde  # noqa: E402

MODELE = RACINE / 'livraisons' / '04' / 'modeles' / 'web' / 'hauteur.onnx'


def test_tirage_pre_jamais_plus_court_que_le_modele():
    # phrase fredonnée sur « a » : SP AP a SP, 4 phonèmes ; le tirage de « /pre » a toujours la forme (1, 5)
    for n in range(1, 12):
        b = synthese_web.Bruit(0).hauteur(n, 50)
        assert b[synthese_web.BRUIT_H[0]].shape == (1, max(n, 5))
        assert b[synthese_web.BRUIT_H[1]].shape == (1, 1, 64, 50)


def test_tirage_pre_inchange_au_dela_de_quatre_phonemes():
    # au-delà de 4 phonèmes, mêmes tirages qu'avant la correction (un par phonème) : rendus déjà mesurés inchangés
    b = synthese_web.Bruit(3)
    rng = np.random.default_rng(3)
    for n, trames in [(5, 40), (9, 70), (6, 20)]:
        x = b.hauteur(n, trames)
        assert np.array_equal(x[synthese_web.BRUIT_H[0]], rng.random((1, n), dtype=np.float32))
        assert np.array_equal(x[synthese_web.BRUIT_H[1]], rng.standard_normal((1, 1, 64, trames), dtype=np.float32))


@pytest.mark.skipif(not MODELE.exists(), reason='modèles du site absents (livraisons/04/modeles/web)')
@pytest.mark.parametrize('phonemes', [3, 4, 5, 8])
def test_modele_de_hauteur_du_site_sur_phrase_courte(phonemes):
    ort = pytest.importorskip('onnxruntime')
    s = ort.InferenceSession(str(MODELE), providers=['CPUExecutionProvider'])
    rng = np.random.default_rng(0)
    n = 60
    durs = np.full(phonemes, n // phonemes)
    durs[-1] += n - durs.sum()
    feed = {'encoder_out': rng.standard_normal((1, phonemes, 384)).astype(np.float32),
            'ph_dur': durs[None].astype(np.int64), 'note_midi': np.array([[57., 57.]], np.float32),
            'note_dur': np.array([[30, 30]], np.int64), 'pitch': np.full((1, n), 57, np.float32),
            'expr': np.ones((1, n), np.float32), 'retake': np.ones((1, n), bool),
            'spk_embed': np.zeros((1, n, 384), np.float32), 'steps': np.array(2, np.int64),
            **synthese_web.Bruit(0).hauteur(phonemes, n)}
    assert s.run(['pitch_pred'], feed)[0].shape == (1, n)


def test_erreur_du_moteur_de_calcul_n_accuse_pas_la_partition():
    texte = ("JsException: Error: failed to call OrtRun(). ERROR_CODE: 1, ERROR_MESSAGE: [ONNXRuntimeError] : 1 : "
             "FAIL : Shape mismatch attempting to re-use buffer. {1,4} != {1,5}.")
    message, detail = garde.pour_choriste(texte, 'La génération', garde.GENERATION)
    assert "n'y est pour rien" in message and 'MusicXML' not in message
    assert detail == texte


def test_generation_imprevue_ne_conseille_pas_d_exporter():
    message, detail = garde.pour_choriste('KeyError: 3', 'La génération', garde.GENERATION)
    assert message.startswith('La génération a échoué') and 'MusicXML' not in message and detail == 'KeyError: 3'
    # la lecture garde son conseil
    assert 'MusicXML' in garde.pour_choriste('KeyError: 3')[0]


def test_manque_de_memoire_dit_comme_tel():
    # iPhone (2026-12-26) : « un cas imprévu s'est produit » n'aidait personne
    texte = 'JsException: Error: no available backend found. ERR: [wasm] RangeError: Out of memory'
    message, detail = garde.pour_choriste(texte, 'La génération', garde.GENERATION)
    assert 'mémoire' in message and detail == texte
