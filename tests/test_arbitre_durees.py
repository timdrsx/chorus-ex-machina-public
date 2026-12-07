"""Chantier L (cause 3 a de l'inventaire d'un scan) : `arbitre.durees_par_mesure`. Une mesure dont la portée
retenue ne remplit pas le chiffrage est prise chez l'autre lecteur s'il la remplit avec les mêmes hauteurs ; sinon
rien ne bouge."""
import os
import sys
from fractions import Fraction as F
from pathlib import Path

APPLI = os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parent.parent / 'appli')
if APPLI not in sys.path:
    sys.path.insert(0, APPLI)

from moteur import arbitre  # noqa: E402


def lecture(mesures):
    """Une portée, des mesures 4/4 données comme listes de (hauteur, durée)."""
    notes, mes, t = [], [], F(0)
    for k, contenu in enumerate(mesures, 1):
        mes.append({'n': k, 'num': str(k), 'debut': t, 'duree': F(4), 'ts': (4, 4)})
        u = t
        for h, d in contenu:
            notes.append({'t': u, 'dur': F(d), 'pitch': h, 'voix': '1', 'mesure': k, 'paroles': {}, 'passage': 1})
            u += F(d)
        t += F(4)
    return {'mesures': mes, 'portees': [{'cle': 'G', 'armure': 2, 'notes': notes, 'silences': []}], 'alertes': []}


def durees(p, n):
    return [(x['pitch'], x['dur']) for x in sorted(p['notes'], key=lambda x: x['t']) if x['mesure'] == n]


JUSTE = [(71, 1), (71, 1), (71, 1), (73, F(1, 2)), (74, F(1, 2))]


def test_mesure_trop_pleine_prise_chez_l_autre_lecteur():
    # soprano m. 12 d'un scan du réglage : fa♯ blanche pointée, mi ré croches ; Audiveris lit la croche mi en blanche
    # (mesure 3 : le ré grave est dans la tessiture de la portée, garde-fou du chantier R)
    a = lecture([JUSTE, [(66, 3), (64, 2)], [(62, 4)]])
    h = lecture([JUSTE, [(66, 3), (64, F(1, 2)), (62, F(1, 2))], [(62, 4)]])
    m, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    assert journal == [(0, 1, 'homr')]
    assert durees(m['portees'][0], 2) == [(66, 3), (64, F(1, 2)), (62, F(1, 2))]
    assert durees(m['portees'][0], 1) == [(h_, F(d)) for h_, d in JUSTE]


def test_mesure_pleine_aux_memes_notes_gardee():
    # les deux lecteurs remplissent la mesure avec les mêmes notes : la lecture retenue reste
    a = lecture([JUSTE, [(66, 2), (64, 2)]])
    h = lecture([JUSTE, [(66, 3), (64, 1)]])
    _, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    assert journal == []


def test_autre_lecteur_d_autres_hauteurs_ignore():
    a = lecture([JUSTE, [(66, 3), (64, 2)]])
    h = lecture([JUSTE, [(60, 3), (59, F(1, 2)), (57, F(1, 2))]])
    _, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    assert journal == []


def test_autre_lecteur_qui_ne_remplit_pas_ignore():
    a = lecture([JUSTE, [(66, 3), (64, 2)]])
    h = lecture([JUSTE, [(66, 3), (64, F(1, 4)), (62, F(1, 4))]])
    _, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    assert journal == []


def test_mesure_pleine_avec_des_notes_perdues_prise_chez_l_autre():
    # soliste m. 16 d'un scan du réglage : ré noire, do♯ noire, si blanche ; Audiveris lit ré et do♯ en blanches
    a = lecture([JUSTE, [(74, 2), (73, 2)]])
    h = lecture([JUSTE, [(74, 1), (73, 1), (71, 2)]])
    m, journal = arbitre.durees_par_mesure(a, 'audiveris', {'audiveris': a, 'homr': h})
    assert journal == [(0, 1, 'homr')]
    assert durees(m['portees'][0], 2) == [(74, 1), (73, 1), (71, 2)]
