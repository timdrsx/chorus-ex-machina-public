"""Chœur serré (« S A » / « T B ») qui passe à quatre portées sans aucun nom dans la marge, puis revient à deux (PDF de LilyPond) : les quatre portées sont les quatre pupitres, pas deux pupitres et deux voix nouvelles."""
from fractions import Fraction as F

import graveur as G
import pytest
from graveur import Mesure, Note as N
from moteur import lignes

SATB = ['Soprano', 'Alto', 'Ténor', 'Basse']


def _voix(*accords):
    return [[N(tuple(a.split()), F(1), paroles={1: ('la', 'single')}) for a in accords]]


def _piece(noms=('S A', 'T B'), tenor='F', serrees=None):
    sa, tb = serrees or (_voix('D4 B4', 'E4 C5', 'F4 D5', 'E4 C5'), _voix('D3 B3', 'E3 C4', 'F3 A3', 'E3 C4'))
    quatre = [_voix('D5', 'E5', 'F5', 'E5'), _voix('F4', 'G4', 'A4', 'G4'),
              _voix(*(('D4', 'C4', 'D4', 'C4') if tenor == 'F' else ('D5', 'C5', 'D5', 'C5'))), _voix('D3', 'C3', 'D3', 'C3')]
    portees = [G.Portee(noms[0], 'G'), G.Portee(noms[1], 'F')] + [G.Portee('', c) for c in ('G', 'G', tenor, 'F')]
    deux = [Mesure([sa, tb])] * 2
    return G.Partition(portees, [G.Systeme([0, 1], deux), G.Systeme([2, 3, 4, 5], [Mesure(quatre)] * 2),
                                 G.Systeme([0, 1], deux, etiquettes=False)])


@pytest.mark.parametrize('noms', [('S A', 'T B'), ('', '')])
def test_quatre_portees_sans_noms_sont_les_quatre_pupitres(lire, noms):
    part = _piece(noms)
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert [p['nom'] for p in m['portees'][2:]] == SATB
    pistes = lignes.toutes(m, lignes.structure_auto(m))
    assert list(pistes) == SATB
    alto = [e['pitch'] for e in pistes['Alto']['evts'] if e['pitch'] is not None]
    assert alto == [62, 64, 65, 64] * 2 + [65, 67, 69, 67] * 2 + [62, 64, 65, 64] * 2
    assert [p['nom'] for p in lignes.separe(m)[0]['portees']] == SATB


def test_troisieme_portee_en_cle_de_sol_ordinaire_rien_n_est_deduit(lire):
    """Peut-être trois voix de femmes et les hommes : la portée n'est pas celle des ténors."""
    assert 'Ténor' not in [p['nom'] for p in lire(_piece(tenor='G'))['portees']]


def test_deux_voix_seules_puis_quatre_portees(lire):
    """Deux portées sans nom à une seule voix (duo, soliste et basse) ne sont pas un chœur serré."""
    m = lire(_piece(('', ''), serrees=(_voix('D5', 'E5', 'F5', 'E5'), _voix('D3', 'E3', 'F3', 'E3'))))
    assert 'Alto' not in [p['nom'] for p in m['portees']]
