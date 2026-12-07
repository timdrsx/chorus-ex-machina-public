"""Règle « Portées : 5 lignes équidistantes (tolérance 25 % de l'interligne), recherche tolérant les traits
intercalés »."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N, Silence as S


def piece(**reglages):
    m1 = Mesure([[[N(('E4',), F(1)), N(('G4',), F(1)), N(('B4',), F(1)), N(('D5',), F(1))]],
                 [[N(('G2',), F(2)), N(('B2',), F(2))]]])
    m2 = Mesure([[[N(('F5',), F(2)), S(F(1)), N(('C5',), F(1))]], [[N(('D3',), F(4))]]])
    return G.Partition([G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')], [G.Systeme([0, 1], [m1, m2])], **reglages)


def test_portee_aux_lignes_inegales_dans_la_tolerance(lire):
    # écarts successifs 1,12 / 0,88 / 1,12 / 0,88 interligne : moins de 25 % d'écart à l'interligne moyen
    part = piece(lignes_irregulieres=(0, 0.12, 0, 0.12, 0))
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def test_trait_intercale_entre_les_lignes(lire):
    part = piece(trait_intercale=True)
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
