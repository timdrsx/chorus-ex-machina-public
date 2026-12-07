"""Tests des corrections 47 à 51 du chantier 06c (n-olets, étiquettes, clé d'incipit) ; ils s'appuient sur la suite B2
(graveur.py, fixture lire) et échouent avec le moteur d'avant 06c (9561ae2)."""
from fractions import Fraction as F

import pytest

import graveur as G
from graveur import Mesure, Note as N


def test_triolet_noire_croche_ne_prend_pas_la_note_suivante(lire):
    # triolet de croches écrit noire + croche (deux objets sous le chiffre), puis une noire ordinaire : les trois objets
    # les plus proches du chiffre font 2 temps et demi, ce n'est pas un triolet ; le groupe est la noire et la croche
    m1 = Mesure([[[N(('A4',), F(1), nolet=3, hampe='haut'), N(('B4',), F(1, 2), nolet=3, hampe='haut'),
                   N(('C5',), F(1), hampe='haut'),
                   N(('G4',), F(1, 2), nolet=3, hampe='haut'), N(('A4',), F(1, 2), nolet=3, hampe='haut'),
                   N(('B4',), F(1, 2), nolet=3, hampe='haut'), N(('C5',), F(1), hampe='haut')]]])
    m2 = Mesure([[[N(('G4',), F(4))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def test_numero_de_mesure_en_italique_n_est_pas_un_triolet(lire):
    # Finale écrit le numéro de mesure en tête de système en Times italique, comme un chiffre de n-olet : posé avant la
    # première note, il n'est pas au-dessus d'un groupe
    croches = [N((h,), F(1, 2), hampe='haut') for h in ('G4', 'A4', 'B4', 'C5', 'B4', 'A4', 'G4', 'A4')]
    croches[0] = N(('G4',), F(1, 2), hampe='haut', annotations=((-4.0, -3.0, '3', 'tiit', 9.0),))
    # croches serrées (2,5 interlignes) : trois d'entre elles font un groupe assez étroit pour un triolet
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [Mesure([[croches]], largeur=20.0),
                                                                Mesure([[[N(('G4',), F(4))]]])])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


@pytest.mark.parametrize('police', ['VVUUVF+TimesNewRomanPS-BoldItalicMT',  # Finale, police incluse en partie (nom coupé par MuPDF)
                                    'CenturySchL-Ital'])               # LilyPond
def test_triolet_en_italique_au_nom_abrege(lire, police):
    from test_lecteur_nolets import triolet
    part = triolet(police, 'smufl')
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def test_initiales_d_un_nom_compose():
    from moteur import vectoriel as V
    assert V._abrev('A. T.', 'Alti et Ténors')
    assert V._abrev('A&T', 'Alti & Ténors')
    assert V._abrev('T/B', 'Ténors et Basses')
    assert not V._abrev('A. T.', 'Sopranes')
    assert not V._abrev('S. A.', 'Alti et Ténors')
    assert not V._abrev('A. T. B.', 'Alti et Ténors')


def test_etiquette_numero_garde_l_ordre():
    # « 5 » pour « Quinto » aux systèmes suivants : une étiquette sans lettre ne contredit pas l'ordre des portées
    from moteur import vectoriel as V
    noms = ['Canto', 'Alto', 'Quinto', 'Tenore', 'Basso']
    parties = [{'nom': n, 'etiquettes': {n}, 'notes': [], 'silences': [], 'cle': 'G'} for n in noms]
    idx = V._associe_parties(parties, [None] * 5, ['C.', 'A.', '5', 'T.', 'B.'], [])
    assert idx == [0, 1, 2, 3, 4] and len(parties) == 5


def test_cle_d_incipit_suivie_de_la_cle_moderne(lire, monkeypatch):
    # édition de musique ancienne : la clé d'origine (ici de fa) est gravée juste avant la clé moderne (de sol), sans
    # note entre les deux ; seule la seconde vaut
    glyphe = G._Page.glyphe

    def avec_incipit(self, sym, x, y, cachee=False):
        if sym == 'cle_sol':
            glyphe(self, 'cle_fa', x - 2.5 * G.SP, y - 2 * G.SP)
        return glyphe(self, sym, x, y, cachee)
    monkeypatch.setattr(G._Page, 'glyphe', avec_incipit)
    m1 = Mesure([[[N(('G4',), F(1)), N(('A4',), F(1)), N(('B4',), F(1)), N(('C5',), F(1))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, Mesure([[[N(('D5',), F(4))]]])])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
