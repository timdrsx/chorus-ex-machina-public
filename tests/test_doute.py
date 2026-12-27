"""Chantier T : repérage des mesures douteuses (moteur/doute.py) et éditeur de notes guidé (moteur/edition.py).

Une petite partition SATB est gravée (graveur.py) puis lue exactement : c'est la vérité. Le dossier « omr » d'un
projet est imité : la lecture d'Audiveris (lu.musicxml) est la vérité abîmée à un endroit, homr a lu juste
(homr/page001.musicxml), l'arbitre a gardé Audiveris (fusion.musicxml). La mesure abîmée doit sortir en tête des
mesures douteuses, et elle seule.
"""
import io
import shutil
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction as F

import pytest

import graveur as G
from graveur import Mesure, Note as N
from moteur import doute, edition, lecture, lignes


def _satb():
    """Quatre portées, quatre mesures à 4/4, en noires et blanches, avec des paroles au soprano."""
    def m(s, a, t, b, mots=('la', 'la', 'la', 'la')):
        return Mesure([[[N((h,), F(1), paroles={1: (mot, 'single')}) for h, mot in zip(s, mots)]],
                       [[N((h,), F(1)) for h in a]], [[N((h,), F(1)) for h in t]], [[N((h,), F(1)) for h in b]]])
    # hampes toutes du même côté sur chaque portée (sinon la lecture exacte y voit deux voix, SATB serré)
    mesures = [m(('E5', 'D5', 'C5', 'D5'), ('G4', 'F4', 'E4', 'F4'), ('E4', 'D4', 'C4', 'D4'), ('C3', 'G2', 'A2', 'G2')),
               m(('E5', 'E5', 'E5', 'E5'), ('G4', 'G4', 'G4', 'G4'), ('E4', 'E4', 'E4', 'E4'), ('C3', 'C3', 'C3', 'C3')),
               m(('D5', 'D5', 'D5', 'D5'), ('F4', 'F4', 'F4', 'F4'), ('D4', 'D4', 'D4', 'D4'), ('G2', 'G2', 'G2', 'G2')),
               m(('C5', 'E5', 'D5', 'C5'), ('E4', 'G4', 'F4', 'E4'), ('C4', 'E4', 'D4', 'C4'), ('A2', 'C3', 'G2', 'A2'))]
    return G.Partition([G.Portee('Soprano', 'G'), G.Portee('Alto', 'G'), G.Portee('Tenor', 'G'), G.Portee('Basse', 'F')],
                       [G.Systeme([0, 1, 2, 3], mesures)])


@pytest.fixture
def verite(tmp_path):
    """MusicXML de la partition gravée, lue exactement (le chemin de l'appli pour un PDF numérique)."""
    pdf = G.grave(_satb(), tmp_path / 'satb.pdf')
    part = lecture.lire(pdf, tmp_path)
    xml = tmp_path / 'verite.musicxml'
    lignes.musicxml_portees(part, xml)
    return xml


def _note(racine, partie, mesure, k):
    """k-ième note (sans les silences) de la mesure d'une partie."""
    m = racine.findall('part')[partie].findall('measure')[mesure]
    return [n for n in m.findall('note') if n.find('pitch') is not None][k]


def _omr(tmp_path, verite, abime):
    """Dossier omr d'un projet : Audiveris (abîmé par « abime(racine) »), homr juste, l'arbitre a gardé Audiveris."""
    omr = tmp_path / 'projet' / 'omr'
    (omr / 'homr').mkdir(parents=True)
    shutil.copy(verite, omr / 'homr' / 'page001.musicxml')
    r = ET.parse(verite).getroot()
    abime(r)
    ET.ElementTree(r).write(omr / 'lu.musicxml', encoding='utf-8', xml_declaration=True)
    shutil.copy(omr / 'lu.musicxml', omr / 'fusion.musicxml')
    return omr


def _monte(r, partie=1, mesure=2, k=1):
    """Une note lue un ton trop haut (Audiveris)."""
    p = _note(r, partie, mesure, k).find('pitch')
    pas = 'CDEFGAB'
    i = pas.index(p.findtext('step')) + 1
    p.find('step').text = pas[i % 7]
    if i >= 7:
        p.find('octave').text = str(int(p.findtext('octave')) + 1)


def _deux(r):
    """Audiveris se trompe à la mesure 3 sur l'alto et le ténor ; homr lit juste."""
    _monte(r)
    _monte(r, partie=2, k=2)


SUSPECTES = 0.15  # seuil de « toutes les suspectes » dans l'appli


