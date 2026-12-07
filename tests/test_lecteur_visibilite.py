"""Règle « Visibilité : test d'encre des têtes ; tracés hors découpe écartés ; copie de page masquée écartée seulement
si ≥ 20 caractères hors découpe ont un jumeau visible au même décalage »."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N, Silence as S
from moteur import vectoriel


def test_tete_sans_encre_ecartee(lire):
    # une voix masquée (rondes imprimées en blanc, sans hampe) sous des notes visibles : présente dans le texte du
    # PDF, absente de la page
    m1 = Mesure([[[N(('C5',), F(2), hampe='haut'), N(('D5',), F(2), hampe='haut')],
                  [N(('E4',), F(4), cachees=('E4',))]], [[N(('C3',), F(4))]]])
    m2 = Mesure([[[N(('E5',), F(1)), N(('E5',), F(1)), N(('D5',), F(2))]],
                 [[N(('G3',), F(4))], [N(('G2',), F(4), cachees=('G2',))]]])
    part = G.Partition([G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')], [G.Systeme([0, 1], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def piece_deux_systemes():
    s1 = [Mesure([[[N(('C5',), F(1), paroles={1: ('Al', 'begin')}), N(('D5',), F(1), paroles={1: ('le', 'middle')}),
                    N(('E5',), F(1), points=1, paroles={1: ('lu', 'end')}), N(('D5',), F(1, 2))]],
                  [[N(('C3',), F(2)), N(('G2',), F(2))]]]),
          Mesure([[[N(('C5',), F(2)), S(F(1)), N(('G4',), F(1))]], [[N(('E3',), F(4))]]])]
    s2 = [Mesure([[[N(('A4',), F(1), paroles={1: ('ia', 'single')}), N(('B4',), F(1)), N(('C5',), F(2))]],
                  [[N(('F2',), F(2)), N(('G2',), F(2))]]]),
          Mesure([[[N(('C5',), F(4))]], [[N(('C3',), F(4))]]])]
    return G.Partition([G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')], [G.Systeme([0, 1], s1), G.Systeme([0, 1], s2)])


def test_page_placee_deux_fois_lue_une_fois(tmp_path):
    part = piece_deux_systemes()
    source = G.grave(part, tmp_path / 'source.pdf')
    m_source = vectoriel.lire_modele(str(source))
    assert not G.ecarts(m_source, part), 'témoin : la page source doit déjà se lire juste'
    double = G.double_copie(source, tmp_path / 'double.pdf')
    m = vectoriel.lire_modele(str(double))
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert len(m['mesures']) == 4
