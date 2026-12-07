"""Chantier R (défaut 3, soliste d'un scan du réglage m. 16-18) : une bande de texte lue avec peu d'assurance (confiance
de 45 à 60) est gardée comme paroles si ses syllabes tombent sous les attaques de sa portée
(`place_paroles.bande_paroles`), même quand le lecteur de notes a perdu des attaques ; un texte qui ne suit pas les
notes reste écarté."""
import os
import sys
from pathlib import Path

APPLI = os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parent.parent / 'appli')
if APPLI not in sys.path:
    sys.path.insert(0, APPLI)

from moteur import place_paroles as P  # noqa: E402

IL = 20.0
G = {'interligne': IL}


def bande(xs, mots, conf):
    syl = [(m, x, 'single') for m, x in zip(mots, xs)]
    lettres = [(c, x, x + 8, conf) for m, x in zip(mots, xs) for c in m]
    return syl, lettres


def par(xs_att):
    # attaques en dixièmes d'interligne depuis le début du système (a = 0)
    return {'cle': [(x * 10 / IL, None) for x in xs_att]}


ATT = [100, 300, 500, 700, 900, 1100, 1300]
MOTS = ['tu', 'ab', 'scon', 'de', 'ab', 'scon', 'de', 'me', 'ca']


def test_bande_peu_sure_sous_les_notes_gardee():
    # 9 syllabes, 7 attaques seulement (notes perdues) : 4 syllabes posées pile sous des notes
    xs = [102, 205, 298, 410, 503, 610, 905, 1010, 1302]
    syl, lettres = bande(xs, MOTS, 50)
    assert P.bande_paroles(syl, lettres, par(ATT), 'cle', G, 0.0)


def test_bande_peu_sure_qui_ne_suit_pas_les_notes_ecartee():
    xs = [150, 240, 360, 450, 560, 640, 760, 850, 960]
    syl, lettres = bande(xs, MOTS, 50)
    assert not P.bande_paroles(syl, lettres, par(ATT), 'cle', G, 0.0)


def test_bande_tres_peu_sure_ecartee():
    xs = [102, 205, 298, 410, 503, 610, 905, 1010, 1302]
    syl, lettres = bande(xs, MOTS, 40)
    assert not P.bande_paroles(syl, lettres, par(ATT), 'cle', G, 0.0)


def test_bande_posee_mais_loin_des_notes_ecartee():
    # chaque syllabe trouve une attaque, mais à un interligne de distance (texte qui ne suit pas les notes)
    xs = [x + d for x, d in zip(ATT, (20, -20, 20, -20, 20, -20, 0))]
    syl, lettres = bande(xs, MOTS[:7], 50)
    assert not P.bande_paroles(syl, lettres, par(ATT), 'cle', G, 0.0)