def _classement(omr):
    ctx = doute.Contexte.depuis_omr(omr)
    return sorted(doute.doutes(ctx.racine, ctx, seuil=0.0), key=lambda d: -d['indice'])


def test_lecture_juste_rien_de_douteux(tmp_path, verite):
    omr = _omr(tmp_path, verite, lambda r: None)
    ds = _classement(omr)
    assert len(ds) == 16  # 4 portées x 4 mesures
    assert all(d['indice'] < doute.SEUIL for d in ds), [(d['mesure'], d['indice'], d['raisons']) for d in ds]


def test_desaccord_des_lecteurs_en_tete(tmp_path, verite):
    # Audiveris lit une note de l'alto, mesure 3, un ton trop haut ; homr la lit juste. Sur une page par ailleurs
    # bien lue, ce désaccord seul est une mesure « suspecte » (réglage : 13 % de mesures fausses sans désaccord, plus
    # de 40 % avec) : la seule de la page, la première montrée
    omr = _omr(tmp_path, verite, _monte)
    ds = _classement(omr)
    assert (ds[0]['part'], ds[0]['rang']) == (1, 2), ds[:3]
    assert ds[0]['indice'] >= SUSPECTES > ds[1]['indice'], ds[:3]
    assert "l'autre lecteur lit autre chose ici" in ds[0]['raisons']
    seul = ds[0]['indice']
    # la même erreur sur deux portées de la même mesure : les deux se confirment
    omr = _omr(tmp_path / 'deux', verite, _deux)
    ds = _classement(omr)
    assert {(d['part'], d['rang']) for d in ds[:2]} == {(1, 2), (2, 2)}
    assert ds[1]['indice'] > seul > SUSPECTES > ds[2]['indice'], ds[:3]


def test_la_note_douteuse_est_designee(tmp_path, verite):
    # la 2e note de l'alto, mesure 3, lue un ton trop haut : c'est elle, et elle seule, que l'éditeur entoure
    E = _projet(tmp_path, verite, _monte)
    index = E.index()
    d = next(d for d in index['doutes'] if (d['part'], d['rang']) == (1, 2))
    notes = [x['id'] for x in index['portees'][1] if x['mesure'] == 2]
    assert d['notes'] == [notes[1]]
    # corrigée, la mesure ne se juge plus sur ce que lit l'autre lecteur
    E.applique('hauteur', notes[1], pas=-1)
    assert not [d for d in E.index()['doutes'] if (d['part'], d['rang']) == (1, 2) and d['indice'] >= doute.SEUIL]


def test_note_perdue_le_silence_est_designe(tmp_path, verite):
    # une noire du ténor lue comme un soupir : on entoure le soupir
    def efface(r):
        n = _note(r, 2, 1, 2)
        i = list(n).index(n.find('pitch'))
        n.remove(n.find('pitch'))
        n.insert(i, ET.Element('rest'))
    omr = _omr(tmp_path, verite, efface)
    ctx = doute.Contexte.depuis_omr(omr)
    choisies = doute._choisies(doute.lit(ctx.racine), ctx)[(2, 1)]
    assert [(n['pitch'], n['t']) for n in choisies] == [(None, 2)]


def test_voix_au_compte_faux_seule_designee():
    n = [dict(id=str(i), t=i, dur=1, pitch=60, voix=v) for i, v in enumerate('1122')]
    s = [{'compte_bon': 1.0, 'seule': 1.0}, {'compte_bon': 1.0}, {'compte': 1.0}, {'compte': 1.0, 'derniere': 1.0}]
    ids = [x['id'] for x in doute.choisit_notes(list(zip(n, s)), doute.POIDS_NOTES)]
    assert ids[0] == '3' and set(ids) <= {'2', '3'}
    s[0]['absente'] = 1.0  # contestée par l'autre lecteur
    assert '0' in [x['id'] for x in doute.choisit_notes(list(zip(n, s)), doute.POIDS_NOTES)]


def test_compte_des_temps_toujours_montre(tmp_path, verite):
    # une noire du ténor, mesure 2, lue blanche : 5 temps au lieu de 4 ; homr a lu la même chose (aucun désaccord)
    def allonge(r):
        n = _note(r, 2, 1, 0)
        n.find('duration').text = str(2 * int(n.findtext('duration')))
        n.find('type').text = 'half'
    omr = _omr(tmp_path, verite, allonge)
    shutil.copy(omr / 'lu.musicxml', omr / 'homr' / 'page001.musicxml')
    ds = _classement(omr)
    d = next(d for d in ds if (d['part'], d['rang']) == (2, 1))
    assert d['indice'] >= doute.PLANCHER_DUREE >= doute.SEUIL
    assert d['raisons'][0] == 'voix 1 : 5 temps au lieu de 4 temps'
    assert d['voix'] == ['1']


