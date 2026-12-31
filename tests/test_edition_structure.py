"""Éditeur de la partition lue : corrections d'un choriste qui ne sont pas « une note » (chantier éditeur du site).

- une note chantée en même temps que les suivantes (passe dans une voix à part) ;
- silences invisibles montrés (pour pouvoir les retirer) ;
- mesure ajoutée ou retirée dans toutes les portées ;
- toute une portée une octave plus haut ou plus bas ;
- passage d'une voix copié dans une autre ;
- armure et chiffrage en vigueur à chaque mesure (les menus partent de ces valeurs).
"""
import pytest

from moteur import edition, lecture

# portée du haut : la ronde lue AVANT les croches au lieu de pendant (erreur de homr sur un scan : la mesure 1 a 7
# temps en voix 1), un silence invisible de trop en voix 2 ; portée du bas juste, deux mesures.
XML = """<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>
<score-part id="P1"><part-name>S A</part-name></score-part><score-part id="P2"><part-name>T B</part-name></score-part>
</part-list>
<part id="P1">
<measure number="1"><attributes><divisions>2</divisions><key><fifths>2</fifths></key><time><beats>4</beats>
<beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
<note><pitch><step>D</step><octave>5</octave></pitch><duration>8</duration><voice>1</voice><type>whole</type>
<lyric number="1"><syllabic>single</syllabic><text>Ah</text></lyric></note>
<note><pitch><step>A</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type><beam number="1">begin</beam></note>
<note><pitch><step>A</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type><beam number="1">end</beam></note>
<note><pitch><step>G</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type><beam number="1">begin</beam></note>
<note><pitch><step>F</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type><beam number="1">end</beam></note>
<note><pitch><step>G</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type><beam number="1">begin</beam></note>
<note><pitch><step>A</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type><beam number="1">end</beam></note>
<backup><duration>14</duration></backup>
<note><rest/><duration>2</duration><voice>2</voice><type>quarter</type></note>
<note print-object="no"><rest/><duration>6</duration><voice>2</voice><type>half</type><dot/></note>
<note><pitch><step>F</step><octave>4</octave></pitch><duration>2</duration><voice>2</voice><type>quarter</type></note>
<note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><voice>2</voice><type>quarter</type></note>
<note><pitch><step>F</step><octave>4</octave></pitch><duration>2</duration><voice>2</voice><type>quarter</type></note>
<barline location="right"><bar-style>light-heavy</bar-style></barline>
</measure>
<measure number="2">
<note><pitch><step>B</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>whole</type></note>
</measure></part>
<part id="P2">
<measure number="1"><attributes><divisions>1</divisions><key><fifths>2</fifths></key><time><beats>4</beats>
<beat-type>4</beat-type></time><clef><sign>F</sign><line>4</line></clef></attributes>
<note><pitch><step>D</step><octave>3</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type></note>
</measure>
<measure number="2">
<note><pitch><step>G</step><octave>3</octave></pitch><duration>2</duration><voice>1</voice><type>half</type></note>
<note><pitch><step>A</step><octave>3</octave></pitch><duration>2</duration><voice>1</voice><type>half</type></note>
</measure></part></score-partwise>"""


def _edition(tmp_path, xml=XML):
    src = tmp_path / 'lu.musicxml'
    src.write_text(xml, encoding='utf-8')
    E = edition.Edition(tmp_path)
    E.cree(src)
    return E.charge()


def _voix(E, pi, mi):
    """{voix: [(début en noires, hauteur ou '-', durée en noires)]} d'une mesure, d'après le fichier."""
    part = E.root.findall('part')[pi]
    m = part.findall('measure')[mi]
    div = E._divisions(part, m)
    vm, _ = E._voix_mesure(m)
    return {v: [(float(d / div), ('-' if n[0].find('rest') is not None else
                                  n[0].findtext('pitch/step') + n[0].findtext('pitch/octave')), float(du / div))
                for d, du, n in sorted(evs, key=lambda e: e[0])] for v, evs in vm.items()}


def _comptes(E, pi, mi):
    return E.index()['comptes'][pi][mi][1]


def _lisible(E):
    """Le fichier corrigé se relit comme une partition (aucune voix ne se chevauche)."""
    lu = lecture.lire_musicxml(E.fichier, 'omr', reprises=False)
    assert lu['portees']
    return lu


