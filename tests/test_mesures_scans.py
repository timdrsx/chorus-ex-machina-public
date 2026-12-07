"""Règle « une mesure lue sur un scan ne déborde pas son chiffrage » (`lecture.recale_mesures`, chantier K) : la
durée d'une mesure du modèle est celle de sa portée la plus longue, si bien qu'une seule voix trop longue (noire lue
blanche, silence en trop) donnait un silence non écrit à toutes les autres. Quand une portée remplit exactement le
chiffrage, les portées plus longues y sont ramenées ; sinon (changement de chiffrage non lu) rien ne bouge. Les
fichiers MusicXML exacts (logiciels de gravure) ne sont jamais retouchés."""
import os
import sys
from fractions import Fraction as F
from pathlib import Path

APPLI = os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parent.parent / 'appli')
if APPLI not in sys.path:
    sys.path.insert(0, APPLI)

from music21 import meter, note, stream  # noqa: E402

from moteur import lecture  # noqa: E402


def ev(t, dur, pitch=None, voix='1'):
    e = {'k': 'r' if pitch is None else 'n', 't': F(t), 'dur': F(dur), 'voix': voix}
    if pitch is not None:
        e['pitch'] = pitch
    return e


def resume(evts):
    return [(float(e['t']), float(e['dur']), e.get('pitch')) for e in evts]


def test_silence_de_fin_raccourci():
    # blanche, silence de 3 temps : 5 temps
    assert resume(lecture.recale_voix([ev(0, 2, 60), ev(2, 3)], F(4))) == [(0, 2, 60), (2, 2, None)]


def test_note_trop_longue_reduite_de_moitie():
    # la, la, sol en blanche, noire, blanche : la dernière blanche est une noire
    out = lecture.recale_voix([ev(0, 2, 69), ev(2, 1, 69), ev(3, 2, 67)], F(4))
    assert resume(out) == [(0, 2, 69), (2, 1, 69), (3, 1, 67)]


def test_cinq_noires_dans_un_4_4():
    # aucune note n'est perdue : les deux dernières deviennent des croches
    out = lecture.recale_voix([ev(k, 1, 60 + k) for k in range(5)], F(4))
    assert [e['pitch'] for e in out] == [60, 61, 62, 63, 64]
    assert lecture._fin(out) == 4


def test_silence_interieur_enleve_si_les_notes_ne_suffisent_pas():
    # croches et silence de 2 temps au milieu : rien à réduire de moitié (croches), le silence part
    evts = [ev(F(k, 2), F(1, 2), 60) for k in range(4)] + [ev(2, 2)] + [ev(4 + F(k, 2), F(1, 2), 62) for k in range(2)]
    out = lecture.recale_voix(evts, F(4))
    assert lecture._fin(out) == 4
    assert sum(1 for e in out if e['k'] == 'n') == 6


def _partition(longueurs, chemin):
    """Deux portées en 4/4 ; la mesure 1 de la portée k contient des noires sur longueurs[k] temps."""
    sc = stream.Score()
    for k, lg in enumerate(longueurs):
        p = stream.Part()
        p.partName = f'P{k}'
        m = stream.Measure(number=1)
        m.insert(0, meter.TimeSignature('4/4'))
        for i in range(lg):
            m.append(note.Note(60 + i))
        p.append(m)
        m2 = stream.Measure(number=2)
        m2.append(note.Note(72, quarterLength=4))
        p.append(m2)
        sc.insert(0, p)
    sc.write('musicxml', fp=str(chemin), makeNotation=False)
    return chemin


