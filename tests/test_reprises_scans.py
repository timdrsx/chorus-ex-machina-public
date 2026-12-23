"""Reprises d'un scan quand l'arbitre écrit une page (`lecture._seconde_lecture`) : une page qui prend les mesures de
homr garde les barres de reprise et les fins alternatives que homr a lues ; une page dont on ne remplace que les notes
garde celles d'Audiveris."""
import pytest

from moteur import arbitre, lecture

ENTETE = ('<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>'
          '<clef><sign>G</sign><line>2</line></clef></attributes>')
DEBUT = '<barline location="left"><repeat direction="forward"/></barline>'
FIN = '<barline location="right"><repeat direction="backward"/></barline>'
UNE = ('<barline location="left"><ending number="1" type="start"/></barline>',
       '<barline location="right"><ending number="1" type="stop"/><repeat direction="backward"/></barline>')
DEUX = ('<barline location="left"><ending number="2" type="start"/></barline>',
        '<barline location="right"><ending number="2" type="stop"/></barline>')


def _xml(mesures):
    """[(note, avant, après)] -> MusicXML d'une partie, une ronde par mesure."""
    ms = ''.join(f'<measure number="{i}">{ENTETE if i == 1 else ""}{avant}<note><pitch><step>{n}</step><octave>4</octave>'
                 f'</pitch><duration>4</duration><voice>1</voice><type>whole</type></note>{apres}</measure>'
                 for i, (n, avant, apres) in enumerate(mesures, 1))
    return ('<?xml version="1.0" encoding="utf-8"?><score-partwise version="4.0"><part-list><score-part id="P1">'
            f'<part-name>Soprano</part-name></score-part></part-list><part id="P1">{ms}</part></score-partwise>')


@pytest.fixture
def relit(tmp_path, monkeypatch):
    def _relit(audiveris, homr, base):
        lu, h = tmp_path / 'lu.musicxml', tmp_path / 'homr' / 'page001.musicxml'
        h.parent.mkdir()
        lu.write_text(_xml(audiveris), encoding='utf-8')
        h.write_text(_xml(homr), encoding='utf-8')
        monkeypatch.setattr(lecture, 'HOMR2', [])
        monkeypatch.setattr(lecture, '_homr', lambda png, programme=None: h)

        def fusionne(lus, poids):
            M = lus[base]
            return M, {'base': base, 'remplacees': [(0, 0, 0)] if base == 'audiveris' else []}
        monkeypatch.setattr(arbitre, 'fusionne', fusionne)
        m = lecture.lire_musicxml(lecture._seconde_lecture(lu, [1], tmp_path, None), 'omr', reprises=True)
        return ''.join('CDEFGAB'[[0, 2, 4, 5, 7, 9, 11].index(n['pitch'] % 12)]
                       for n in sorted(m['portees'][0]['notes'], key=lambda n: n['t']))
    return _relit


def test_reprise_de_homr_gardee_quand_la_page_prend_ses_mesures(relit):
    assert relit([('C', '', ''), ('D', '', '')], [('C', '', ''), ('D', DEBUT, FIN), ('E', '', '')], 'homr') == 'CDDE'


def test_fins_alternatives_de_homr_gardees(relit):
    homr = [('C', DEBUT, ''), ('D', *UNE), ('E', *DEUX), ('F', '', '')]
    assert relit([('C', '', '')], homr, 'homr') == 'CDCEF'


def test_fins_alternatives_d_audiveris_gardees_quand_seules_les_notes_changent(relit):
    a = [('C', DEBUT, ''), ('D', *UNE), ('E', *DEUX), ('F', '', '')]
    assert relit(a, [(n, '', '') for n, _, _ in a], 'audiveris') == 'CDCEF'
