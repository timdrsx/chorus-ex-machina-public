"""Tests de l'arbitre et de la seconde lecture, sur des modèles fabriqués (pas de lecteur à lancer).

Usage : python -X utf8 essais/test_arbitre.py   (ou pytest essais/test_arbitre.py)
"""
import sys
from fractions import Fraction as F
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'appli'))
from moteur import arbitre, lecture  # noqa: E402


def _portee(hauteurs, score, lecteur):
    notes = [{'t': F(i), 'dur': F(1), 'pitch': h, 'mesure': 1, 'lecteur': lecteur} for i, h in enumerate(hauteurs)]
    return {'cle': 'F', 'armure': 0, 'notes': notes, 'silences': [], 'score': score}


def _modele(scores, lecteur):
    """Deux portées (hauteurs distinctes, pour l'appariement), une mesure ; « score » = note d'incohérence voulue."""
    return {'mesures': [{'n': 1, 'debut': F(0), 'duree': F(4), 'ts': [4, 4]}], 'alertes': [],
            'portees': [_portee([50, 52, 53, 55], scores[0], lecteur), _portee([40, 41, 43, 45], scores[1], lecteur)]}


def test_trois_lecteurs_garde_le_meilleur_remplacant():
    """Base audiveris (portée 1 notée 5), homr 2, homr465 3 : la portée 1 doit venir de homr, pas de homr465
    (qui n'est meilleur que la base), avec une seule entrée de journal."""
    indices = arbitre.indices_portee
    arbitre.indices_portee = lambda m, j, attendues: {'s': m['portees'][j]['score']}
    try:
        poids = {'s': 1.0, 'portees': 0.0, 'marge': 0.0}
        lus = {'audiveris': _modele((0, 5), 'audiveris'), 'homr': _modele((10, 2), 'homr'),
               'homr465': _modele((10, 3), 'homr465')}
        m, journal = arbitre.fusionne(lus, poids)
    finally:
        arbitre.indices_portee = indices
    assert journal['base'] == 'audiveris', journal
    assert journal['remplacees'] == [(1, 'homr', 1)], journal['remplacees']
    assert {n['lecteur'] for n in m['portees'][1]['notes']} == {'homr'}
    assert {n['lecteur'] for n in m['portees'][0]['notes']} == {'audiveris'}


def test_voix_absente_de_la_mesure_suivante():
    """Une voix 2 qui déborde de sa mesure, suivie d'une mesure à la seule voix 1 : makeTies plantait (KeyError)."""
    from music21 import meter, note, stream
    p = stream.Part()
    m1 = stream.Measure(number=1)
    m1.insert(0, meter.TimeSignature('4/4'))
    v1, v2 = stream.Voice(id='1'), stream.Voice(id='2')
    v1.append(note.Note('C5', quarterLength=4))
    v2.append(note.Note('A4', quarterLength=3))
    v2.append(note.Note('G4', quarterLength=2))
    m1.insert(0, v1)
    m1.insert(0, v2)
    m2 = stream.Measure(number=2)
    v = stream.Voice(id='1')
    v.append(note.Note('A4', quarterLength=4))
    m2.insert(0, v)
    p.append(m1)
    p.append(m2)
    lecture._voix_suivantes(list(p.getElementsByClass(stream.Measure)))
    p.makeTies(inPlace=True)
    assert sorted(x.id for x in m2.voices) == ['1', '2']


def test_couplets_sur_une_portee_deviennent_une_portee_a_part():
    """Refrain sur deux portées (systèmes 0 et 1), couplets sur la seule portée du haut (système 2) : les notes des
    couplets passent sur une troisième portée, celles du refrain restent."""
    def ev(m, h):
        return {'t': F(m - 1) * 4, 'dur': F(4), 'pitch': h, 'mesure': m}
    mesures = [{'n': i + 1, 'orig': i, 'num': str(i + 1)} for i in range(6)]
    portees = [{'nom': 'Piano', 'cle': 'G', 'armure': 0, 'notes': [ev(m, 67) for m in range(1, 7)], 'silences': []},
               {'nom': 'Piano', 'cle': 'F', 'armure': 0, 'notes': [ev(m, 48) for m in range(1, 5)], 'silences': []}]
    alertes = [{'mesure': '6', 'portee': 0, 'texte': 'mesure incomplète'}]
    lecture._separe_systemes(portees, mesures, [0, 0, 1, 1, 2, 2], alertes)
    assert len(portees) == 3
    assert [n['mesure'] for n in portees[0]['notes']] == [1, 2, 3, 4]
    assert [n['mesure'] for n in portees[2]['notes']] == [5, 6]
    assert portees[2]['cle'] == 'G' and alertes[0]['portee'] == 2


def test_introduction_sur_une_portee_reste_en_place():
    """Une introduction sur une portée avant le premier système complet ne bouge pas."""
    def ev(m, h):
        return {'t': F(m - 1) * 4, 'dur': F(4), 'pitch': h, 'mesure': m}
    mesures = [{'n': i + 1, 'orig': i, 'num': str(i + 1)} for i in range(4)]
    portees = [{'nom': 'Piano', 'cle': 'G', 'armure': 0, 'notes': [ev(m, 67) for m in range(1, 5)], 'silences': []},
               {'nom': 'Piano', 'cle': 'F', 'armure': 0, 'notes': [ev(m, 48) for m in range(3, 5)], 'silences': []}]
    lecture._separe_systemes(portees, mesures, [0, 0, 1, 1], [])
    assert len(portees) == 2


if __name__ == '__main__':
    for nom, f in list(globals().items()):
        if nom.startswith('test_'):
            f()
            print('ok', nom)
