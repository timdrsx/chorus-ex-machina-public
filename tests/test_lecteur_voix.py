"""Règle « Voix : silences empilés un par voix ; pause = mesure entière ; voix « fondue » sans alerte »."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N, Silence as S


def test_silences_empiles_un_par_voix(lire):
    # deux voix sur une portée ; au 2e temps, les deux se taisent : deux soupirs l'un au-dessus de l'autre
    m1 = Mesure([[[N(('C5',), F(1)), S(F(1), decalage=1.5), N(('E5',), F(2))],
                  [N(('A4',), F(1)), S(F(1), decalage=-1.5), N(('G4',), F(2))]]])
    m2 = Mesure([[[N(('D5',), F(4))], [N(('B4',), F(4))]]])
    part = G.Partition([G.Portee('Femmes')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    au_temps_1 = sorted(s['voix'] for s in m['portees'][0]['silences'] if s['t'] == 1)
    assert au_temps_1 == ['1', '2']
    assert m['alertes'] == []


def test_pause_vaut_la_mesure_entiere(lire):
    # à 3/4, la pause (glyphe de la ronde) dure trois temps
    m1 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1)), N(('E5',), F(1))]], [[S(F(4), pause=True)]]])
    m2 = Mesure([[[N(('F5',), F(2), points=1)]], [[N(('F2',), F(2), points=1)]]])
    part = G.Partition([G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')], [G.Systeme([0, 1], [m1, m2])],
                       chiffrage=(3, 4))
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert m['alertes'] == []


def test_voix_fondue_sans_alerte(lire):
    # deux voix, puis à mi-mesure les deux se fondent sur une seule hampe (accord) : la voix du bas s'arrête là.
    # (pas dans la 1re mesure : une 1re mesure incomplète passe pour une anacrouse, sans alerte de toute façon)
    m1 = Mesure([[[N(('D5',), F(4))], [N(('B4',), F(4))]]])
    m2 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1)), N(('A4', 'E5'), F(2), hampe='haut')],
                  [N(('A4',), F(1)), N(('B4',), F(1))]]])
    m3 = Mesure([[[N(('D5',), F(4))], [N(('B4',), F(4))]]])
    part = G.Partition([G.Portee('Femmes')], [G.Systeme([0], [m1, m2, m3])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert m['alertes'] == []
