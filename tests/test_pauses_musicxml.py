"""Pause seule dans une mesure écourtée (MusicXML de musique ancienne : une note enjambe la barre, la mesure suivante
est d'autant plus courte). music21 l'allonge à la mesure entière, et la voix chantait en retard jusqu'à la fin."""
import pytest

from moteur import lecture

TEMPS = ('<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>2</beat-type></time>'
         '<clef><sign>G</sign><line>2</line></clef></attributes>')
TYPES = {4: 'whole', 8: 'breve', 12: 'breve'}
RETOUR = (8, None)  # <backup> : la voix suivante repart du début de la mesure


def _note(d, pas):
    if pas is None:
        return f'<backup><duration>{d}</duration></backup>'
    corps = '<rest/>' if pas == 'R' else f'<pitch><step>{pas}</step><octave>4</octave></pitch>'
    return f'<note>{corps}<duration>{d}</duration><type>{TYPES[d]}</type></note>'


@pytest.fixture
def notes(tmp_path):
    def _notes(*parties, premiere=1, temps=TEMPS):
        noms = ''.join(f'<score-part id="P{i}"><part-name>V{i}</part-name></score-part>' for i, _ in enumerate(parties))
        corps = ''.join(f'<part id="P{i}">' + ''.join(
            f'<measure number="{k + premiere}">{temps if k == 0 else ""}{"".join(_note(*n) for n in m)}</measure>'
            for k, m in enumerate(ms)) + '</part>' for i, ms in enumerate(parties))
        f = tmp_path / 'p.musicxml'
        f.write_text(f'<?xml version="1.0"?><score-partwise version="3.1"><part-list>{noms}</part-list>{corps}'
                     '</score-partwise>', encoding='utf-8')
        m = lecture.lire_musicxml(f, 'musicxml', reprises=False)
        _notes.modele = m
        return [[(int(n['t']), int(n['dur'])) for n in p['notes']] for p in m['portees']]
    return _notes


BASSE = [[(8, 'C')]] * 4


def test_pause_apres_une_note_qui_enjambe_la_barre(notes):
    dessus = [[(4, 'C'), (8, 'D')], [(4, 'R')], [(8, 'E')], [(8, 'F')]]
    assert notes(BASSE, dessus)[1] == [(0, 4), (4, 8), (16, 8), (24, 8)]


def test_pause_ecourtee_a_cote_d_une_partie_a_deux_voix(notes):
    """Une autre partie écrite sur deux voix n'empêche pas de corriger celle-ci."""
    dessus = [[(4, 'C'), (8, 'D')], [(4, 'R')], [(8, 'E')], [(8, 'F')]]
    deux_voix = [[(8, 'C'), RETOUR, (8, 'E')]] + BASSE[1:]
    assert notes(BASSE, deux_voix, dessus)[2] == [(0, 4), (4, 8), (16, 8), (24, 8)]


def test_pause_de_mesure_entiere_ecrite_quatre_temps_reste_entiere(notes):
    """Sans débordement avant elle, une pause de 4 temps seule vaut toute la mesure, comme le lit music21."""
    dessus = [[(8, 'C')], [(4, 'R')], [(8, 'E')], [(8, 'F')]]
    assert notes(BASSE, dessus)[1] == [(0, 8), (16, 8), (24, 8)]


def test_incipit_plus_long_que_la_mesure_ne_reporte_rien(notes):
    """Mesure 0 (incipit de capella) de durée libre : seul compte le débordement de la mesure d'avant la pause."""
    dessus = [[(8, 'R'), (4, 'R')], [(4, 'C'), (8, 'D')], [(4, 'R')], [(8, 'E')]]
    lues = notes([[(8, 'R'), (4, 'R')]] + BASSE[:3], dessus, premiere=0)[1]
    assert [b - a for (a, _), (b, _) in zip(lues, lues[1:])] == [4, 12]


def test_report_de_plus_d_une_mesure(notes):
    """12 temps pris d'avance : une mesure entière et la moitié de la suivante, que la pause écrite comble."""
    dessus = [[(8, 'C'), (4, 'D'), (8, 'E')], [(4, 'R')], [(8, 'F')]]
    assert notes(BASSE, dessus)[1] == [(0, 8), (8, 4), (12, 8), (24, 8)]


def test_deux_chiffrages_dans_la_mesure_le_dernier_vaut(notes):
    """capella écrit 4/4 (ambitus gravé avant la clé) puis 4/2 : une pause de 8 temps reste une mesure entière."""
    deux = TEMPS.replace('<beat-type>2', '<beat-type>4') + TEMPS
    assert notes([[(8, 'R')], [(8, 'R')], [(8, 'C')]], [[(8, 'R')], [(8, 'C')], [(8, 'D')]], temps=deux) == [
        [(16, 8)], [(8, 8), (16, 8)]]
    assert [m['ts'] for m in notes.modele['mesures']] == [[4, 2]] * 3


