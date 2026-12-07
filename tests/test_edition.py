"""Éditeur de la partition lue : ligne de paroles posée d'un coup sur une voix."""
import pytest

from moteur import edition

XML = """<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>
<score-part id="P1"><part-name>S</part-name></score-part></part-list><part id="P1">
<measure number="1"><attributes><divisions>1</divisions><time><beats>3</beats><beat-type>4</beat-type></time>
</attributes>
<note><pitch><step>F</step><octave>4</octave></pitch><duration>2</duration><voice>1</voice><type>half</type>
<lyric number="1"><syllabic>single</syllabic><text>K</text></lyric></note>
<note><pitch><step>A</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type></note>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type><chord/></note>
<backup><duration>3</duration></backup>
<note><pitch><step>D</step><octave>4</octave></pitch><duration>3</duration><voice>2</voice><type>half</type><dot/>
<lyric number="1"><syllabic>single</syllabic><text>alto</text></lyric></note>
</measure>
<measure number="2">
<note><pitch><step>B</step><octave>4</octave></pitch><duration>2</duration><voice>1</voice><type>half</type>
<tie type="start"/></note>
<note><rest/><duration>1</duration><voice>1</voice><type>quarter</type></note>
<backup><duration>3</duration></backup>
<note><rest/><duration>3</duration><voice>2</voice><type>half</type><dot/></note>
</measure>
<measure number="3">
<note><pitch><step>B</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type>
<tie type="stop"/></note>
<note><pitch><step>A</step><octave>4</octave></pitch><duration>2</duration><voice>1</voice><type>half</type>
<lyric number="1"><syllabic>single</syllabic><text>reste</text></lyric></note>
<backup><duration>3</duration></backup>
<note><rest/><duration>3</duration><voice>2</voice><type>half</type><dot/></note>
</measure></part></score-partwise>"""


def _edition(tmp_path):
    src = tmp_path / 'lu.musicxml'
    src.write_text(XML, encoding='utf-8')
    E = edition.Edition(tmp_path)
    E.cree(src)
    return E.charge()


def _paroles(E, voix='1', couplet='1'):
    out = []
    for x in E.index()['portees'][0]:
        if x['voix'] == voix and not x['silence'] and not x['accord'] and 'stop' not in x['lie']:
            out.append(x['paroles'].get(couplet, ''))
    return out


def test_decoupe_paroles():
    d = edition.decoupe_paroles
    assert d('Ky-ri-e e-le-i-son,') == [('Ky', 'begin'), ('ri', 'middle'), ('e', 'end'), ('e', 'begin'),
                                        ('le', 'middle'), ('i', 'middle'), ('son,', 'end')]
    # mot coupé par un mélisme, plusieurs notes tenues, trait de prolongation recopié, ligne qui continue un mot
    assert d('Chris- _ -te') == [('Chris', 'begin'), None, ('te', 'end')]
    assert d('A __ men') == [('A', 'single'), None, None, ('men', 'single')]
    assert d('tié___ de') == [('tié', 'single'), ('de', 'single')]
    assert d('-son, Ky-') == [('son,', 'end'), ('Ky', 'begin')]
    # passage qui commence dans un mélisme puis finit le mot d'avant : « _ _ -ri-a »
    assert d('_ _ -ri-a Ho-') == [None, None, ('ri', 'middle'), ('a', 'end'), ('Ho', 'begin')]


