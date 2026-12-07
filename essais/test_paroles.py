"""Tests de la lecture des paroles des scans sur de petits MusicXML fabriqués (pas de lecteur à lancer).

Usage : python -X utf8 essais/test_paroles.py   (ou pytest essais/test_paroles.py)
"""
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'appli'))
from moteur import lecture, paroles_scan  # noqa: E402


def _note(step, duree, paroles=None, y=None, number='1'):
    ly = ''
    if paroles:
        pos = f' default-y="{y}"' if y is not None else ''
        ly = f'<lyric number="{number}"{pos}><syllabic>single</syllabic><text>{paroles}</text></lyric>'
    return (f'<note default-x="10"><pitch><step>{step}</step><octave>4</octave></pitch><duration>{duree}</duration>'
            f'<voice>1</voice><type>quarter</type><staff>1</staff>{ly}</note>')


def _partition(mesures, divisions='0'):
    corps = ''
    for k, notes in enumerate(mesures):
        attrs = (f'<attributes><divisions>{divisions}</divisions>'
                 + ('<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef>'
                    if k == 0 else '') + '</attributes>')
        corps += f'<measure number="{k + 1}" width="200">{attrs}{notes}</measure>'
    return ('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="4.0"><part-list>'
            '<score-part id="P1"><part-name>Soprano</part-name></score-part></part-list>'
            f'<part id="P1">{corps}</part></score-partwise>')


def _lit(xml_texte):
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / 'audiveris.musicxml', Path(tmp) / 'lu.musicxml'
        src.write_text(xml_texte, encoding='utf-8')
        lecture.regroupe_parties(src, out)
        return lecture.lire_musicxml(out, 'omr', reprises=False), ET.parse(out).getroot()


def test_divisions_a_zero():
    """Audiveris écrit parfois <divisions>0</divisions> : plus de division par zéro (paroles_depuis_textes), la
    valeur précédente de la partie (1 au début) est gardée, et les paroles prises pour du texte sont posées."""
    texte = ('<direction placement="below"><direction-type><words default-y="-60">Al-le-lu-ia</words>'
             '</direction-type><staff>1</staff></direction>')
    m, root = _lit(_partition([texte + ''.join(_note(s, 1) for s in 'CDEF'), ''.join(_note(s, 1) for s in 'GABC')]))
    assert [a.findtext('divisions') for a in root.iter('attributes') if a.find('divisions') is not None] == ['1', '1']
    notes = sorted(m['portees'][0]['notes'], key=lambda n: n['t'])
    assert len(m['mesures']) == 2 and len(notes) == 8
    assert [n['paroles'].get(1, {}).get('texte') for n in notes[:4]] == ['Al', 'le', 'lu', 'ia']


def test_divisions_gardent_la_valeur_precedente():
    racine = ET.fromstring(_partition([_note('C', 4), _note('D', 4)], divisions='4'))
    racine.findall('.//divisions')[1].text = '0'
    assert lecture.repare_divisions(racine) == 1
    assert [d.text for d in racine.iter('divisions')] == ['4', '4']


def test_couplets_renumerotes_par_hauteur():
    """Une ligne parasite (une syllabe, numéro 1, moins du quart des lignes de 5 syllabes) au-dessus des paroles
    est retirée, et les couplets 2 et 3 d'Audiveris deviennent 1 et 2, de haut en bas."""
    notes = (_note('C', 1, 'mf', -70, '1')
             + ''.join(_note(s, 1, f'a{s}', -100, '2') for s in 'DEFGA')
             + ''.join(_note(s, 1, f'b{s}', -130, '3') for s in 'BCDEF'))
    racine = ET.fromstring(_partition([notes], divisions='1'))
    paroles_scan.renumerote_couplets(racine)
    lus = [(ly.get('number'), ly.findtext('text')) for ly in racine.iter('lyric')]
    assert ('1', 'mf') not in lus and ('2', 'mf') not in lus
    assert {t for n, t in lus if n == '1'} == {f'a{s}' for s in 'DEFGA'}
    assert {t for n, t in lus if n == '2'} == {f'b{s}' for s in 'BCDEF'}


if __name__ == '__main__':
    for nom, f in list(globals().items()):
        if nom.startswith('test_'):
            f()
            print('ok', nom)
