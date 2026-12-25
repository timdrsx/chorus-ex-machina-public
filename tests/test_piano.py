"""Piano échantillonné (moteur/piano.npz) : hauteurs exactes, attaque à l'heure, touche relâchée, notes égales."""
from fractions import Fraction as F

import io
import wave

import numpy as np
import pytest

import api
from moteur import mixage

SR = mixage.SR
TMAP = float  # une noire par seconde


def _joue(hauteur, dur=2, transpose=0, n=5):
    return mixage.piano([{'t': F(1), 'dur': F(dur), 'pitch': hauteur}], TMAP, transpose, n * SR)


def _rms(x):
    return float(np.sqrt((x ** 2).mean()))


@pytest.mark.parametrize('hauteur', [48, 53, 55, 60, 62, 67, 69, 74, 79, 84])
def test_hauteur_au_temperament_des_voix(hauteur):
    x = _joue(hauteur)[int(1.05 * SR):int(2.9 * SR)]
    f0, N = 440 * 2 ** ((hauteur - 69) / 12), 2 ** 20
    S = np.abs(np.fft.rfft(x * np.hanning(len(x)), N))
    # hauteur entendue : les premiers partiels selon leur force (la fondamentale d'un do3 est 21 dB sous le deuxième)
    pics = []
    for k in range(1, 5):
        a, b = int(k * f0 * 0.97 * N / SR), int(k * f0 * 1.03 * N / SR)
        i = a + int(S[a:b].argmax())
        pics.append((i * SR / N / k, S[i]))
    mesure = np.average([f for f, _ in pics], weights=[p for _, p in pics])
    assert abs(1200 * np.log2(mesure / f0)) < 3


def test_attaque_a_l_heure_et_touche_relachee():
    for h in (40, 60, 76):
        x = _joue(h)
        assert not x[:SR].any()  # rien avant la note
        fort = np.argmax(np.abs(x) > 0.2 * np.abs(x).max()) / SR
        assert 1 <= fort < 1.012
        assert not x[int(3.6 * SR):].any()  # étouffée peu après la fin écrite
        fin = x[int(2.99 * SR):int(3.01 * SR)]
        assert np.abs(np.diff(fin)).max() < 0.1 * np.abs(x).max()  # sans claquement
    assert _joue(96)[int(3.1 * SR):int(3.5 * SR)].any()  # l'aigu d'un piano n'a pas d'étouffoirs


def test_note_coupee_par_la_fin_de_la_piste_et_transposition():
    assert len(_joue(60, dur=8, n=2)) == 2 * SR
    assert not _joue(60, n=1).any()
    assert np.array_equal(_joue(60, transpose=-12), _joue(48))


def test_notes_voisines_de_meme_force():
    f = [20 * np.log10(_rms(_joue(h, dur=1)[SR:int(1.5 * SR)])) for h in range(48, 85)]
    assert np.abs(np.diff(f)).max() < 5


def test_touche_servie_a_l_editeur():
    r = api.appelle('GET', '/api/piano/60.wav')
    with wave.open(io.BytesIO(r.corps())) as w:
        assert (w.getframerate(), w.getnframes()) == (SR, 4 * SR)
        son = np.frombuffer(w.readframes(4 * SR), '<i2') / 32767
    assert np.abs(son[:SR] - mixage._touche(60)[:SR]).max() < 1e-4 and 0.05 < np.abs(son).max() < 1
    assert api.appelle('GET', '/api/piano/12.wav').statut == 404
    assert max(np.abs(mixage._touche(h)).max() for h in range(21, 109)) < 1  # aucun WAV écrêté
