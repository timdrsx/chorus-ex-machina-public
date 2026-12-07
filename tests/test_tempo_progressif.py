"""Changements de tempo progressifs : rampe de la carte des temps (`chant.CarteTemps`, temps = intégrale de
60 / qpm), rampes tirées des « rit. », « accel. », « a tempo » écrits (module `agogique`), lus dans un MusicXML et
dans un PDF gravé."""
import math
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N
from moteur import agogique, chant, lecture


# --- carte des temps --------------------------------------------------------------------------------

def test_rampe_vers_le_tempo_suivant():
    # 60 -> 120 sur 4 noires : intégrale de 60 / (60 + 15 x) = 4 ln 2, puis 120 tout droit
    c = chant.CarteTemps(8, [{'t': 0, 'qpm': 60, 'progressif': True}, {'t': 4, 'qpm': 120}])
    assert abs(c(2) - 4 * math.log(90 / 60)) < 1e-9
    assert abs(c(4) - 4 * math.log(2)) < 1e-9
    assert abs(c(8) - (4 * math.log(2) + 2)) < 1e-9
    # continue : pas de saut à la fin de la rampe, pulsation au milieu = 90
    assert abs(c(F(4) - F(1, 10 ** 6)) - c(4)) < 1e-5
    assert abs(c.qpm_a(2) - 90) < 1e-9 and abs(c.qpm_a(5) - 120) < 1e-9


def test_rampe_vers_qpm_fin_puis_palier():
    # 120 -> 60 sur 4 noires (rit.), puis retour à 120 : 4 ln 2 aussi (symétrique), puis 2 s pour 4 noires
    c = chant.CarteTemps(8, [{'t': 0, 'qpm': 120, 'progressif': True, 'qpm_fin': 60}, {'t': 4, 'qpm': 120}])
    assert abs(c(4) - 4 * math.log(2)) < 1e-9 and abs(c.total - (4 * math.log(2) + 2)) < 1e-9
    # sans tempo suivant : la rampe va jusqu'à la fin
    d = chant.CarteTemps(4, [{'t': 0, 'qpm': 120, 'progressif': True, 'qpm_fin': 60}])
    assert abs(d.total - 4 * math.log(2)) < 1e-9
    # vitesse : tout est divisé d'autant
    v = chant.CarteTemps(4, [{'t': 0, 'qpm': 120, 'progressif': True, 'qpm_fin': 60}], vitesse=2.0)
    assert abs(v.total - 2 * math.log(2)) < 1e-9


def test_point_d_orgue_dans_une_rampe():
    # le point d'orgue [2, 3) coupe la rampe en trois morceaux : chacun repart de la pulsation de la rampe
    c = chant.CarteTemps(4, [{'t': 0, 'qpm': 60, 'progressif': True, 'qpm_fin': 120}],
                         points_orgue=[(F(2), F(3))], allonge=2.0)
    att = 4 * math.log(90 / 60) + 2 * 4 * math.log(105 / 90) + 4 * math.log(120 / 105)
    assert abs(c.total - att) < 1e-9


def test_sans_rampe_la_cle_ne_change_pas():
    c = chant.CarteTemps(8, [{'t': 0, 'qpm': 60}, {'t': 4, 'qpm': 120}])
    assert c.cle() == (c.q, c.s, c.spq)   # pistes déjà générées : même clé de cache qu'avant les rampes
    r = chant.CarteTemps(8, [{'t': 0, 'qpm': 60, 'progressif': True}, {'t': 4, 'qpm': 120}])
    assert len(r.cle()) == 4


# --- indications écrites ----------------------------------------------------------------------------

def test_classe_les_indications():
    assert agogique.classe('rit.') == ('rit', 0.85)
    assert agogique.classe('cresc. e rit.')[0] == 'rit'
    assert agogique.classe('rall.')[0] == 'rit' and agogique.classe('allargando')[0] == 'rit'
    assert agogique.classe('accel.') == ('accel', 1.15)
    assert abs(agogique.classe('poco rit.')[1] - 0.925) < 1e-9
    assert abs(agogique.classe('molto rit.')[1] - 0.75) < 1e-9
    assert agogique.classe('poco a poco rit.')[1] == 0.85
    assert agogique.classe('a tempo')[0] == 'a_tempo' and agogique.classe('Tempo I')[0] == 'a_tempo'
    for autre in ('riten.', 'rit', 'Spirit', 'dim.', 'Andante', 'Gloria', ''):
        assert agogique.classe(autre)[0] is None, autre


