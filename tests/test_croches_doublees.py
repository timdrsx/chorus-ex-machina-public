"""Chantier R (défaut 1, un scan du réglage) : croches lues comme des doubles croches par homr. La voix manque
exactement la durée de ses doubles croches : elles sont doublées (`lecture.double_croches`). Garde-fou de tessiture
de `arbitre.durees_par_mesure` (défaut 2) : une note en plus chez l'autre lecteur hors de la tessiture de la portée
retenue (autre portée, voix entrelacée) fait refuser la mesure."""
import os
import sys
from fractions import Fraction as F
from pathlib import Path

APPLI = os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parent.parent / 'appli')
if APPLI not in sys.path:
    sys.path.insert(0, APPLI)

from moteur import arbitre, lecture  # noqa: E402
from test_arbitre_durees import durees, lecture as lecture_portee  # noqa: E402


def ev(t, dur, pitch=None, voix='1'):
    e = {'k': 'r' if pitch is None else 'n', 't': F(t), 'dur': F(dur), 'voix': voix}
    if pitch is not None:
        e['pitch'] = pitch
    return e


def resume(evts):
    return [(e['t'], e['dur'], e.get('pitch')) for e in evts]


def test_croches_finales_lues_doubles_croches():
    # soprano m. 6 d'un scan du réglage : fa♯ fa♯ si noires, do♯ ré croches, lues en doubles croches (3,5 temps)
    lu = [ev(0, 1, 66), ev(1, 1, 66), ev(2, 1, 71), ev(3, F(1, 4), 73), ev(F(13, 4), F(1, 4), 74)]
    assert resume(lecture.double_croches(lu, F(4))) == [
        (0, 1, 66), (1, 1, 66), (2, 1, 71), (3, F(1, 2), 73), (F(7, 2), F(1, 2), 74)]


def test_doubles_croches_au_milieu_les_suivantes_reculent():
    # ténor m. 7 : la noire, do♯ do♯ croches lues doubles, si blanche
    lu = [ev(0, 1, 69), ev(1, F(1, 4), 73), ev(F(5, 4), F(1, 4), 73), ev(F(3, 2), 2, 71)]
    assert resume(lecture.double_croches(lu, F(4))) == [
        (0, 1, 69), (1, F(1, 2), 73), (F(3, 2), F(1, 2), 73), (2, 2, 71)]


def test_vraies_doubles_croches_dans_une_mesure_pleine_inchangees():
    lu = [ev(0, 2, 66), ev(2, 1, 66), ev(3, F(1, 4), 64), ev(F(13, 4), F(1, 4), 62), ev(F(7, 2), F(1, 2), 61)]
    assert resume(lecture.double_croches(lu, F(4))) == resume(lu)


def test_manque_qui_ne_correspond_pas_inchange():
    # il manque une noire : doubler les doubles croches ne la comble pas
    lu = [ev(0, 1, 66), ev(1, 1, 66), ev(2, F(1, 4), 64), ev(F(9, 4), F(1, 4), 62)]
    assert resume(lecture.double_croches(lu, F(4))) == resume(lu)


def test_anacrouse_de_doubles_croches_inchangee():
    lu = [ev(0, F(1, 4), 64), ev(F(1, 4), F(1, 4), 62)]
    assert resume(lecture.double_croches(lu, F(1, 1))) == resume(lu)


def test_notes_en_plus_hors_tessiture_refusees():
    # Audiveris lit si si la (blanche, noire, noire) ; homr ajoute des notes d'une autre portée, bien plus bas
    juste = [(71, 1), (69, 1), (67, 1), (69, 1)]
    a = lecture_portee([juste, [(71, 2), (71, 1), (69, 1)]])
    h = lecture_portee([juste, [(71, 1), (50, F(1, 2)), (71, F(1, 2)), (69, 1), (48, 1)]])
    _, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    assert journal == []


def test_notes_en_plus_dans_la_tessiture_prises():
    # basse m. 2 d'un scan du réglage : 3 notes lues par Audiveris, 6 par homr, dans la tessiture de la portée
    juste = [(47, 1), (45, 1), (43, 1), (45, 1)]
    a = lecture_portee([juste, [(47, 2), (47, 1), (45, 1)]])
    six = [(47, 1), (47, F(1, 2)), (45, F(1, 2)), (43, 1), (43, F(1, 2)), (43, F(1, 2))]
    h = lecture_portee([juste, six])
    m, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    assert journal == [(0, 1, 'homr')]
    assert durees(m['portees'][0], 2) == [(p, F(d)) for p, d in six]


def test_mesure_a_plus_de_voix_refusee():
    # Autre scan : homr lit la portée en accords d'une seule voix, Audiveris en deux voix ; greffer une
    # mesure à deux voix couperait ensuite les lignes chantées
    juste = [(67, 2), (65, 2)]
    a = lecture_portee([juste, [(67, 2), (69, 2)]])
    h = lecture_portee([juste, [(67, 2), (69, 2)]])
    for t, hauteur in ((4, 66), (6, 68)):  # seconde voix, dans la tessiture
        h['portees'][0]['notes'].append({'t': F(t), 'dur': F(2), 'pitch': hauteur, 'voix': '2', 'mesure': 2,
                                         'paroles': {}, 'passage': 1})
    _, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    assert journal == []
    arbitre.MEMES_VOIX = False
    try:
        _, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    finally:
        arbitre.MEMES_VOIX = True
    assert journal == [(0, 1, 'homr')]
