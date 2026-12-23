"""La note lue garde le degré imprimé (7 par octave, do0 = 0) : un la♯ et un si♭ ont la même hauteur, pas le même degré."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N


def _degres(lire, nom, cle, *hauteurs):
    m = lire(G.Partition([G.Portee(nom, cle)], [G.Systeme([0], [Mesure([[[N((h,), F(2)) for h in hauteurs]]])])]))
    return [(n['pitch'], n['dia']) for n in m['portees'][0]['notes']]


def test_la_diese_n_est_pas_si_bemol(lire):
    assert _degres(lire, 'Soprano', 'G', 'A#4', 'Bb4') == [(70, 33), (70, 34)]


def test_degre_du_tenor_a_l_octave_chantee(lire):
    """Ténor en clé de sol simple : il sonne une octave plus bas, le degré aussi."""
    assert _degres(lire, 'Ténor', 'G', 'A4', 'C5') == [(57, 26), (60, 28)]
