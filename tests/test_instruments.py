"""Instruments (portées non chantées) joués au piano, moins forts que les voix."""
import json
from fractions import Fraction as F

import numpy as np

import api
from moteur import lecture, lignes, mixage
from test_lecteur_repetition import SR, _note, _silence, _xml, genere  # noqa: F401 (fixture)

CHOEUR = [('', _silence(4)), ('', ''.join(_note('C', 1, texte='la') for _ in range(4)))]
JEU = [('', ''.join(_note('E', 1) for _ in range(4)))] * 2


def _repere(P):
    return json.loads((P.dir / 'pistes' / 'lecteur' / 'repere.json').read_text(encoding='utf-8'))


def _rms(x):
    return float(np.sqrt((x ** 2).mean()))


def test_piano_joue_dans_le_tutti_pas_dans_la_voix_seule(genere):
    P, sons = genere({'Soprano': CHOEUR, 'Piano': JEU}, metronome='aucun')
    assert list(P.lignes()) == ['Soprano']  # le piano n'a pas de piste chantée
    tutti, avec, seule = (x for x, _ in sons[:3])
    rep = _repere(P)
    # l'introduction du piano est rendue, la voix entre à la seconde mesure
    assert [m['debut'] for m in rep['mesures']] == [0.6, 4.6]
    intro = slice(int(0.7 * SR), int(4 * SR))
    assert _rms(avec[intro]) > 0 and _rms(tutti[intro]) > 0
    # « seule » : pas de piano. Le faux chant sonne partout : on compare aux voix du lecteur
    voix, piano = sons[3][0][:, 0], sons[4][0][:, 0]
    k = float(voix @ seule[:, 0] / (voix @ voix))
    assert np.abs(voix * k - seule[:, 0]).max() < 1e-3
    assert [(v['nom'], v.get('instruments', False)) for v in rep['voix']] == [('Soprano', False), (mixage.INSTRUMENTS, True)]
    # 6 dB sous la voix
    niveau = lambda x: _rms(x[np.abs(x) > 1e-3])
    assert abs(20 * np.log10(niveau(piano) / niveau(voix)) + 6) < 0.5


def test_instruments_coupes(genere):
    P, sons = genere({'Soprano': CHOEUR, 'Piano': JEU}, metronome='aucun', instruments_db=None)
    rep = _repere(P)
    assert len(rep['voix']) == 1 and rep['mesures'][0]['debut'] is None  # introduction muette : sautée comme avant
    P.maj_reglages({'instruments_db': -6})
    assert P.instruments()
    del P.etat['reglages']['instruments_db']  # projet d'avant ce réglage
    assert P.instruments()
    P.etat['structure'][1]['piano'] = False  # portée que l'utilisateur fait taire
    assert P.instruments() == []


def _partition(*portees):
    return {'portees': [dict({'instrument': '', 'armure': 0}, **p) for p in portees]}


def _n(t, dur, pitch, **k):
    return dict({'t': F(t), 'dur': F(dur), 'pitch': pitch}, **k)


ST = [{'index': 0, 'chante': True}, {'index': 1, 'chante': False}]


def test_liaison_doublure_percussion():
    voix = {'nom': 'Soprano', 'notes': []}
    piano = {'nom': 'Piano', 'notes': [_n(0, 4, 60), _n(0, 2, 60), _n(4, 2, 60, liee=True), _n(6, 1, 60)]}
    assert lignes.instruments(_partition(voix, piano), ST) == [_n(0, 6, 60), _n(6, 1, 60)]
    assert lignes.instruments(_partition(voix, dict(piano, nom='Percussions')), ST) == []


def test_instruments_transpositeurs():
    def joue(nom, armure, choeur=-1, **k):
        p = _partition({'nom': 'Soprano', 'notes': [], 'armure': choeur}, {'nom': nom, 'notes': [_n(0, 1, 60)], 'armure': armure, **k})
        return next((n['pitch'] for n in lignes.instruments(p, ST)), None)
    assert joue('Trompette', 1) == 58  # si♭ : deux quintes de plus que le chœur
    assert joue('Cor', 0) == 53
    assert joue('Trompette', -1) == 60  # écrite en sons réels
    assert joue('Piano', -1) == 60
    assert joue('Ténors (en fa)', 0) is None  # ton inexpliqué : se tait plutôt que de sonner faux
    assert joue('Trompette', 1, transposition=-14) == 46  # ce que dit le MusicXML l'emporte


def test_transposition_du_musicxml(tmp_path):
    xml = _xml({'Soprano': CHOEUR, 'Clarinette': JEU, 'Trompette': JEU}).decode()
    a, b, c = xml.partition('<part id="P2">')
    c = c.replace('</attributes>', '<transpose><chromatic>-2</chromatic></transpose></attributes>', 1)
    f = tmp_path / 'a.musicxml'
    f.write_text(a + b + c, encoding='utf-8')
    part = lecture.lire_musicxml(f, 'musicxml')
    assert [p.get('transposition') for p in part['portees']] == [None, -2, None]
    assert {n['pitch'] for n in part['portees'][1]['notes']} == {64}  # l'éditeur garde la note écrite
    st = lignes.structure_auto(part)
    assert {n['pitch'] for n in lignes.instruments(part, st)} == {62, 64}