def mesures(n=8):
    return [{'n': i + 1, 'debut': F(4 * i), 'duree': F(4)} for i in range(n)]


def test_rit_sans_fin_ecrite_couvre_quatre_mesures_puis_reprend():
    out = agogique.rampes([{'t': F(0), 'qpm': 100}], [{'t': F(8), 'texte': 'rit.'}], mesures(), [], F(32))
    assert [(x['t'], x['qpm'], x.get('qpm_fin')) for x in out] == [(0, 100, None), (8, 100, 85.0), (24, 100, None)]
    assert out[1]['progressif']


def test_rit_jusqu_au_point_d_orgue_puis_a_tempo():
    out = agogique.rampes([{'t': F(0), 'qpm': 100}], [{'t': F(8), 'texte': 'rit.'}], mesures(), [(F(14), F(16))],
                          F(32))
    assert [(x['t'], x['qpm']) for x in out] == [(0, 100), (8, 100), (14, 85.0), (16, 100)]


def test_rit_arrete_par_a_tempo_ou_double_barre_ou_fin():
    ind = [{'t': F(8), 'texte': 'rit.'}, {'t': F(12), 'texte': 'a tempo'}]
    out = agogique.rampes([{'t': F(0), 'qpm': 100}], ind, mesures(), [], F(32))
    assert [(x['t'], x['qpm']) for x in out] == [(0, 100), (8, 100), (12, 100)]
    out = agogique.rampes([{'t': F(0), 'qpm': 100}], [{'t': F(8), 'texte': 'rit.'}, {'t': F(16), 'barre': True}],
                          mesures(), [], F(32))
    assert [x['t'] for x in out] == [0, 8, 16]
    # « poco rall. » puis « più rall. » : la seconde repart d'où la première arrive ; « a tempo » rend le tempo d'avant
    ind = [{'t': F(8), 'texte': 'poco rall.'}, {'t': F(12), 'texte': 'più rall.'}, {'t': F(20), 'texte': 'a tempo'}]
    out = agogique.rampes([{'t': F(0), 'qpm': 100}], ind, mesures(), [], F(32))
    assert [(x['t'], x['qpm'], x.get('qpm_fin')) for x in out] == [(0, 100, None), (8, 100, 92.5), (12, 92.5, 78.62),
                                                                   (20, 100, None)]
    # rit. final : jusqu'au bout, sans retour
    out = agogique.rampes([{'t': F(0), 'qpm': 100}], [{'t': F(24), 'texte': 'rit.'}], mesures(), [], F(32))
    assert [(x['t'], x.get('qpm_fin')) for x in out] == [(0, None), (24, 85.0)]


def test_rit_vers_un_tempo_ecrit_plus_lent_et_paliers_deja_joues():
    # « rit. » qui mène à un Adagio écrit : la rampe va jusqu'à lui, vers sa pulsation
    out = agogique.rampes([{'t': F(0), 'qpm': 100}, {'t': F(12), 'qpm': 60}], [{'t': F(8), 'texte': 'rit.'}],
                          mesures(), [], F(32))
    assert [(x['t'], x['qpm'], x.get('progressif'), x.get('qpm_fin')) for x in out] == [
        (0, 100, None, None), (8, 100, True, None), (12, 60, None, None)]
    # ralenti déjà joué par paliers dans le fichier : gardé tel quel
    pal = [{'t': F(0), 'qpm': 100}, {'t': F(9), 'qpm': 95}, {'t': F(10), 'qpm': 90}, {'t': F(16), 'qpm': 100}]
    assert agogique.rampes(pal, [{'t': F(8), 'texte': 'rit.'}], mesures(), [], F(32)) == pal


