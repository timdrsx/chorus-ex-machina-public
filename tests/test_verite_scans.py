"""Chantier 08 : certification d'une mesure par deux lectures (réponses de Claude simulées, aucun appel) et
comparaison à une vérité qui n'a pas la mise en page du scan."""
import sys
from fractions import Fraction as F
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / 'essais'))
import verite_scans as V  # noqa: E402


def _reponse(*portees):
    """Une page d'un système : chaque portée est une liste de mesures, chaque mesure une liste de voix."""
    return {'systemes': [{'portees': [{'cle': 'G', 'mesures': [{'voix': v} for v in ms]} for ms in portees]}]}


def _juge(a, b):
    c = V.certifie(a, b)
    return [[(x['notes'], x['paroles']) for x in ms] for _, _, ms in c]


BONNE = ['C5:2[Ky-] D5:2[ri-]']


def test_deux_lectures_identiques_et_pleines_sont_certifiees():
    assert _juge(_reponse([BONNE, BONNE]), _reponse([BONNE, BONNE])) == [[(True, True)] * 2]


@pytest.mark.parametrize('autre, attendu', [
    (['C5:2[Ky-] E5:2[ri-]'], (False, True)),   # une hauteur : les paroles restent certifiées à part
    (['C5:3[Ky-] D5:1[ri-]'], (False, False)),  # une durée : l'attaque de la syllabe change aussi
    (['C5:2[Ky-] D5:2[ti-]'], (True, False)),   # une syllabe
    (['C5:2[Ky-|Chris-] D5:2[ri-]'], (True, False)),  # un couplet de plus
])
def test_un_desaccord_ne_retire_que_ce_qu_il_touche(autre, attendu):
    assert _juge(_reponse([BONNE, BONNE]), _reponse([autre, BONNE]))[0][0] == attendu


def test_mesure_incomplete_jamais_certifiee_meme_si_les_lectures_concordent():
    courte = ['C5:2[Ky-] D5:1[ri-]']
    r = _reponse([BONNE, courte], [BONNE, BONNE])
    assert [x[0] for x in _juge(r, r)[0]] == [True, False]


def test_nombre_de_portees_different_rien_n_est_certifie():
    assert V.certifie(_reponse([BONNE]), _reponse([BONNE], [BONNE])) == []


def test_nombre_de_mesures_different_la_portee_n_est_pas_certifiee():
    assert _juge(_reponse([BONNE, BONNE]), _reponse([BONNE]))[0] == [(False, False)] * 2


# --- comparaison à la partition jumelle ---------------------------------------------------------------------------

@pytest.fixture(scope='module')
def W():
    import os
    ici = os.getcwd()
    try:
        import banc_verite_vrais
    finally:
        os.chdir(ici)
    return banc_verite_vrais


def _lue(*notes, total=4, syl=(), liees=()):
    return {'notes': {(F(t), F(d), h) for t, d, h in notes}, 'liees': set(liees), 'syl': set(syl), 'totaux': [F(total)]}


def _vraie(*notes, duree=4, syl=(), n='1'):
    return {'notes': {(F(t), F(d), h) for t, d, h in notes}, 'syl': set(syl), 'n': n, 'duree': F(duree)}


def test_note_liee_dans_la_mesure_egale_la_note_fondue(W):
    lue = _lue((0, 2, 60), (2, 2, 60), liees=[(F(0), 60)])
    assert W.memes_notes(lue, _vraie((0, 4, 60)), 0)
    assert not W.memes_notes(dict(lue, liees=set()), _vraie((0, 4, 60)), 0)


def test_levee_completee_par_du_silence_mais_jamais_une_mesure_pleine(W):
    assert W.memes_notes(_lue((0, 1, 60), total=1), _vraie((3, 1, 60)), 0)
    assert not W.memes_notes(_lue((0, 1, 60), total=4), _vraie((3, 1, 60)), 0)


def test_portee_serree_comparee_a_la_reunion_des_voix(W):
    vrai = {k: [_vraie((0, 4, h))] for k, h in enumerate((72, 67, 60, 48))}
    lues = [[{'notes': True, 'paroles': True, 'A': _lue((0, 4, 72), (0, 4, 67))}],
            [{'notes': True, 'paroles': True, 'A': _lue((0, 4, 60), (0, 4, 47))}]]
    c, ecarts = W.juge_vrai(lues, vrai)
    assert (c['notes_certifiees'], c['notes_justes']) == (2, 1)
    assert [e[:3] for e in ecarts] == [(1, '1', 'notes')]


def test_systeme_place_d_un_bloc_garde_la_mesure_fausse(W):
    """Une mesure mal lue au milieu d'un système reste jugée : elle n'est pas écartée faute de ressemblance."""
    vraies = [{0: _vraie((0, 4, h))} for h in (60, 62, 64, 65)]
    systeme = [[_lue((0, 4, h))] for h in (62, 71, 65)]
    assert W.place_systemes([systeme], vraies) == [1]
    assert W.place_systemes([[[_lue((0, 4, 70))]]], vraies) == [None]


def test_verite_recoupee_aux_barres_du_scan(W):
    vraies = [{0: _vraie((0, 4, 60), (4, 4, 62), duree=8, syl=[(F(4), 'ri')])}]
    out = W.recoupe(vraies, [[[_lue((0, 4, 60))], [_lue((0, 4, 62))]]])
    assert [m[0]['notes'] for m in out] == [{(0, 4, 60)}, {(0, 4, 62)}]
    assert out[1][0]['syl'] == {(F(0), 'ri')}
    assert W.recoupe(vraies, [[[_lue((0, 4, 60))]]]) is vraies