def test_ronde_chantee_en_meme_temps_que_les_croches(tmp_path):
    E = _edition(tmp_path)
    ronde = E.index()['portees'][0][0]['id']
    v = E.applique('voix', ronde)
    # la voix 2 chante déjà : la ronde passe dans une nouvelle voix, au début de la mesure
    assert v == '3'
    vs = _voix(E, 0, 0)
    assert vs['3'] == [(0.0, 'D5', 4.0)]
    # la voix 1 avait 7 temps ; ses croches avancent, et le temps qui manque se met au début, comme le silence
    # qui ouvre la voix 2 : les croches tombent ensemble avec la voix 2
    assert vs['1'][0] == (0.0, '-', 1.0)
    assert [x[0] for x in vs['1'][1:]] == [1.0, 1.5, 2.0, 2.5, 3.0, 3.5]
    c = _comptes(E, 0, 0)
    assert c['1'] == 4.0 and c['3'] == 4.0
    # la syllabe reste sur la ronde ; la barre de fin reste à la fin de la mesure
    m = E.root.findall('part')[0].findall('measure')[0]
    assert list(m)[-1].tag == 'barline'
    el = E.root.find(f".//note[@id='{ronde}']")
    assert el.findtext('lyric/text') == 'Ah' and el.findtext('voice') == '3'
    _lisible(E)


def test_silence_invisible_montre_et_retire(tmp_path):
    E = _edition(tmp_path)
    caches = [x for x in E.index()['portees'][0] if x['cache']]
    assert len(caches) == 1 and caches[0]['silence'] and caches[0]['voix'] == '2'
    assert _comptes(E, 0, 0)['2'] == 7.0
    E.applique('supprime', caches[0]['id'])
    assert _comptes(E, 0, 0)['2'] == 4.0


def test_voix_libre_reprise(tmp_path):
    E = _edition(tmp_path)
    # la voix 2 n'a plus que des silences : la ronde y passe (ses silences sont remplacés) ; la voix 1 trop courte
    # est complétée à la fin, aucune autre voix ne commençant par un silence
    for x in [x for x in E.index()['portees'][0] if x['voix'] == '2' and not x['silence']]:
        E.applique('supprime', x['id'])
    ronde = E.index()['portees'][0][0]['id']
    assert E.applique('voix', ronde) == '2'
    vs = _voix(E, 0, 0)
    assert vs['2'] == [(0.0, 'D5', 4.0)]
    assert [x[0] for x in vs['1']] == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0] and vs['1'][-1] == (3.0, '-', 1.0)
    _lisible(E)


def test_silences_avant_la_note_deplacee(tmp_path):
    E = _edition(tmp_path)
    # seconde blanche de la portée du bas, mesure 2 : elle passe dans une nouvelle voix, à son instant (2 temps)
    b = E.index()['portees'][1][2]['id']
    E.applique('voix', b)
    vs = _voix(E, 1, 1)
    assert vs['2'] == [(0.0, '-', 2.0), (2.0, 'A3', 2.0)]
    assert vs['1'] == [(0.0, 'G3', 2.0), (2.0, '-', 2.0)]


def test_voix_trop_courte_complete_a_la_fin(tmp_path):
    E = _edition(tmp_path)
    # seconde portée, mesure 2 : deux blanches justes ; la première passe dans une voix à part : la voix 1 est trop
    # courte, aucune autre voix ne commence par un silence d'une blanche : le silence va à la fin
    b = E.index()['portees'][1][1]['id']
    E.applique('voix', b)
    vs = _voix(E, 1, 1)
    assert vs['1'] == [(0.0, 'A3', 2.0), (2.0, '-', 2.0)]
    assert vs['2'] == [(0.0, 'G3', 2.0), (2.0, '-', 2.0)]
    _lisible(E)


def test_ligatures_ouvertes_retirees(tmp_path):
    E = _edition(tmp_path)
    # la première croche (début d'une ligature) passe dans une autre voix : sa voisine perd la ligature orpheline
    croche = [x for x in E.index()['portees'][0] if x['voix'] == '1'][1]['id']
    E.applique('voix', croche)
    m = E.root.findall('part')[0].findall('measure')[0]
    for v, evs in E._voix_mesure(m)[0].items():
        etats = [n[0].findtext("beam[@number='1']") for _, _, n in sorted(evs, key=lambda e: e[0])]
        ouvert = False
        for t in etats:
            assert t != 'continue' or ouvert
            assert t != 'end' or ouvert
            ouvert = t in ('begin', 'continue')
        assert not ouvert


