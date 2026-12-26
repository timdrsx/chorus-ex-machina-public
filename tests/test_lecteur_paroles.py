"""Règle « Paroles : syllabe la plus proche par attaque ; italiques = couplets ; récitation de psalmodie partagée »."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N


def test_syllabe_la_plus_proche_et_melisme(lire):
    # la 3e noire prolonge la syllabe précédente (mélisme) : elle n'a pas de syllabe, la 4e a la sienne
    m1 = Mesure([[[N(('C5',), F(1), paroles={1: ('Sei', 'begin')}), N(('D5',), F(1), paroles={1: ('gneur', 'end')}),
                   N(('E5',), F(1)), N(('D5',), F(1), paroles={1: ('pi', 'begin')})]]])
    m2 = Mesure([[[N(('C5',), F(1, 2), hampe='haut', paroles={1: ('tie', 'end')}), N(('B4',), F(1, 2), hampe='haut'),
                   N(('A4',), F(1), paroles={1: ('de', 'single')}), N(('G4',), F(2), paroles={1: ('nous', 'single')})]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def test_couplet_en_italique_sous_la_portee(lire):
    # deux portées serrées : le 2e couplet, en italique, est plus près de la portée du dessous que de la sienne ;
    # il reste une parole (même famille de police que le 1er couplet)
    m1 = Mesure([[[N(('C5',), F(1), paroles={1: ('O', 'single'), 2: ('Toi', 'single')}),
                   N(('D5',), F(1), paroles={1: ('ma', 'single'), 2: ('qui', 'single')}),
                   N(('E5',), F(2), paroles={1: ('joie', 'single'), 2: ('viens', 'single')})]],
                 [[N(('C3',), F(2)), N(('G2',), F(2))]]])
    m2 = Mesure([[[N(('D5',), F(4), paroles={1: ('Dieu', 'single'), 2: ('vers', 'single')})]], [[N(('G2',), F(4))]]])
    part = G.Partition([G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')], [G.Systeme([0, 1], [m1, m2])],
                       paroles_italiques=(2,))
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def test_recitation_de_psalmodie_partagee(lire):
    # deux voix ; une récitation (accord de têtes carrées sans hampe) porte une phrase entière, puis les voix
    # reprennent chacune leur note : l'accord est chanté par les deux voix, sans alerte
    recit = N(('G4', 'B4'), F(3), carree=True, paroles={1: ('Do', 'begin')}, suite=(('mi', 'middle'), ('nus', 'end')))
    m1 = Mesure([[[N(('C5',), F(2)), N(('D5',), F(2))], [N(('A4',), F(2)), N(('B4',), F(2))]]])
    m2 = Mesure([[[recit, N(('C5',), F(1), paroles={1: ('De', 'single')})],
                  [N(('G4',), F(3), trace=False), N(('A4',), F(1))]]], largeur=30)
    part = G.Partition([G.Portee('Femmes')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert m['alertes'] == []
    notes_recit = [n for n in m['portees'][0]['notes'] if n['t'] == 4]
    assert {n['pitch'] for n in notes_recit} == {67, 71}
    assert all(n['paroles'][1].get('suite') == [('mi', 'middle'), ('nus', 'end')] for n in notes_recit)


def test_mots_qui_ressemblent_a_des_indications(lire):
    # « ad » et « fois » seuls sont des paroles ; « ad lib. », « ad libitum », « a tempo » et « 2e fois » n'en sont pas
    def m(*mots):
        return Mesure([[[N(('C5',), F(1), paroles={1: (x, 'single')} if x else {}) for x in mots]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m('nos', 'ad', 'te', 'il'), m('a', 'trois', 'fois', 'saint')])])
    e = G.ecarts(lire(part), part)
    assert not e, '\n'.join(e)


def test_indications_sur_la_ligne_des_paroles(lire):
    for textes in (('ad', 'lib.'), ('Ad', 'libitum'), ('a', 'tempo'), ('2e', 'fois')):
        notes = [N(('C5',), F(1), paroles={1: (x, 'single')}) for x in ('nos', 'te')]
        notes += [N(('C5',), F(1), paroles={1: (x, 'single')}) for x in textes]
        part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [Mesure([[notes]])])])
        lues = [n['paroles'][1]['texte'] for n in lire(part)['portees'][0]['notes'] if n['paroles']]
        assert lues == ['nos', 'te'], textes