# --- lecture -------------------------------------------------------------------------------------

def _xml(chemin, directions):
    """Soprano, 6 mesures de rondes ; directions = {mesure (1..): xml placé avant la note}."""
    mes = []
    for i in range(1, 7):
        attr = ('<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>'
                '<clef><sign>G</sign><line>2</line></clef></attributes>' if i == 1 else '')
        tempo = ('<direction placement="above"><direction-type><words>Andante</words></direction-type>'
                 '<sound tempo="100"/></direction>' if i == 1 else '')
        mes.append(f'<measure number="{i}">{attr}{tempo}{directions.get(i, "")}'
                   '<note><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><type>half</type>'
                   '<lyric number="1"><syllabic>single</syllabic><text>la</text></lyric></note>'
                   '<note><pitch><step>D</step><octave>5</octave></pitch><duration>2</duration><type>half</type>'
                   '<lyric number="1"><syllabic>single</syllabic><text>la</text></lyric></note></measure>')
    chemin.write_text('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>'
                      '<score-part id="P1"><part-name>Soprano</part-name></score-part></part-list>'
                      f'<part id="P1">{"".join(mes)}</part></score-partwise>', encoding='utf-8')
    return chemin


def test_rit_avec_trait_lu_dans_un_musicxml(tmp_path):
    rit = ('<direction placement="above"><direction-type><words font-style="italic">rit.</words></direction-type>'
           '<direction-type><dashes type="start"/></direction-type></direction>')
    stop = '<direction><direction-type><dashes type="stop"/></direction-type></direction>'
    p = lecture.lire_musicxml(_xml(tmp_path / 'rit.musicxml', {3: rit, 5: stop}), 'MusicXML')
    assert [(x['t'], x['qpm'], bool(x.get('progressif')), x.get('qpm_fin')) for x in p['tempos']] == [
        (0, 100, False, None), (8, 100, True, 85.0), (16, 100, False, None)]


def test_rit_sans_trait_lu_dans_un_musicxml_va_au_point_d_orgue(tmp_path):
    rit = '<direction placement="above"><direction-type><words>rit.</words></direction-type></direction>'
    f = _xml(tmp_path / 'po.musicxml', {4: rit})
    # point d'orgue sur la dernière blanche de la mesure 5
    s = f.read_text(encoding='utf-8')
    k = [i for i in range(len(s)) if s.startswith('<measure number="5">', i)][0]
    j = s.index('<step>D</step>', k)
    j = s.index('<lyric', j)
    f.write_text(s[:j] + '<notations><fermata/></notations>' + s[j:], encoding='utf-8')
    p = lecture.lire_musicxml(f, 'MusicXML')
    assert [(x['t'], x['qpm']) for x in p['tempos']] == [(0, 100), (12, 100), (18, 85.0), (20, 100)]


def _piece(annotations=(), paroles=None):
    ms = [Mesure([[[N(('C5',), F(2)), N(('D5',), F(2))]]]) for _ in range(5)]
    ms[2] = Mesure([[[N(('C5',), F(2), annotations=annotations, paroles=paroles or {}), N(('D5',), F(2))]]])
    return G.Partition([G.Portee('Soprano')], [G.Systeme([0], ms)])


def test_rit_lu_dans_un_pdf_grave(lire):
    m = lire(_piece(annotations=((0.0, -3.0, 'rit.', 'tiit', 10.0),)))
    t = [x for x in m['tempos'] if x.get('progressif')]
    assert len(t) == 1 and t[0]['t'] == 8 and t[0]['qpm_fin'] == round(agogique.TEMPO_DEFAUT * 0.85, 2)


def test_syllabe_rit_des_paroles_n_est_pas_un_ralenti(lire):
    # « Spi-rit. » : la syllabe est sur la ligne des paroles, avec les autres
    paroles = {1: ('rit.', 'end')}
    part = _piece(paroles=paroles)
    for k, mm in enumerate(part.systemes[0].mesures):
        if k != 2:
            mm.portees[0][0][0].paroles[1] = ('la', 'single')
    m = lire(part)
    assert not any(x.get('progressif') for x in m['tempos'])