def test_voix_refus_sans_rien_changer(tmp_path):
    E = _edition(tmp_path)
    avant = _voix(E, 0, 0)
    silence = next(x for x in E.index()['portees'][0] if x['silence'] and not x['cache'])['id']
    with pytest.raises(edition.ErreurEdition):
        E.applique('voix', silence)
    ronde = E.index()['portees'][0][0]['id']
    with pytest.raises(edition.ErreurEdition, match='chante déjà'):
        E.applique('voix', ronde, voix='2')
    assert _voix(E.charge(), 0, 0) == avant
    E.applique('voix', ronde)
    E.annule()
    assert _voix(E.charge(), 0, 0) == avant


def test_mesure_ajoutee_dans_toutes_les_portees(tmp_path):
    E = _edition(tmp_path)
    E.applique('juste', 'm0-1')
    nouvelle = E.applique('mesure', 'm0-0', ou='apres')
    assert nouvelle == 'm0-1'
    for part in E.root.findall('part'):
        ms = part.findall('measure')
        assert [m.get('number') for m in ms] == ['1', '2', '3']
        assert [m.get('id').split('-')[1] for m in ms] == ['0', '1', '2']
        r = ms[1].find('note/rest')
        assert r is not None and r.get('measure') == 'yes'
    # la mesure marquée juste a avancé d'un cran avec sa marque
    assert E.index()['justes'] == ['0-2', '1-2']
    assert _comptes(E, 0, 1) == {'1': 4.0} and _comptes(E, 1, 1) == {'1': 4.0}
    _lisible(E)


def test_mesure_ajoutee_avant_la_premiere_garde_les_attributs_en_tete(tmp_path):
    E = _edition(tmp_path)
    E.applique('mesure', 'm1-0', ou='avant')
    for part in E.root.findall('part'):
        ms = part.findall('measure')
        assert ms[0].find('attributes/clef') is not None and ms[1].find('attributes') is None
    assert E.index()['attributs'][0][0] == [2, 4, 4]
    _lisible(E)


def test_mesure_retiree_garde_les_attributs(tmp_path):
    E = _edition(tmp_path)
    E.applique('juste', 'm0-1')
    E.applique('supprime_mesure', 'm0-0')
    for part in E.root.findall('part'):
        ms = part.findall('measure')
        assert len(ms) == 1 and ms[0].get('number') == '1' and ms[0].get('id').endswith('-0')
        assert ms[0].find('attributes/clef') is not None and ms[0].find('attributes/time') is not None
    assert E.index()['justes'] == ['0-0', '1-0']
    with pytest.raises(edition.ErreurEdition):
        E.applique('supprime_mesure', 'm0-0')
    E.annule()
    assert len(E.charge().root.findall('part')[0].findall('measure')) == 2


def test_octave_de_toute_la_portee(tmp_path):
    E = _edition(tmp_path)
    E.applique('octave_portee', 'm1-0', octave=1)
    assert _voix(E, 1, 0)['1'] == [(0.0, 'D4', 4.0)]
    assert [x[1] for x in _voix(E, 1, 1)['1']] == ['G4', 'A4']
    # l'autre portée ne bouge pas ; à partir d'une mesure seulement
    assert _voix(E, 0, 1)['1'] == [(0.0, 'B4', 4.0)]
    E.applique('octave_portee', 'm1-1', octave=-1)
    assert _voix(E, 1, 0)['1'] == [(0.0, 'D4', 4.0)] and [x[1] for x in _voix(E, 1, 1)['1']] == ['G3', 'A3']


def test_copie_d_une_voix_vers_une_autre_portee(tmp_path):
    E = _edition(tmp_path)
    # la voix 2 de la portée du haut (2 divisions par noire) remplace la voix 1 de la portée du bas (1 division)
    E.applique('copie', 'm0-0', voix='2', vers=[1, '1'], a=0)
    vs = _voix(E, 1, 0)
    assert vs['1'] == [(0.0, '-', 1.0), (1.0, '-', 3.0), (4.0, 'F4', 1.0), (5.0, 'E4', 1.0), (6.0, 'F4', 1.0)]
    # la mesure suivante de la portée d'arrivée n'a pas changé (ses durées suivent les nouvelles divisions)
    assert [x[1:] for x in _voix(E, 1, 1)['1']] == [('G3', 2.0), ('A3', 2.0)]
    with pytest.raises(edition.ErreurEdition):
        E.applique('copie', 'm0-0', voix='2', vers=[0, '2'])