def test_chiffrage_mal_lu_ne_rend_pas_tout_douteux():
    # toutes les mesures font 6 noires sous un chiffrage de 4/4 lu à tort : c'est le chiffrage qu'il faut corriger,
    # les mesures ne sont pas fausses une à une
    mesures = ''.join(f'<measure number="{i + 1}">' + ('<attributes><divisions>1</divisions><time><beats>4</beats>'
                                                         '<beat-type>4</beat-type></time></attributes>' if not i else '')
                      + ''.join('<note><pitch><step>C</step><octave>5</octave></pitch><duration>1</duration>'
                                '<voice>1</voice><type>quarter</type></note>' for _ in range(6)) + '</measure>'
                      for i in range(6))
    r = ET.fromstring(f'<score-partwise><part-list><score-part id="P1"/></part-list><part id="P1">{mesures}</part>'
                      '</score-partwise>')
    sig = {u['mesure']: u['signaux'] for u in doute.signaux(doute.lit(r), doute.Contexte(r))}
    assert all('duree' not in s for s in sig.values())
    assert all(s.get('chiffrage') for s in sig.values())


def test_partie_plus_longue_que_la_premiere():
    # pages d'un scan mal assemblées : une partie a deux mesures de plus que la première ; le repérage doit répondre
    # (le site affichait « Aucune mesure douteuse » après un IndexError) et montrer la mesure fausse au bout
    def partie(n, fausse=None):
        return ''.join(f'<measure number="{i + 1}">' + ('<attributes><divisions>1</divisions><time><beats>4</beats>'
                                                         '<beat-type>4</beat-type></time></attributes>' if not i else '')
                       + ''.join('<note><pitch><step>C</step><octave>5</octave></pitch><duration>1</duration>'
                                 '<voice>1</voice><type>quarter</type></note>' for _ in range(5 if i == fausse else 4))
                       + '</measure>' for i in range(n))
    r = ET.fromstring('<score-partwise><part-list><score-part id="P1"/><score-part id="P2"/></part-list>'
                      f'<part id="P1">{partie(4)}</part><part id="P2">{partie(6, fausse=5)}</part></score-partwise>')
    ds = doute.doutes(r, doute.Contexte(r), seuil=0.0)
    d = next(d for d in ds if (d['part'], d['rang']) == (1, 5))
    assert d['num'] == '6' and d['raisons'][0] == 'voix 1 : 5 temps au lieu de 4 temps'


def _projet(tmp_path, verite, abime=_deux):
    """Édition (edition.musicxml) d'un projet dont le dossier omr est imité, comme Projet.edition()."""
    omr = _omr(tmp_path, verite, abime)
    E = edition.Edition(omr.parent)
    E.cree(omr / 'fusion.musicxml')
    E.omr = omr
    return E.charge()


def _douteuses(E):
    return {(d['part'], d['rang']) for d in E.index()['doutes'] if d['indice'] >= SUSPECTES}


def test_marquer_juste_puis_annuler(tmp_path, verite):
    E = _projet(tmp_path, verite)
    assert _douteuses(E) == {(1, 2), (2, 2)}
    E.applique('juste', 'm0-2')
    assert _douteuses(E) == set()
    assert E.index()['justes'] == ['0-2', '1-2', '2-2', '3-2']
    E = E.annule()
    E.omr = tmp_path / 'projet' / 'omr'
    assert _douteuses(E) == {(1, 2), (2, 2)}
    assert E.index()['justes'] == []


def test_mesure_corrigee_garde_seulement_le_compte_des_temps(tmp_path, verite):
    E = _projet(tmp_path, verite)
    note = next(x for x in E.index()['portees'][1] if x['mesure'] == 2 and not x['silence'])
    # corriger une note de la mesure de l'alto : relue, le désaccord n'y compte plus (le ténor reste douteux)...
    E.applique('hauteur', note['id'], pas=1)
    E.applique('hauteur', note['id'], pas=-1)
    assert _douteuses(E) == {(2, 2)}
    # ... mais un compte des temps faux reste montré
    E.applique('duree', note['id'], type='half')
    d = [d for d in E.index()['doutes'] if (d['part'], d['rang']) == (1, 2)]
    assert d and d[0]['indice'] >= doute.SEUIL and d[0]['raisons'][0].startswith('voix 1 : 5 temps')


