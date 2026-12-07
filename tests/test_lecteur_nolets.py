"""Règle « Chiffres de n-olet en police de texte » (Finale : Times gras italique ; Sibelius : Opus Text ; MuseScore :
Edwin italique) : un chiffre seul dans son bloc, sans autre texte sur la même ligne de base, fait un n-olet ; un
chiffre d'accord (« Do4 - 3 ») ou d'indication (« 3 fois ») n'en fait pas."""
from fractions import Fraction as F

import pytest

import graveur as G
from graveur import Mesure, Note as N


def triolet(police, saveur='smufl'):
    m1 = Mesure([[[N(('A4',), F(1, 2), nolet=3, hampe='haut'), N(('B4',), F(1, 2), nolet=3, hampe='haut'),
                   N(('C5',), F(1, 2), nolet=3, hampe='haut'), N(('D5',), F(1)), N(('E5',), F(2))]]])
    m2 = Mesure([[[N(('C5',), F(1)), N(('G4',), F(1, 2), nolet=3, hampe='haut'), N(('A4',), F(1, 2), nolet=3, hampe='haut'),
                   N(('B4',), F(1, 2), nolet=3, hampe='haut'), N(('C5',), F(2))]]])
    return G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2])], saveur=saveur, nolet_texte=police)


@pytest.mark.parametrize('police,saveur', [('tibi', 'sonata_windows'),          # Finale : Times-BoldItalic
                                           ('OpusTextStd', 'sibelius_aa'),     # Sibelius
                                           ('Edwin-Italic', 'smufl'),          # MuseScore
                                           ('', 'smufl')])                     # glyphe SMuFL de n-olet
def test_triolet_en_police_de_texte(lire, police, saveur):
    part = triolet(police, saveur)
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert m['alertes'] == []


def croches_annotees(annotations):
    """Huit croches sans n-olet ; un « 3 » italique au-dessus de la 2e, avec d'autres textes autour."""
    croches = [N((h,), F(1, 2), hampe='haut') for h in ('G4', 'A4', 'B4', 'C5', 'B4', 'A4', 'G4', 'A4')]
    croches[1] = N(('A4',), F(1, 2), hampe='haut', annotations=annotations)
    return G.Partition([G.Portee('Soprano')], [G.Systeme([0], [Mesure([[croches]]), Mesure([[[N(('G4',), F(4))]]])])])


def test_chiffre_d_accord_sur_la_ligne_n_est_pas_un_triolet(lire):
    # « Do4 - » puis un 3 italique isolé, sur la même ligne de base : chiffrage d'accord
    part = croches_annotees(((-4.0, -3.0, 'Do4 -', 'helv', 9.0), (0.4, -3.0, '3', 'tibi', 9.0)))
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def test_chiffre_dans_un_mot_n_est_pas_un_triolet(lire):
    part = croches_annotees(((0.0, -3.0, '3 fois', 'tibi', 9.0),))
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def test_chiffre_seul_au_dessus_des_croches_fait_un_triolet(lire):
    """Témoin des deux tests précédents : le même « 3 » italique, seul, est bien pris pour un n-olet (les croches
    voisines deviennent des croches de triolet, la mesure ne tombe plus juste)."""
    part = croches_annotees(((0.4, -3.0, '3', 'tibi', 9.0),))
    m = lire(part)
    assert G.ecarts(m, part), 'le chiffre seul aurait dû être lu comme un triolet'