def test_copie_avec_ou_sans_paroles(tmp_path):
    E = _edition(tmp_path)
    E.applique('copie', 'm0-0', voix='1', vers=[1, '1'], a=1)
    p2 = E.root.findall('part')[1]
    assert p2.findall('measure')[0].find('note/lyric/text').text == 'Ah'
    # des croches dans une portée à 1 division par noire : ses divisions sont affinées, ses autres durées suivent
    assert _voix(E, 1, 0)['1'][1] == (4.0, 'A4', 0.5)
    assert [x[1] for x in _voix(E, 1, 1)['1']] == ['B4']
    E.annule()
    E = E.charge()
    E.applique('copie', 'm0-0', voix='1', vers=[1, '1'], paroles=False)
    assert E.root.findall('part')[1].find('.//lyric') is None


def test_attributs_par_mesure(tmp_path):
    E = _edition(tmp_path)
    assert E.index()['attributs'] == [[[2, 4, 4], [2, 4, 4]], [[2, 4, 4], [2, 4, 4]]]
    E.applique('chiffrage', 'm0-1', temps=3, unite=4)
    E.applique('armure', 'm0-1', fifths=-1)
    assert E.index()['attributs'][1] == [[2, 4, 4], [-1, 3, 4]]


# --- rétablir ce qu'on vient d'annuler ----------------------------------------------------------------------

def test_retablir_apres_annuler(tmp_path):
    E = _edition(tmp_path)
    n = E.index()['portees'][1][0]['id']
    E.applique('hauteur', n, pas=1)
    E.applique('hauteur', n, pas=1)
    assert not E.index()['retablissable']
    E = E.annule().annule()
    assert E.index()['retablissable'] and not E.index()['annulable']
    assert E.index()['portees'][1][0]['step'] == 'D'
    E = E.retablit()
    assert E.index()['portees'][1][0]['step'] == 'E'
    assert E.index()['annulable'] and E.index()['retablissable']
    E = E.retablit()
    assert E.index()['portees'][1][0]['step'] == 'F' and not E.index()['retablissable']
    with pytest.raises(edition.ErreurEdition):
        E.retablit()
    # l'annulation du rétablissement ramène à l'étape d'avant
    E = E.annule()
    assert E.index()['portees'][1][0]['step'] == 'E'


def test_nouvelle_correction_apres_annuler_ne_se_retablit_plus(tmp_path):
    E = _edition(tmp_path)
    n = E.index()['portees'][1][0]['id']
    E.applique('hauteur', n, pas=1)
    E = E.annule()
    assert E.index()['retablissable']
    # une correction refusée ne perd pas ce qu'on peut rétablir
    with pytest.raises(edition.ErreurEdition):
        E.applique('voix', n, voix='1')
    assert E.index()['retablissable']
    E.applique('hauteur', n, pas=-1)
    assert not E.index()['retablissable']
    with pytest.raises(edition.ErreurEdition):
        E.retablit()


# --- notes serrées dans un temps (triolets) -----------------------------------------------------------------

TRIOLET = """<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>
<score-part id="P1"><part-name>S</part-name></score-part></part-list><part id="P1">
<measure number="1"><attributes><divisions>2</divisions><time><beats>2</beats><beat-type>4</beat-type></time>
<clef><sign>G</sign><line>2</line></clef></attributes>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type></note>
<note><pitch><step>D</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type></note>
<note><pitch><step>E</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type></note>
<note><pitch><step>F</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>quarter</type></note>
</measure>
<measure number="2"><note><pitch><step>G</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice>
<type>half</type></note></measure></part></score-partwise>"""


def test_triolet_trois_croches_font_un_temps(tmp_path):
    # homr a lu trois croches sans leur « 3 » : 2,5 temps dans une mesure à 2 temps
    E = _edition(tmp_path, TRIOLET)
    assert _comptes(E, 0, 0) == {'1': 2.5}
    ids = [x['id'] for x in E.index()['portees'][0]]
    assert E.applique('nolet', ids[0], n=3, dans=2) == 3
    assert _comptes(E, 0, 0) == {'1': 2.0}
    assert _voix(E, 0, 0)['1'] == [(0, 'C5', pytest.approx(1 / 3)), (pytest.approx(1 / 3), 'D5', pytest.approx(1 / 3)),
                                   (pytest.approx(2 / 3), 'E5', pytest.approx(1 / 3)), (1.0, 'F5', 1.0)]
    infos = E.index()['portees'][0]
    assert [x['nolet'] for x in infos[:4]] == [[3, 2], [3, 2], [3, 2], False]
    assert 'triolet' in infos[0]['texte']
    # crochet « 3 » du début à la fin du groupe
    notes = E.root.find('part').find('measure').findall('note')
    assert [[t.get('type') for t in n.findall('notations/tuplet')] for n in notes] == [['start'], [], ['stop'], []]
    _lisible(E)
    # la mesure suivante ne bouge pas
    assert _voix(E, 0, 1)['1'] == [(0, 'G5', 2.0)]
    # sur une note du groupe, le groupe se défait
    E.applique('nolet', ids[1])
    assert _comptes(E, 0, 0) == {'1': 2.5}
    assert not any(x['nolet'] for x in E.index()['portees'][0])
    assert not E.root.find('part').find('measure').findall('note/notations/tuplet')