def test_compte_des_temps_dans_l_index(tmp_path, verite):
    E = _projet(tmp_path, verite)
    note = next(x for x in E.index()['portees'][0] if x['mesure'] == 1 and not x['silence'])
    assert E.index()['comptes'][0][1] == [4.0, {'1': 4.0}]
    E.applique('duree', note['id'], type='eighth')
    assert E.index()['comptes'][0][1] == [4.0, {'1': 3.5}]


def _livre(chemin, largeur=2000, hauteur=3000):
    """Livre .omr minimal d'Audiveris : une page, un système de 4 portées et 4 mesures."""
    lignes_portee = ''.join(f'<staff id="{k + 1}" left="200" right="1800"><lines>'
                            + ''.join(f'<line><point x="200" y="{300 + 200 * k + 10 * j}"/>'
                                      f'<point x="1800" y="{300 + 200 * k + 10 * j}"/></line>' for j in range(5))
                            + '</lines></staff>' for k in range(4))
    piles = ''.join(f'<stack id="{k + 1}" left="{200 + 400 * k}" right="{600 + 400 * k}"/>' for k in range(4))
    feuille = (f'<sheet><picture width="{largeur}" height="{hauteur}"/><page><system id="1">{piles}'
               f'<part id="1">{lignes_portee}</part></system></page></sheet>')
    with zipfile.ZipFile(chemin, 'w') as z:
        z.writestr('sheet#1/sheet#1.xml', feuille)
        z.writestr('book.xml', '<book/>')


def test_place_des_mesures_sur_le_scan(tmp_path, verite):
    omr = _omr(tmp_path, verite, lambda r: None)
    (omr / 'essai0').mkdir()
    _livre(omr / 'essai0' / 'partition.omr')
    pl = doute.places(doute.Contexte.depuis_omr(omr))
    assert sorted(pl) == [0, 1, 2, 3]
    assert pl[2]['page'] == 1
    assert pl[2]['x0'] == pytest.approx(1000 / 2000) and pl[2]['x1'] == pytest.approx(1400 / 2000)
    assert pl[2]['sx0'] == pytest.approx(0.1) and pl[2]['sx1'] == pytest.approx(0.9)
    assert pl[2]['y0'] < 300 / 3000 < 940 / 3000 < pl[2]['y1']
    assert pl[2]['ratio'] == pytest.approx(2000 / 3000)
    # une partie de messe qui commence à la 3e mesure de la partition entière, sur la même page
    pl = doute.places(doute.Contexte.depuis_omr(omr, decalage=2))
    assert sorted(pl) == [0, 1] and pl[0]['x0'] == pytest.approx(0.5)


# --- paroles attachées aux notes ------------------------------------------------------------------------------

XML = """<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>
<score-part id="P1"><part-name>S</part-name></score-part></part-list><part id="P1">
<measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>
</attributes>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type>
<lyric number="1"><syllabic>begin</syllabic><text>Glo</text></lyric></note>
<note><pitch><step>D</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type>
<lyric number="1"><syllabic>middle</syllabic><text>ri</text></lyric>
<lyric number="2"><syllabic>single</syllabic><text>Deux</text></lyric></note>
<note><pitch><step>E</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type></note>
<note><pitch><step>F</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type>
<lyric number="1"><syllabic>end</syllabic><text>a</text></lyric></note>
<note><pitch><step>G</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type>
<chord/></note>
</measure></part></score-partwise>"""


def _edition(tmp_path):
    src = tmp_path / 'lu.musicxml'
    src.write_text(XML, encoding='utf-8')
    E = edition.Edition(tmp_path)
    E.cree(src)
    return E.charge()


def _syllabes(E):
    return [(x['texte'][:2], x['paroles']) for x in E.index()['portees'][0] if not x['silence'] and not x['accord']]


def test_note_supprimee_ses_syllabes_passent_a_la_suivante(tmp_path):
    E = _edition(tmp_path)
    ids = [x['id'] for x in E.index()['portees'][0]]
    E.applique('supprime', ids[1])  # « ri » (couplet 1) et « Deux » (couplet 2) passent au Mi, qui n'a rien
    assert _syllabes(E) == [('Do', {'1': 'Glo-'}), ('Mi', {'1': 'ri-', '2': 'Deux'}), ('Fa', {'1': 'a'})]


