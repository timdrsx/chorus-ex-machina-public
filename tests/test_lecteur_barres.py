"""Règle « Barres : trait couvrant toutes les portées du système ; points de reprise ≠ points de durée ; chiffrage de
précaution en fin de système vaut pour le suivant »."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N, Silence as S

SATB2 = [G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')]


def test_barre_traversante_collee_a_une_note(lire):
    # fa5 (sur la ligne du haut, là où commence la barre) juste avant la barre : la barre touche la tête, mais elle
    # traverse tout le système, c'est bien une barre
    m1 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1)), N(('E5',), F(1)), N(('F5',), F(1), hampe='bas')]],
                 [[N(('C3',), F(2)), N(('E3',), F(2))]]], fin_serree=G.LARG_TETE + 0.1)
    m2 = Mesure([[[N(('E5',), F(2)), N(('D5',), F(2))]], [[N(('G3',), F(4))]]])
    part = G.Partition(SATB2, [G.Systeme([0, 1], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert len(m['mesures']) == 2


def test_points_de_reprise_ne_sont_pas_des_points_de_duree(lire):
    # si (ligne du milieu) en noire juste avant une barre de reprise : les deux points de reprise sont à sa hauteur
    # et à sa droite, comme un point de durée
    m1 = Mesure([[[N(('G4',), F(1)), N(('A4',), F(1)), N(('C5',), F(1)), N(('B4',), F(1), hampe='haut')]],
                 [[N(('G2',), F(4))]]], reprise_fin=True, fin_serree=G.LARG_TETE + 1.9)
    m2 = Mesure([[[N(('C5',), F(4))]], [[N(('C3',), F(4))]]])
    part = G.Partition(SATB2, [G.Systeme([0, 1], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert m['alertes'] == []


def test_chiffrage_de_precaution_vaut_pour_le_systeme_suivant(lire):
    s1 = [Mesure([[[N(('C5',), F(2)), N(('D5',), F(2))]], [[N(('C3',), F(4))]]]),
          Mesure([[[N(('E5',), F(4))]], [[N(('G2',), F(4))]]], precaution=(3, 4))]
    # second système : à 3/4 sans le réécrire
    s2 = [Mesure([[[N(('F5',), F(1)), N(('E5',), F(1)), N(('D5',), F(1))]], [[N(('B2',), F(2)), S(F(1))]]]),
          Mesure([[[N(('C5',), F(2), points=1)]], [[N(('C3',), F(2), points=1)]]])]
    part = G.Partition(SATB2, [G.Systeme([0, 1], s1), G.Systeme([0, 1], s2)])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert [x['ts'] for x in m['mesures']] == [[4, 4], [4, 4], [3, 4], [3, 4]]
