"""Relecture IA (chantier F) : repérage des passages douteux, garde-fous et application des corrections, sans
aucun appel à Claude (la réponse est écrite à la main)."""
from fractions import Fraction as F

import numpy as np
import pytest
from PIL import Image

from moteur import relecture as R


def _modele():
    """Une portée en 4/4, deux mesures : la 1 juste (do ré mi fa), la 2 au total faux (sol blanche seule)."""
    notes = [{'t': F(i), 'dur': F(1), 'pitch': p, 'voix': '1', 'accord': i + 1, 'mesure': 1, 'passage': 1,
              'paroles': {1: {'texte': s, 'syl': 'single'}}, 'po': False}
             for i, (p, s) in enumerate(zip((60, 62, 64, 65), ('la', 'vie', 'est', 'belle')))]
    notes.append({'t': F(4), 'dur': F(2), 'pitch': 67, 'voix': '1', 'accord': 9, 'mesure': 2, 'passage': 1,
                  'paroles': {1: {'texte': 'ô', 'syl': 'single'}}, 'po': False})
    return {'mesures': [{'n': 1, 'debut': F(0), 'duree': F(4), 'ts': [4, 4], 'passage': 1},
                        {'n': 2, 'debut': F(4), 'duree': F(4), 'ts': [4, 4], 'passage': 1},
                        {'n': 3, 'debut': F(8), 'duree': F(4), 'ts': [4, 4], 'passage': 1}],
            'portees': [{'nom': 'Soprano', 'cle': 'G', 'armure': 0, 'notes': notes, 'silences': [
                {'t': F(8), 'dur': F(4), 'voix': '1', 'mesure': 3, 'passage': 1}]}]}


def test_doute_sur_le_total_de_la_mesure():
    assert R.doutes(_modele()) == {(0, 2): ['duree']}


def test_doute_sur_desaccord_des_lecteurs():
    M = _modele()
    autre = R.remplace(M, 0, 1, [[(F(1), [60]), (F(1), [62]), (F(1), [64]), (F(1), [67])]])
    assert R.doutes(M, [autre])[(0, 1)] == ['desaccord']


def test_forme_compacte_aller_retour():
    M = _modele()
    txt = R.compacte(M['portees'][0], 1)
    assert txt == ['C4:1  D4:1  E4:1  F4:1']
    assert R.lit_voix(txt[0]) == [(F(1), [60]), (F(1), [62]), (F(1), [64]), (F(1), [65])]
    assert R.lit_voix('Bb3+D4:1.5 R:0.5 F#5:1/3') == [(F(3, 2), [58, 62]), (F(1, 2), []), (F(1, 3), [78])]


@pytest.mark.parametrize('voix, raison', [
    ([[(F(2), [67]), (F(1), [67])]], 'total'),          # 3 temps au lieu de 4
    ([[(F(2), [67]), (F(2), [30])]], 'tessiture'),      # fa#1 sous une portée de soprano
    ([[(F(4), [])]], 'syllabes'),                        # la syllabe « ô » n'aurait plus de note
])
def test_garde_fous_refusent(voix, raison):
    assert raison in R.verifie(_modele(), 0, 2, voix)


def test_correction_acceptee_et_paroles_reportees():
    M = _modele()
    rep = {'mesures': [{'portee': 0, 'mesure': 2, 'voix': ['G4:2 A4:2'], 'sur': True},
                       {'portee': 0, 'mesure': 1, 'voix': ['C4:4'], 'sur': True}]}  # mesure 1 non demandée
    M2, j = R.applique(M, rep, {(0, 2)})
    assert j['acceptees'] == [{'portee': 0, 'mesure': 2}] and j['refusees'][0]['raison'] == 'non demandée'
    m2 = sorted((n for n in M2['portees'][0]['notes'] if n['mesure'] == 2), key=lambda n: n['t'])
    assert [(n['pitch'], n['dur'], n['t']) for n in m2] == [(67, 2, 4), (69, 2, 6)]
    assert m2[0]['paroles'] == {1: {'texte': 'ô', 'syl': 'single'}} and m2[1]['paroles'] == {}
    assert R.doutes(M2) == {}


def test_reponse_incertaine_ignoree():
    M2, j = R.applique(_modele(), {'mesures': [{'portee': 0, 'mesure': 2, 'voix': ['G4:4'], 'sur': False}]}, {(0, 2)})
    assert j['incertaines'] == 1 and not j['acceptees']


def test_syllabique_des_paroles_renvoyees():
    assert R._syllabique(['Jé-', 'sus,', '', 'a-', 'men']) == [
        ('Jé', 'begin'), ('sus,', 'end'), None, ('a', 'begin'), ('men', 'end')]


def test_ligne_de_paroles_garde_fous():
    M = _modele()
    att = R.attaques(M['portees'][0], {1})
    assert R.verifie_ligne(att, 1, ['la', 'vie']) == '2 syllabes pour 4 notes'
    assert R.verifie_ligne(att, 1, ['un', 'deux', 'trois', 'quatre']) == 'ligne réécrite'
    assert R.verifie_ligne(att, 1, ['la', 'vie', 'est', 'bel-']) is None
    M2 = R.remplace_ligne(M, 0, 1, att, ['la', 'vi-', 'e', 'belle'])
    assert [R.syllabe_de(v, 1) for _, v in R.attaques(M2['portees'][0], {1})][1:3] == [
        {'texte': 'vi', 'syl': 'begin'}, {'texte': 'e', 'syl': 'end'}]


def test_portees_reperees_sur_une_image():
    a = np.full((400, 600), 245, np.uint8)
    for haut in (50, 150, 260):
        for k in range(5):
            a[haut + 8 * k:haut + 8 * k + 2, 20:580] = 30
    ps = R.portees_image(Image.fromarray(a))
    assert len(ps) == 3 and all(abs(p[2] - 8) < 1 for p in ps)
    assert R.systemes_image(Image.fromarray(a), 3) is not None and R.systemes_image(Image.fromarray(a), 2) is None