def test_triolet_refuse_sans_assez_de_notes(tmp_path):
    E = _edition(tmp_path, TRIOLET)
    ids = [x['id'] for x in E.index()['portees'][0]]
    avant = _voix(E, 0, 0)
    with pytest.raises(edition.ErreurEdition, match='il en manque 1'):
        E.applique('nolet', ids[2], n=3, dans=2)
    assert _voix(E, 0, 0) == avant


def test_premiere_mesure_trop_longue_se_lit(tmp_path, monkeypatch):
    # un triolet lu sans son « 3 » dans la première mesure d'un 2/4 (2,5 temps) : la partition se lit quand même (la
    # partition de contrôle ne recevait une marge négative, et music21 refusait de l'écrire), pour qu'on la corrige
    from moteur import projet
    monkeypatch.setattr(projet, 'RACINE', tmp_path / 'projets')
    monkeypatch.setattr(projet, '_RESUMES', {})
    projet.RACINE.mkdir()
    P = projet.Projet.creer('triolet.musicxml', TRIOLET.encode('utf-8'))
    P.lire()
    assert P.etat['statut'] == 'pret', P.etat.get('erreur')
    assert (P.dir / 'controle.musicxml').exists()


def _note(h, d, typ, extra=''):
    tete = '<rest/>' if h is None else f'<pitch><step>{h[0]}</step><octave>{h[1]}</octave></pitch>'
    return f'<note{extra}>{tete}<duration>{d}</duration><voice>1</voice><type>{typ}</type></note>'


def _deux_portees(alto):
    """Sopranes et altis sur deux portées (ce que montre l'éditeur) : la ronde des sopranes lue avant les croches."""
    tete = ('<attributes><divisions>{}</divisions><time><beats>4</beats><beat-type>4</beat-type></time>'
            '<clef><sign>G</sign><line>2</line></clef></attributes>')
    soprano = _note('D5', 8, 'whole') + ''.join(_note(h, 1, 'eighth') for h in ('A4', 'A4', 'A4', 'G4', 'F4', 'G4'))
    return ('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>'
            '<score-part id="P1"><part-name>Soprano</part-name></score-part>'
            '<score-part id="P2"><part-name>Alto</part-name></score-part></part-list>'
            f'<part id="P1"><measure number="1">{tete.format(2)}{soprano}</measure></part>'
            f'<part id="P2"><measure number="1">{tete.format(4)}{alto}</measure></part></score-partwise>')


@pytest.mark.parametrize('cache', [True, False])
def test_silence_de_depart_d_un_pupitre_sur_une_autre_portee(tmp_path, cache):
    # l'alto entre au 2e temps au même rythme : les croches des sopranes aussi, même avec un silence invisible de trop
    alto = (_note(None, 4, 'quarter') + (_note(None, 12, 'half', ' print-object="no"') if cache else '')
            + ''.join(_note('F4', 2, 'eighth') for _ in range(6)))
    E = _edition(tmp_path, _deux_portees(alto))
    E.applique('voix', E.index()['portees'][0][0]['id'])
    v = _voix(E, 0, 0)
    assert v['1'][0] == (0, '-', 1) and [x[0] for x in v['1'][1:]] == [1, 1.5, 2, 2.5, 3, 3.5]
    assert v['2'] == [(0, 'D5', 4)]


def test_silence_de_depart_d_une_portee_a_un_autre_rythme(tmp_path):
    alto = _note(None, 4, 'quarter') + ''.join(_note('F4', 4, 'quarter') for _ in range(3))
    E = _edition(tmp_path, _deux_portees(alto))
    E.applique('voix', E.index()['portees'][0][0]['id'])
    v = _voix(E, 0, 0)
    assert [x[0] for x in v['1']] == [0, 0.5, 1, 1.5, 2, 2.5, 3] and v['1'][-1] == (3, '-', 1)