def test_ligne_de_paroles_sur_la_voix(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    E.applique('paroles_ligne', tete, texte='Ky- _ -ri')
    # la note d'accord, la suite de liaison et le silence ne prennent pas de syllabe ; l'alto (voix 2) ne change
    # pas ; la note qui suit la ligne garde sa syllabe
    assert _paroles(E) == ['Ky-', '', 'ri', 'reste']
    assert _paroles(E, voix='2') == ['alto']
    E.applique('paroles_ligne', tete, texte='Glo', effacer_suite=True)
    assert _paroles(E) == ['Glo', '', '', '']


def test_ligne_trop_longue_refusee_sans_rien_changer(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    with pytest.raises(edition.ErreurEdition, match='5 syllabes pour 4 notes'):
        E.applique('paroles_ligne', tete, texte='a b c d e')
    assert _paroles(E.charge()) == ['K', '', '', 'reste']


# --- éditeur de paroles par passage (chantier C) ---------------------------------------------

def _paroles_mesure(E, mi, voix='1', couplet='1'):
    return [x['paroles'].get(couplet, '') for x in E.index()['portees'][0]
            if x['mesure'] == mi and x['voix'] == voix and not x['silence'] and not x['accord']
            and 'stop' not in x['lie']]


def test_passage_borne_aux_mesures_choisies(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    # mesures 1 à 2 (indices 0-1) de la voix 1 : 3 notes ; la mesure 3 garde « reste » ; l'alto ne change pas
    E.applique('paroles_passage', tete, cibles=[[0, '1']], de=0, a=1, couplets={'1': 'Glo-ri-a'})
    assert _paroles(E) == ['Glo-', 'ri-', 'a', 'reste']
    assert _paroles(E, voix='2') == ['alto']


def test_passage_syllabes_en_trop_ignorees_notes_en_trop_videes(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    r = E.applique('paroles_passage', tete, cibles=[[0, '1']], de=0, a=1, couplets={'1': 'a b c d e'})
    assert _paroles(E) == ['a', 'b', 'c', 'reste']
    assert r[0]['notes'] == 3 and r[0]['couplets']['1'] == {'syllabes': 5, 'posees': 3}
    E.applique('paroles_passage', tete, cibles=[[0, '1']], de=0, a=1, couplets={'1': 'Oh'})
    assert _paroles(E) == ['Oh', '', '', 'reste']


def test_passage_plusieurs_couplets_ranges_dans_l_ordre(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    E.applique('paroles_passage', tete, cibles=[[0, '1']], de=0, a=0, couplets={'2': 'deux', '1': 'un'})
    assert _paroles_mesure(E, 0) == ['un', '']
    assert _paroles_mesure(E, 0, couplet='2') == ['deux', '']
    el = E.root.find(".//note[@id='%s']" % tete)
    assert [ly.get('number') for ly in el.findall('lyric')] == ['1', '2']
    # un couplet ajouté entre deux autres se range à sa place (1, 2, 3), pas à la fin
    E.applique('paroles_passage', tete, cibles=[[0, '1']], de=0, a=0, couplets={'3': 'trois'})
    E.applique('paroles_passage', tete, cibles=[[0, '1']], de=0, a=0, couplets={'2': 'deux'})
    el = E.root.find(".//note[@id='%s']" % tete)
    assert [ly.get('number') for ly in el.findall('lyric')] == ['1', '2', '3']
    # un couplet vidé efface ses syllabes du passage seulement
    E.applique('paroles_passage', tete, cibles=[[0, '1']], de=0, a=0, couplets={'2': ''})
    assert _paroles_mesure(E, 0, couplet='2') == ['', '']
    assert _paroles_mesure(E, 0) == ['un', '']


def test_passage_copie_vers_une_autre_voix(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    r = E.applique('paroles_passage', tete, cibles=[[0, '1'], [0, '2']], de=0, a=1, couplets={'1': 'Glo-ri-a'})
    assert _paroles(E) == ['Glo-', 'ri-', 'a', 'reste']
    # l'alto n'a qu'une note dans ces mesures : la première syllabe, le reste laissé de côté
    assert _paroles(E, voix='2') == ['Glo-']
    assert [(b['voix'], b['notes']) for b in r] == [('1', 3), ('2', 1)]


def test_passage_mot_continue_et_suite(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    E.applique('paroles_passage', tete, cibles=[[0, '1']], de=0, a=0, couplets={'1': 'Glo-ri-'})
    E.applique('paroles_passage', tete, cibles=[[0, '1']], de=2, a=2, couplets={'1': '-a'})
    xs = [x for x in E.index()['portees'][0] if x['voix'] == '1' and not x['silence'] and not x['accord']
          and 'stop' not in x['lie']]
    assert [x['paroles'].get('1', '') for x in xs] == ['Glo-', 'ri-', '', 'a']
    # la syllabe qui finit le mot est marquée « suite » (pour réécrire le passage avec « -a »)
    assert xs[3]['suite'] == ['1'] and xs[0]['suite'] == []


def test_passage_une_seule_etape_d_annulation(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    E.applique('paroles_passage', tete, cibles=[[0, '1'], [0, '2']], de=0, a=2,
               couplets={'1': 'a b c d', '2': 'e f g h'})
    E.annule()
    assert _paroles(E) == ['K', '', '', 'reste'] and _paroles(E, voix='2') == ['alto']
    assert _paroles(E, couplet='2') == ['', '', '', '']


def test_passage_voix_absente_refusee_sans_rien_changer(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    with pytest.raises(edition.ErreurEdition, match='Aucune note de la voix 2'):
        E.applique('paroles_passage', tete, cibles=[[0, '1'], [0, '2']], de=1, a=1, couplets={'1': 'x'})
    assert _paroles(E.charge()) == ['K', '', '', 'reste']


def _voix1(E, mi):
    return [(x['step'] if not x['silence'] else '-', x['type'], x['accord'])
            for x in E.index()['portees'][0] if x['mesure'] == mi and x['voix'] == '1']


def test_ajoute_apres_avant_et_dans_l_accord(tmp_path):
    E = _edition(tmp_path)
    notes = E.index()['portees'][0]
    fa, la = notes[0]['id'], notes[1]['id']
    # après la note : même hauteur, même durée, la voix s'allonge et la voix 2 reste à sa place (backup recalé)
    nid = E.applique('ajoute', fa, ou='apres')
    assert nid and nid != fa
    assert _voix1(E, 0) == [('F', 'half', False), ('F', 'half', False), ('A', 'quarter', False), ('C', 'quarter', True)]
    assert E.index()['comptes'][0][0][1] == {'1': 5.0, '2': 3.0}
    # avant un accord : la copie de sa tête vient avant tout l'accord, sans <chord> ni paroles
    nid = E.applique('ajoute', la, ou='avant')
    x = next(x for x in E.index()['portees'][0] if x['id'] == nid)
    assert (x['step'], x['accord'], x['paroles']) == ('A', False, {})
    assert _voix1(E, 0)[2:] == [('A', 'quarter', False), ('A', 'quarter', False), ('C', 'quarter', True)]
    # dans l'accord : une tierce au-dessus, identifiant renvoyé pour la sélectionner
    nid = E.applique('ajoute', fa, ou='accord')
    x = next(x for x in E.index()['portees'][0] if x['id'] == nid)
    assert (x['step'], x['octave'], x['accord']) == ('A', 4, True)


def test_ajoute_place_inconnue_et_annulation(tmp_path):
    E = _edition(tmp_path)
    fa = E.index()['portees'][0][0]['id']
    avant = _voix1(E, 0)
    with pytest.raises(edition.ErreurEdition):
        E.applique('ajoute', fa, ou='nulle-part')
    assert _voix1(E, 0) == avant
    E.applique('ajoute', fa, ou='avant')
    assert len(_voix1(E, 0)) == len(avant) + 1
    E.annule()
    E = E.charge()
    assert _voix1(E, 0) == avant