def test_pause_pleine_pendant_qu_une_note_deborde(notes):
    """Deux chiffrages, puis une note qui déborde : la pause de 8 temps qui suit reste de 8 temps."""
    deux = TEMPS.replace('<beat-type>2', '<beat-type>4') + TEMPS
    dessus = [[(4, 'C'), (8, 'D')], [(8, 'R')], [(4, 'E')], [(8, 'F')]]
    assert notes(BASSE, dessus, temps=deux)[1] == [(0, 4), (4, 8), (20, 4), (24, 8)]


def test_mesure_ecrite_vide_ne_dure_rien(notes):
    """Changement de chiffrage de capella : une mesure sans rien, que music21 remplit d'une pause. Les deux voix n'ont
    la même durée que si elle ne compte pas."""
    dessus = [[(4, 'C'), (8, 'D')], [], [(4, 'E')], [(8, 'F')], [(8, 'G')]]
    basse = [[(8, 'C')], [(4, 'D')], [(4, 'D')], [(8, 'E')], [(8, 'F')]]
    assert notes(basse, dessus)[1] == [(0, 4), (4, 8), (12, 4), (16, 8), (24, 8)]


def test_mesure_vide_ordinaire_reste_une_mesure(notes):
    """Un logiciel qui n'écrit pas ses pauses : la mesure vide dure toute la mesure, même à côté d'une voix qui enjambe
    la barre (chaque partie garde alors son propre fil du temps)."""
    basse = [[(4, 'C'), (8, 'D')], [(4, 'E')], [(8, 'C')], [(8, 'D')]]
    assert notes(basse, [[(8, 'C')], [], [(8, 'E')], [(8, 'F')]])[1] == [(0, 8), (16, 8), (24, 8)]


def test_pause_sans_mesure_garde_sa_duree(notes):
    """Verset de plain-chant « sans mesure » : la pause des autres voix dure ce qui est écrit, pas quatre temps."""
    libre = TEMPS.replace('<beats>4</beats><beat-type>2</beat-type>', '<senza-misura/>')
    verset = [[(4, 'C'), (4, 'D')], [(4, 'E'), (8, 'F')]]
    assert notes(verset, [[(8, 'R')], [(8, 'R'), (4, 'G')]], temps=libre) == [
        [(0, 4), (4, 4), (8, 4), (12, 8)], [(16, 4)]]


def test_pause_plus_longue_que_la_mesure(notes):
    """Mesure allongée par les autres voix : la pause écrite de 12 temps les dure tous."""
    dessus = [[(12, 'R')], [(4, 'C')], [(8, 'E')], [(8, 'F')]]
    basse = [[(8, 'C'), (4, 'D')], [(4, 'E')], [(8, 'C')], [(8, 'D')]]
    assert notes(basse, dessus)[1] == [(12, 4), (16, 8), (24, 8)]


def test_pause_de_quatre_temps_sans_mesure(notes):
    """Après un chiffrage à 4/2, une pause de quatre temps « sans mesure » n'est pas une pause de mesure entière."""
    libre = TEMPS + '<attributes><time><senza-misura/></time></attributes>'
    assert notes([[(4, 'C')], [(4, 'E')]], [[(4, 'R')], [(4, 'G')]], temps=libre)[1] == [(4, 4)]


def test_notes_ecrites_avant_l_unite_de_duree(notes, tmp_path):
    """Export de capella : la levée est écrite avant <divisions>."""
    notes([[(4, 'C')], [(8, 'D')]])
    f = tmp_path / 'p.musicxml'
    s = f.read_text(encoding='utf-8')
    tete = s[s.index('<attributes>'):s.index('</attributes>') + len('</attributes>')]
    note = s[s.index('<note>'):s.index('</note>') + len('</note>')]
    f.write_text(s.replace(tete + note, note + tete), encoding='utf-8')
    m = lecture.lire_musicxml(f, 'musicxml', reprises=False)
    assert [(n['t'], n['dur']) for n in m['portees'][0]['notes']] == [(0, 4), (4, 8)]


def test_texte_place_au_dela_de_la_mesure(notes):
    """Une indication décalée de quinze temps par le logiciel n'allonge pas la mesure où elle est écrite."""
    texte = ('<direction><direction-type><words>dolce</words></direction-type><offset>15</offset></direction>')
    assert notes([[(8, 'C')], [(8, 'D')]], temps=TEMPS + texte)[0] == [(0, 8), (8, 8)]
