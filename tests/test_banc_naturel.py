"""Banc du naturel de la voix (essais/banc_naturel.py, chantier voix 0) : les mesures objectives voient ce qu'elles
prétendent voir, sur des sons fabriqués dont on connaît la courbe de hauteur. Sans voix ni modèle."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'essais'))
import banc_naturel as B  # noqa: E402

SR = B.SR16


def chante(notes, vibrato=0.0, taux=5.5, derive=0.0, duree=1.0):
    """Son voisé (dents de scie filtrées) : une note MIDI par seconde, vibrato (cents) et dérive lente (cents)."""
    t = np.arange(int(len(notes) * duree * SR)) / SR
    midi = np.repeat(notes, int(duree * SR)).astype(float)[:len(t)]
    cents = vibrato * np.sin(2 * np.pi * taux * t) + derive * np.sin(2 * np.pi * 0.7 * t)
    f = 440 * 2 ** ((midi + cents / 100 - 69) / 12)
    ph = 2 * np.pi * np.cumsum(f) / SR
    x = sum(np.sin(k * ph) / k for k in range(1, 8))
    return (0.3 * x / np.abs(x).max()).astype(np.float32)


def test_reglages_ligne_de_commande():
    assert B.lit_reglages('hauteur=modele,vibrato=0,glisse=0.05,respirations=false') == {
        'hauteur': 'modele', 'vibrato': 0, 'glisse': 0.05, 'respirations': False}
    assert B.lit_reglages(None) == {}


def test_auc():
    assert B.auc([3, 4, 5], [0, 1, 2]) == 1.0
    assert B.auc([0, 1], [2, 3]) == 0.0
    assert B.auc([1, 1], [1, 1]) == 0.5


def test_notes_trouvees_dans_la_courbe():
    x = chante([60, 62, 64, 65])
    f0 = __import__('verif_audio').yin(x.astype(np.float64))
    notes = B.notes_f0(f0)
    assert len(notes) == 4
    assert all(abs(np.nanmedian(f0[a:b]) - h) < 0.2 for (a, b), h in zip(notes, [60, 62, 64, 65]))


def test_vibrato_mesure():
    sans = B.mesures(chante([60, 64], duree=2.0))
    avec = B.mesures(chante([60, 64], vibrato=40, taux=5.5, duree=2.0))
    assert sans['vib_amp'] < 5 < avec['vib_amp']
    assert avec['vib_taux'] == pytest.approx(5.5, abs=0.4)
    assert np.isnan(sans['vib_taux'])


def test_derive_lente_mesuree():
    plat = B.mesures(chante([60, 64], duree=2.0))
    vivant = B.mesures(chante([60, 64], derive=25, duree=2.0))
    assert vivant['derive'] > plat['derive'] + 5


def test_tranches_sautent_les_silences():
    x = np.concatenate([chante([60] * 6), np.zeros(6 * SR, np.float32), chante([62] * 6)])
    assert B.tranches(x) == [(0, 6 * SR), (12 * SR, 18 * SR)]


def test_ecart_nul_pour_le_vrai_chant():
    vrai = {'a': [dict.fromkeys(B.RETENUES, 1.0), dict.fromkeys(B.RETENUES, 3.0)]}
    e = B.Etalon(vrai)
    assert e.ecart([dict.fromkeys(B.RETENUES, 2.0)]) == pytest.approx(0)
    assert e.ecart([dict.fromkeys(B.RETENUES, 4.0)]) == pytest.approx(2)  # interquartile de [1, 3] : 1


def test_part_des_notes_vibrees():
    """Un vibrato coupé doit se voir même quand le taux (non mesurable sans vibrato) manque."""
    assert B.mesures(chante([60, 64], duree=2.0))['part_vibrato'] == 0
    assert B.mesures(chante([60, 64], vibrato=40, duree=2.0))['part_vibrato'] == 1
