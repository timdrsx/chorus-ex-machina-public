"""Lecteur de répétition (chantier 11), calculs de la page : mesure jouée, départ d'une mesure, équilibre des voix, mesure
sous la souris (appli/web/repetition.js, fonctions pures jouées ici sous Deno ; tests sautés sans Deno)."""
import json
import shutil
import subprocess

import pytest

from conftest import APPLI

DENO = shutil.which('deno')
pytestmark = pytest.mark.skipif(DENO is None, reason='Deno absent : repetition.js non testé')

# deux mesures d'introduction non rendues, puis une reprise
MESURES = [{'num': '1', 'passage': 1, 'debut': None}, {'num': '2', 'passage': 1, 'debut': None},
           {'num': '3', 'passage': 1, 'debut': 4.6}, {'num': '4', 'passage': 1, 'debut': 8.6},
           {'num': '3', 'passage': 2, 'debut': 12.6}, {'num': '4', 'passage': 2, 'debut': 16.6}]
VOIX = [{'nom': 'Soprano', 'place': -0.6, 'piano': True}, {'nom': 'Alto', 'place': 0, 'piano': False},
        {'nom': 'Basse', 'place': 0.6, 'piano': False}]


def _js(code):
    src = (APPLI / 'web' / 'repetition.js').read_text(encoding='utf-8')
    prog = src + f'\nconst M = {json.dumps(MESURES)}, V = {json.dumps(VOIX)};\nconsole.log(JSON.stringify({code}));\n'
    r = subprocess.run([DENO, 'run', '--quiet', '-'], input=prog, capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_mesure_jouee_et_depart():
    # décompte, premier temps exact, juste avant et juste après une barre, au-delà de la fin
    assert _js('[0, 4.6, 8.59, 8.6, 12.7, 99].map(t => mesureA(M, t))') == [2, 2, 2, 3, 4, 5]
    assert _js('mesureA([], 3)') == -1 and _js('mesureA([{debut: null}], 3)') == -1
    # une mesure d'introduction renvoie à la première rendue ; la seconde fois a son propre départ
    assert _js('[0, 2, 4].map(i => debutMesure(M, i))') == [4.6, 4.6, 12.6]
    assert _js('[nomMesure(M[3]), nomMesure(M[4]), enClair(65.9)]') == ['mesure 4', 'mesure 3 (2e fois)', '1:05']


def test_equilibre_des_voix():
    r = _js("['devant', 'choeur', 'sans'].map(m => equilibre(V, 'Alto', m))")
    devant, choeur, sans = r
    assert devant['Alto'] == {'gain': 1, 'place': 0}
    assert devant['Basse']['place'] == 0.6 and abs(devant['Basse']['gain'] - 10 ** -0.5) < 1e-9
    assert {x['gain'] for x in choeur.values()} == {0.6}
    assert sans['Alto']['gain'] == 0 and sans['Soprano']['gain'] == 0.6
    x = _js("equilibre(V, 'Alto', 'choeur', {Alto: {db: -6}, Basse: {db: 6, muet: true}})")
    assert abs(x['Alto']['gain'] - 0.6 * 10 ** (-6 / 20)) < 1e-9 and x['Basse']['gain'] == 0


def test_voix_proposee():
    # retenue si elle existe encore ; sinon la première voix chantée, pas une voix jouée au piano
    assert _js("[maVoixDepart(V, 'Basse'), maVoixDepart(V, 'Partie'), maVoixDepart([V[0]], null)]") == ['Basse', 'Alto',
                                                                                                         'Soprano']


def test_instruments_jamais_proposes():
    v = "[{nom: 'Instruments (piano)', piano: true, instruments: true}, {nom: 'Alto'}]"
    assert _js(f"maVoixDepart({v}, 'Instruments (piano)')") == 'Alto'


def test_mesure_sous_la_souris():
    rects = '[{x0: 0, x1: 50, y0: 0, y1: 80}, {x0: 50, x1: 100, y0: 0, y1: 80}, {x0: 0, x1: 50, y0: 84, y1: 160}]'
    points = [(10, 40), (70, 90), (10, 83), (10, 200), (120, 40)]
    assert _js(f'{json.dumps(points)}.map(([x, y]) => rectangleSous({rects}, x, y))') == [0, 1, 2, -1, -1]


def test_decompte():
    # levée d'une noire puis 4/4 : on compte la mesure entière ; un temps allongé ne ralentit pas les clics
    m = [{'debut': 4.6, 'fin': 5.6, 'temps': [4.6]}, {'debut': 5.6, 'fin': 9.6, 'temps': [5.6, 6.6, 7.6, 8.6]},
         {'debut': 9.6, 'fin': 14.6, 'temps': [9.6, 11.6, 12.6, 13.6]}, {'debut': 14.6, 'fin': 16.6, 'temps': [14.6]}]
    r = _js(f'[0, 1, 2, 3].map(i => decompteDe({json.dumps(m)}, i))')
    assert [x['n'] for x in r] == [4, 4, 4, 1]
    assert all(abs(x['pas'] - v) < 1e-9 for x, v in zip(r, (1, 1, 1, 2)))


def test_bornes_de_la_boucle():
    assert _js('[bornesBoucle(M, 4, 2), bornesBoucle(M, 0, 3), bornesBoucle(M, 5, 9)]') == [
        {'a': 2, 'b': 4}, {'a': 2, 'b': 3}, {'a': 5, 'b': 5}]


def test_un_tour():
    # à 50 %, quatre clics d'une seconde en durent deux ; la respiration (0,6 s) passe sous le dernier
    r = _js('prepareTour({t0: 4.6, fin: 8.6, vitesse: 0.5, compte: {n: 4, pas: 1}, debut: 0.6})')
    assert r['clics'] == [0, 2, 4, 6] and r['musique'] == 8 and r['duree'] == 16
    assert abs(r['jeu'] - 6.8) < 1e-9 and abs(r['de'] - 4.0) < 1e-9
    # sans décompte ni respiration : le son part tout de suite, la boucle dure exactement son passage
    r = _js('prepareTour({t0: 4, fin: 10, vitesse: 1})')
    assert r == {'duree': 6, 'jeu': 0, 'de': 4, 'musique': 0, 'clics': []}


def test_tempo_des_pistes():
    # introduction non rendue, puis levée : la pulsation est celle du décompte, l'unité vient du chiffrage
    m = [{'debut': None, 'fin': None, 'temps': []}, {'debut': 4.6, 'fin': 5.2, 'temps': [4.6]},
         {'debut': 5.2, 'fin': 6.5333, 'temps': [5.2, 5.8667]}]
    assert _js(f'tempoPistes({json.dumps(m)}, [[4, 4], [6, 8], [6, 8]])') == {'bpm': 90, 'ts': [6, 8]}
    x = ('<score-partwise><part-list><part-name>A</part-name></part-list><part id="P1"><measure number="1"><attributes><time>'
         '<beats>6</beats> <beat-type>8</beat-type></time></attributes></measure><measure number="2"/><measure number="3">'
         '<time><beats>2</beats><beat-type>2</beat-type></time></measure></part><part id="P2"><measure/></part></score-partwise>')
    assert _js(f'chiffrages({json.dumps(x)})') == [[6, 8], [6, 8], [2, 2]]
    assert _js("chiffrages('')") == []


def test_tempo_choisi():
    # plus lent, plus rapide, hors bornes (moitié et double), celui des pistes, illisible
    assert _js('[60, 96.54, 10, 500, 72.52, 0, NaN, null].map(x => tempoPermis(x, 72.5))') == [60, 96.5, 37, 145, None, None,
                                                                                               None, None]


def test_un_tour_plus_rapide():
    # au double : les clics et la musique durent deux fois moins
    r = _js('prepareTour({t0: 4.6, fin: 8.6, vitesse: 2, compte: {n: 4, pas: 1}, debut: 0.6})')
    assert r['clics'] == [0, 0.5, 1, 1.5] and r['musique'] == 2 and r['duree'] == 4 and abs(r['jeu'] - 1.7) < 1e-9


def test_trait_dans_la_mesure():
    # 4/4 dont le dernier temps traîne (« rit. ») ; notes aux temps 1, 3 et 4, place de chacune dans la mesure
    m = "{debut: 10, fin: 16, temps: [10, 11, 12, 13]}"
    p = _js(f'pointsTrait({m}, 4, [[0, 0.2], [2, 0.5], [3, 0.8]])')
    assert p == [[10, 0.2], [12, 0.5], [13, 0.8], [16, 1]]
    assert _js(f'[9, 11, 14.5, 20].map(t => interpole({json.dumps(p)}, t))') == pytest.approx([0.2, 0.35, 0.9, 1])
    # sans note au début, du bord gauche ; une note gravée plus à gauche que la précédente ne fait pas reculer le trait
    assert _js(f'pointsTrait({m}, 4, [[2, 0.5], [3, 0.4]])') == [[10, 0], [12, 0.5], [16, 1]]
    # levée de deux temps et demi : les temps ne la partagent pas également, allure égale
    assert _js('pointsTrait({debut: 0, fin: 5, temps: [0, 2]}, 2.5, [[0, 0.1], [2, 0.6]])') == [[0, 0.1], [4, 0.6], [5, 1]]


def test_enregistrement_lent():
    # sans les débuts de mesure de la version lente (pistes d'avant) : tout s'étire, sauf les 0,6 s de respiration
    m = '[{debut: null, fin: null}, {debut: 4.6, fin: 8.6}, {debut: 8.6, fin: 12.6}]'
    assert _js(f'correspondance({{mesures: {m}}}, 0.5)') == [[0, 0], [8.6, 4.6], [16.6, 8.6], [24.6, 12.6]]
    r = f"{{mesures: {m}, lents: {{'0.5': [null, 8.6, 17, 25]}}}}"
    assert _js(f'correspondance({r}, 0.5)') == [[0, 0], [8.6, 4.6], [17, 8.6], [25, 12.6]]


def test_repere_du_moteur_et_de_la_page_a_la_meme_version():
    from moteur import mixage
    assert _js('VERSION_REPERE') == mixage.VERSION_REPERE


def test_cadre_de_la_partition():
    # (système, place, écran, échelle) -> le cadre tient toutes les voix ; gravure rapetissée seulement si la place manque
    assert _js('cadrePartition(600, 700, 900, 38)') == {'hauteur': 624, 'echelle': 38}
    assert _js('cadrePartition(100, 700, 1000, 38)') == {'hauteur': 620, 'echelle': 38}  # une voix : plusieurs systèmes visibles
    r = _js('cadrePartition(600, 500, 740, 38)')
    assert r['echelle'] < 38 and 600 * r['echelle'] / 38 + 24 <= 510
    assert _js('cadrePartition(2000, 400, 600, 38)') == {'hauteur': 510, 'echelle': 24}  # jamais plus que l'écran