def test_ligne_corrigee_ne_prive_pas_la_seconde_voix_des_autres_couplets():
    """La syllabe corrigée va sur la note qui porte déjà les paroles : la note de la seconde voix au même instant,
    sans paroles propres, continue d'hériter de tous les couplets de la portée (lignes.py)."""
    haut = {'t': F(0), 'dur': F(1), 'pitch': 72, 'voix': '1', 'accord': 1, 'mesure': 1, 'passage': 1, 'po': False,
            'paroles': {1: {'texte': 'les', 'syl': 'single'}, 2: {'texte': 'car', 'syl': 'single'}}}
    bas = dict(haut, pitch=65, voix='2', accord=2, paroles={})
    M = {'mesures': [{'n': 1, 'debut': F(0), 'duree': F(4), 'ts': [4, 4], 'passage': 1}],
         'portees': [{'nom': 'S', 'notes': [haut, bas], 'silences': []}]}
    att = R.attaques(M['portees'][0], {1})
    M2 = R.remplace_ligne(M, 0, 2, att, ['Car'])
    h2, b2 = sorted(M2['portees'][0]['notes'], key=lambda n: -n['pitch'])
    assert h2['paroles'][2]['texte'] == 'Car' and h2['paroles'][1]['texte'] == 'les' and b2['paroles'] == {}


def test_ligne_d_un_autre_couplet_refusee():
    """Couplet perdu à la lecture : Claude recopie le couplet voisin de l'image sous le numéro demandé."""
    n = {'t': F(0), 'dur': F(1), 'pitch': 72, 'voix': '1', 'accord': 1, 'mesure': 1, 'passage': 1, 'po': False}
    notes = [dict(n, t=F(i), accord=i + 1, paroles={1: {'texte': a, 'syl': 'single'}, 2: {'texte': b, 'syl': 'single'}})
             for i, (a, b) in enumerate(zip(('un', 'deux', 'trois'), ('ah', 'bé', 'cé')))]
    att = R.attaques({'notes': notes}, {1})
    assert R.autre_couplet(att, 1, ['ah', 'bé', 'cé']) == 'couplet 2 plus proche'
    assert R.autre_couplet(att, 1, ['un', 'deux', 'troid']) is None


# --- tenue quand claude -p échoue ----------------------------------------------------------------------------------

def test_delai_depasse_ou_claude_absent_rend_none(tmp_path, monkeypatch):
    import subprocess

    def trop_long(*a, **k):
        raise subprocess.TimeoutExpired('claude', 1)
    monkeypatch.setattr(subprocess, 'run', trop_long)
    rep, compte = R.appelle('question', [Image.new('L', (10, 10), 255)], cache=tmp_path)
    assert rep is None and compte['erreur'] == 'délai dépassé'

    def absent(*a, **k):
        raise FileNotFoundError('claude')
    monkeypatch.setattr(subprocess, 'run', absent)
    rep, compte = R.appelle('question', [Image.new('L', (10, 10), 255)], cache=tmp_path)
    assert rep is None and compte['erreur'].startswith('lancement')
    assert not list(tmp_path.glob('*.json'))  # rien en cache : on pourra réessayer


def _xml_trois_systemes(f):
    notes = ''.join(f'<note><pitch><step>{s}</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice>'
                    f'<type>quarter</type><lyric number="1"><syllabic>single</syllabic><text>{t}</text></lyric></note>'
                    for s, t in zip('CDEF', ('zorg', 'blu', 'krr', 'pff')))
    mesures = ''.join(f'<measure number="{i}">' + ('<print new-system="yes"/>' if i > 1 else
                                                   '<attributes><divisions>1</divisions><time><beats>4</beats>'
                                                   '<beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line>'
                                                   '</clef></attributes>') + notes + '</measure>' for i in (1, 2, 3))
    f.write_text('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list><score-part id="P1">'
                 '<part-name>Soprano</part-name></score-part></part-list><part id="P1">' + mesures + '</part>'
                 '</score-partwise>', encoding='utf-8')


def test_quota_epuise_l_appli_garde_les_paroles_lues(tmp_path, monkeypatch):
    """Toutes les réponses manquent (quota épuisé) : deux appels au plus, puis plus rien ; le MusicXML ne change
    pas, et lire_musicxml le relit comme avant."""
    pytest.importorskip('cv2', reason='opencv absent (Python ARM64 natif, chantier H : les scans restent en x64)')
    from moteur import lecture
    xml = tmp_path / 'lu.musicxml'
    _xml_trois_systemes(xml)
    (tmp_path / 'pages').mkdir()
    Image.new('L', (600, 800), 255).save(tmp_path / 'pages' / 'page001.png')
    avant = xml.read_bytes()
    appels = []

    def quota(*a, **k):
        appels.append(1)
        return None, {'secondes': 0.1, 'erreur': True}
    monkeypatch.setattr(R, 'appelle', quota)
    j = R.paroles_fichier(xml, tmp_path / 'pages')
    assert len(appels) == R.ECHECS_MAX and j['abandon'] and j['echecs'] == R.ECHECS_MAX
    assert xml.read_bytes() == avant
    lu = lecture.lire_musicxml(xml, 'omr', reprises=False)
    assert [n['paroles'][1]['texte'] for n in lu['portees'][0]['notes']][:4] == ['zorg', 'blu', 'krr', 'pff']


def test_option_desactivee_par_defaut(monkeypatch):
    monkeypatch.delenv('CHORUS_RELECTURE_IA', raising=False)
    assert not R.active()
