"""Règle « Piano sans nom : une portée sans étiquette rejoint la partie d'accompagnement de même clé »."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N


def test_piano_sans_nom_rejoint_sa_partie(lire):
    # 1er système : chœur (nommé, avec paroles) + piano sans nom ; 2e système : le piano seul, toujours sans nom
    portees = [G.Portee('Soprano', 'G'), G.Portee('Basse', 'F'), G.Portee('', 'G'), G.Portee('', 'F')]
    s1 = [Mesure([[[N(('C5',), F(2), paroles={1: ('Ky', 'begin')}), N(('D5',), F(2), paroles={1: ('ri', 'middle')})]],
                  [[N(('C3',), F(2), paroles={1: ('Ky', 'begin')}), N(('G2',), F(2), paroles={1: ('ri', 'middle')})]],
                  [[N(('E4', 'G4', 'C5'), F(4))]], [[N(('C3',), F(4))]]]),
          Mesure([[[N(('E5',), F(4), paroles={1: ('e', 'end')})]], [[N(('C3',), F(4), paroles={1: ('e', 'end')})]],
                  [[N(('G4', 'C5', 'E5'), F(4))]], [[N(('C2',), F(4))]]])]
    s2 = [Mesure([[[N(('F4', 'A4', 'C5'), F(4))]], [[N(('F2',), F(4))]]]),
          Mesure([[[N(('E4', 'G4', 'C5'), F(4))]], [[N(('C3',), F(4))]]])]
    part = G.Partition(portees, [G.Systeme([0, 1, 2, 3], s1), G.Systeme([2, 3], s2)])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
