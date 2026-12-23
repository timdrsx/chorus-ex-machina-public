"""Mesure à une seule voix dont les hampes changent de sens : une seule étiquette de voix, sans quoi la partition affichée
montre deux voix complétées de silences inventés."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N, Silence as S

from moteur import lignes


def _voix(lire, *notes):
    m = lire(G.Partition([G.Portee('Soprano', 'G')], [G.Systeme([0], [Mesure([[list(notes)]])])]))
    return m, [n['voix'] for n in m['portees'][0]['notes'] + m['portees'][0]['silences']]


def test_hampes_melees(lire, tmp_path):
    m, voix = _voix(lire, N(('B4',), F(2), hampe='bas'), N(('A4',), F(2), hampe='haut'))
    assert voix == ['1', '1']
    lignes.musicxml_portees(m, tmp_path / 'o.musicxml')
    assert '<rest' not in (tmp_path / 'o.musicxml').read_text(encoding='utf-8')


def test_hampes_toutes_en_bas(lire):
    """La voix du bas d'une portée partagée qui chante seule garde son étiquette, silences compris."""
    assert _voix(lire, N(('B4',), F(2), hampe='bas'), S(F(1)), N(('C5',), F(1), hampe='bas'))[1] == ['2', '2', '2']


def test_ronde_tenue_sur_des_noires(lire):
    """Portée partagée : la voix du haut tient une ronde, sans hampe, sur un soupir et trois noires de la voix du bas."""
    m = lire(G.Partition([G.Portee('T B', 'F')], [G.Systeme([0], [Mesure([[
        [N(('F3',), F(4))], [S(F(1), decalage=-3), *(N((h,), F(1), hampe='bas') for h in ('F3', 'F3', 'Eb3'))]]])])]))
    ligne = lignes.toutes(m, [dict(s, chante=True) for s in lignes.structure_auto(m)])
    assert {n['pitch']: n['voix'] for n in m['portees'][0]['notes'] if n['dur'] == 1} == {53: '2', 51: '2'}
    assert {n['voix'] for n in m['portees'][0]['notes'] if n['dur'] == 4} == {'1'} and ligne