def test_scan_mesure_ramenee_au_chiffrage(tmp_path):
    x = _partition([4, 5], tmp_path / 'a.musicxml')
    m = lecture.lire_musicxml(x, 'omr', reprises=False)
    assert [me['duree'] for me in m['mesures']] == [4, 4]
    assert m['mesures'][1]['debut'] == 4
    # la voix trop longue garde ses cinq notes, dans la mesure 1
    assert len([n for n in m['portees'][1]['notes'] if n['mesure'] == 1]) == 5
    assert max(n['t'] + n['dur'] for n in m['portees'][1]['notes'] if n['mesure'] == 1) == 4
    # l'alerte de mesure trop pleine (indice de l'arbitre) reste sur la portée fautive
    assert any(a['portee'] == 1 and 'trop pleine' in a['texte'] for a in m['alertes'])
    # aussi pour la lecture de l'appli
    m = lecture.lire_musicxml(x, 'Scan (reconnaissance optique)', reprises=False)
    assert [me['duree'] for me in m['mesures']] == [4, 4]


def test_fichier_exact_jamais_retouche(tmp_path):
    x = _partition([4, 5], tmp_path / 'a.musicxml')
    m = lecture.lire_musicxml(x, 'MusicXML', reprises=False)
    # durées écrites gardées (le fil propre à chaque partie s'en charge, voir lire_musicxml)
    assert [n['dur'] for n in m['portees'][1]['notes']][:5] == [1] * 5
    assert not any('chiffrage' in a['texte'] for a in m['alertes'])


def test_aucune_portee_au_chiffrage_rien_ne_bouge(tmp_path):
    # toutes les portées font 5 temps : chiffrage non lu, la mesure reste à 5
    x = _partition([5, 5], tmp_path / 'a.musicxml')
    m = lecture.lire_musicxml(x, 'omr', reprises=False)
    assert m['mesures'][0]['duree'] == 5


def test_scan_sans_fil_propre_par_partie(tmp_path):
    # mesures de 5 et 3 temps sur une portée, 4 et 4 sur l'autre (mêmes totaux) : pour un export capella, chaque
    # partie garde son temps ; pour un scan, c'est une durée mal lue, la mesure 2 commence au même instant partout
    sc = stream.Score()
    for longueurs in ((4, 4), (5, 3)):
        p = stream.Part()
        for k, lg in enumerate(longueurs):
            m = stream.Measure(number=k + 1)
            if k == 0:
                m.insert(0, meter.TimeSignature('4/4'))
            for i in range(lg):
                m.append(note.Note(60 + 10 * k + i))
            p.append(m)
        sc.insert(0, p)
    x = tmp_path / 'b.musicxml'
    sc.write('musicxml', fp=str(x), makeNotation=False)
    m = lecture.lire_musicxml(x, 'omr', reprises=False)
    assert min(n['t'] for n in m['portees'][1]['notes'] if n['pitch'] >= 70) == 4
    m = lecture.lire_musicxml(x, 'MusicXML', reprises=False)
    assert min(n['t'] for n in m['portees'][1]['notes'] if n['pitch'] >= 70) == 5


def _mesures(*durees, ts=(4, 4)):
    return {'mesures': [{'duree': F(d), 'ts': list(ts)} for d in durees]}


def test_greffe_sur_les_mesures_d_audiveris_sauf_si_elles_coupent():
    # homr gagne la page : ses portées vont sur les mesures d'Audiveris, même si une mesure de homr déborde (durée
    # mal lue) ou si ses mesures sont plus courtes (rien n'est coupé)
    assert lecture.grille_commune(_mesures(4, 5, 4), _mesures(4, 4, 4))
    assert lecture.grille_commune(_mesures(3, 3, 3, ts=(6, 8)), _mesures(F(9, 2), F(9, 2), F(9, 2), ts=(9, 8)))
    # 9/8 lu 6/8 par Audiveris : ses mesures de 3 noires couperaient un tiers des notes de homr
    assert not lecture.grille_commune(_mesures(F(3, 2), F(9, 2), F(9, 2), ts=(9, 8)), _mesures(3, 3, 3, ts=(6, 8)))
    # nombre de mesures différent
    assert not lecture.grille_commune(_mesures(4, 4), _mesures(4, 4, 4))