def test_note_changee_en_silence_ses_syllabes_restent_aux_notes(tmp_path):
    E = _edition(tmp_path)
    ids = [x['id'] for x in E.index()['portees'][0]]
    # le Mi n'a pas de syllabe : rien ne bouge ; puis le Fa (« a ») devient un silence : sa suivante n'existe pas, la
    # syllabe va à la note d'avant si elle est libre (le Mi)
    E.applique('silence', ids[2])
    E.applique('silence', ids[3])
    assert _syllabes(E) == [('Do', {'1': 'Glo-'}), ('Ré', {'1': 'ri-', '2': 'Deux'})]
    E = E.annule()
    assert _syllabes(E) == [('Do', {'1': 'Glo-'}), ('Ré', {'1': 'ri-', '2': 'Deux'}), ('Fa', {'1': 'a'})]


def test_tete_d_accord_supprimee_ses_syllabes_passent_a_l_autre_note(tmp_path):
    E = _edition(tmp_path)
    ids = [x['id'] for x in E.index()['portees'][0]]
    E.applique('supprime', ids[3])  # le Fa, tête de l'accord Fa-Sol, porte « a »
    assert _syllabes(E)[-1] == ('So', {'1': 'a'})


def test_contexte_du_scan_garde_apres_relecture_des_corrections(tmp_path, verite, monkeypatch):
    # le projet est relu depuis ses propres corrections (lu_depuis = edition.musicxml) : les lectures du scan valent
    # toujours ; une version corrigée envoyée (corrige.musicxml) les écarte
    import json
    from moteur import projet
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    omr = _omr(tmp_path, verite, _deux)
    d = omr.parent
    shutil.copy(omr / 'fusion.musicxml', d / 'corrige.musicxml')
    for lu_depuis, attendu in (('edition.musicxml', omr), ('corrige.musicxml', None)):
        (d / 'edition.musicxml').unlink(missing_ok=True)
        (d / 'etat.json').write_text(json.dumps({'id': 'projet', 'titre': 't', 'fichier': 's.pdf', 'ext': '.pdf',
                                                 'omr': 'omr/fusion.musicxml', 'lu_depuis': lu_depuis}),
                                     encoding='utf-8')
        E = projet.Projet('projet').edition()
        assert E.omr == attendu
        assert bool(_douteuses(E)) == (attendu is not None)


def test_seuil_et_niveaux_selon_la_lecture():
    """Scan lu par homr seul (site) : ses poids et son seuil, appris sur le réglage avec le homr du site ; l'index de
    l'éditeur donne le seuil et les niveaux qui vont avec."""
    class Ctx:
        seul = True
    assert doute.poids_de(Ctx()) is doute.POIDS_HOMR and doute.seuil_de(Ctx()) == doute.SEUIL_HOMR
    assert doute.seuil_de(None) == doute.SEUIL and doute.niveaux_de(None)[1] == doute.SEUIL
    assert doute.niveaux_de(Ctx())[1] == doute.SEUIL_HOMR
    # les signaux qui s'allument sur des pages lues sans faute avec homr 617 ne suffisent pas à montrer une mesure
    assert doute.indice({'mince': 1.0, 'silences': 1.0}, doute.POIDS_HOMR) < doute.SEUIL_HOMR
    # le compte des temps faux, toujours
    assert doute.indice({'duree': 1.0}, doute.POIDS_HOMR) >= doute.SEUIL_HOMR


def test_place_des_mesures_apres_ajout_ou_retrait(tmp_path, verite):
    # une mesure ajoutée ou retirée dans l'éditeur : les mesures suivantes gardent leur place sur le scan (l'extrait
    # montré à côté), et ce que les lecteurs y ont lu ; la mesure ajoutée n'a pas de place
    omr = _omr(tmp_path, verite, _monte)
    (omr / 'essai0').mkdir()
    _livre(omr / 'essai0' / 'partition.omr')
    E = edition.Edition(omr.parent)
    E.cree(omr / 'fusion.musicxml')
    E.omr = omr
    E.charge()
    x1 = E.places()[1]['x0']
    E.applique('mesure', 'm0-0', ou='apres')
    pl = E.places()
    assert sorted(pl) == [0, 2, 3, 4]
    assert pl[2]['x0'] == pytest.approx(x1)
    # le désaccord des lecteurs (alto, 3e mesure lue) suit sa mesure
    assert {(d['part'], d['rang']) for d in E.index()['doutes'] if d['indice'] >= SUSPECTES} == {(1, 3)}
    E.applique('supprime_mesure', 'm0-1')
    E.applique('supprime_mesure', 'm0-1')
    pl = E.places()
    assert sorted(pl) == [0, 1, 2] and pl[1]['x0'] == pytest.approx(1000 / 2000)
    assert {(d['part'], d['rang']) for d in E.index()['doutes'] if d['indice'] >= SUSPECTES} == {(1, 1)}
