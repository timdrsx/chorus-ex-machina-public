"""Règle « Glyphes ramenés à SMuFL » : chaque encodage de police musicale rencontré dans la base donne la même
lecture qu'une police SMuFL. Sonata (Finale, Sibelius) en Mac, Windows, zone F0xx et « Symbol décalé d'un cran » ;
MuseScore 2 (zone privée E1xx, taille nominale fausse) ; noms CFF de LilyPond ; point de Sibelius (0xAA, 0xF0AA,
0x2122 dans Opus Special)."""
from fractions import Fraction as F

import pytest

import graveur as G
from graveur import Mesure, Note as N, Silence as S


def piece(saveur):
    """Noires, croches à crochet, notes pointées, silence, accord en ronde, triolet, pause, deux couplets, dièse."""
    m1 = Mesure([[[N(('C5',), F(1), paroles={1: ('glo', 'begin'), 2: ('lux', 'single')}),
                   N(('D5',), F(1), paroles={1: ('ri', 'middle')}),
                   N(('E5',), F(1), points=1, paroles={1: ('a', 'end')}), N(('F5',), F(1, 2))]],
                 [[N(('C3',), F(2)), N(('G3',), F(2), points=0)]]])
    m2 = Mesure([[[N(('G4',), F(1, 2)), N(('A4',), F(1, 2)), N(('B4',), F(1)), S(F(1)), N(('F#5',), F(1))]],
                 [[N(('E3', 'C4'), F(4))]]])
    m3 = Mesure([[[N(('A4',), F(1, 2), nolet=3, hampe='haut'), N(('B4',), F(1, 2), nolet=3, hampe='haut'),
                   N(('C5',), F(1, 2), nolet=3, hampe='haut'), N(('D5',), F(2), points=1)]],
                 [[S(F(4), pause=True)]]], chiffrage=(4, 4))
    m4 = Mesure([[[N(('G4',), F(1, 2), hampe='haut'), N(('A4',), F(1, 2), hampe='haut'), N(('B4',), F(1, 2), hampe='haut'),
                   N(('C5',), F(1, 2), hampe='haut'), N(('D5',), F(2))]],
                 [[N(('G2',), F(1), points=1), N(('A2',), F(1, 2)), N(('B2',), F(2))]]])
    return G.Partition([G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')], [G.Systeme([0, 1], [m1, m2, m3, m4])],
                       saveur=saveur, nolet_texte='' if saveur == 'smufl' else 'tibi')


@pytest.mark.parametrize('saveur', sorted(G.SAVEURS))
def test_encodage_de_police_lu_comme_smufl(lire, saveur):
    part = piece(saveur)
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert m['alertes'] == []


def test_symbol_decale_est_bien_decale():
    """Garde-fou du test : la saveur « Symbol décalé » montre vraiment des caractères grecs (sinon elle ne prouve rien)."""
    codes = dict(G.SAVEURS['sonata_decale'].codes)
    grecs = [s for s, c in codes.items() if 0x370 <= c <= 0x3FF]
    assert {'crochet_haut', 'crochet_bas', 'bemol'} <= set(grecs)
    assert chr(codes['diese']) == '∀' and chr(codes['cle_fa']) == '>'


def test_musescore2_taille_nominale_fausse():
    """Garde-fou du test : la police MuseScore 2 est déclarée deux fois trop grande (dessin à moitié de l'em)."""
    assert G.SAVEURS['musescore2'].echelle == 0.5
