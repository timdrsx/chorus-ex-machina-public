"""Scans lus par homr seul (site public, sans Audiveris), chantier 07q : clé de sol octaviée des ténors vue sur
l'image (cles_image), systèmes à accolade retrouvés malgré une boîte de homr qui déborde des lignes, des lignes
penchées ou des lignes fines qui ondulent (paroles_homr.sous_portees)."""
import numpy as np
import pytest

from moteur import cles_image, lecture, paroles_homr

IL = 10  # interligne des images de test


def _portee(encre, haut, gauche=40, droite=560, il=IL):
    for k in range(5):
        encre[haut + k * il, gauche:droite] = True


def _cle(encre, haut, gauche=40, huit=False, il=IL):
    """Clé de sol schématique : un trait épais qui dépasse la portée en haut et en bas (queue à 1,3 interligne sous
    la ligne du bas) ; avec huit, un petit « 8 » détaché sous la queue."""
    x0 = gauche + int(1.0 * il)
    bas = haut + 4 * il
    encre[haut - int(1.5 * il):bas + int(1.3 * il), x0:x0 + int(1.2 * il)] = True
    if huit:
        y = bas + int(1.5 * il)
        encre[y:y + il, x0 + 2:x0 + 2 + int(0.7 * il)] = True


def _page(huits, paroles_sous_cle=False):
    """Deux systèmes de deux portées ; huits : pour chaque portée du système, le « 8 » est-il dessiné."""
    encre = np.zeros((520, 600), bool)
    for s, y in enumerate((40, 280)):
        for k, h in enumerate(huits):
            haut = y + k * 110
            _portee(encre, haut)
            _cle(encre, haut, huit=h)
            if paroles_sous_cle:
                # mot de paroles sous la clé (large, pas un « 8 »)
                encre[haut + 4 * IL + 16:haut + 4 * IL + 24, 45:95] = True
    return encre


def _modele(cles=('G', 'G')):
    notes = lambda p: [{'pitch': p, 'mesure': m, 't': m - 1, 'dur': 1} for m in (1, 2)]  # noqa: E731
    return {'mesures': [{'n': 1, 'sys': 0}, {'n': 2, 'sys': 1}],
            'portees': [{'cle': c, 'armure': 0, 'notes': notes(67 - 7 * k), 'silences': []}
                        for k, c in enumerate(cles)]}


def test_portees_trouvees_sur_l_image():
    ps = cles_image.portees(_page((False, False)))
    assert len(ps) == 4
    assert ps[0]['interligne'] == pytest.approx(IL) and ps[0]['lignes'][0] == pytest.approx(40)


def test_huit_vu_sous_la_cle_des_tenors():
    encre = _page((False, True))
    ps = cles_image.portees(encre)
    assert [cles_image.huit(encre, p) for p in ps] == [False, True, False, True]


def test_paroles_sous_la_cle_ne_sont_pas_un_huit():
    encre = _page((False, False), paroles_sous_cle=True)
    assert not any(cles_image.huit(encre, p) for p in cles_image.portees(encre))


def test_tenors_descendus_d_une_octave():
    m, desc = cles_image.octavie(_modele(), _page((False, True)))
    assert desc == [1]
    assert m['portees'][1]['cle'] == 'G8b' and [n['pitch'] for n in m['portees'][1]['notes']] == [48, 48]
    assert m['portees'][0]['cle'] == 'G' and [n['pitch'] for n in m['portees'][0]['notes']] == [67, 67]


def test_pas_de_decision_si_les_portees_ne_se_comptent_pas():
    """Trois portées lues par homr pour deux systèmes de deux portées sur l'image : on ne sait pas les associer."""
    assert cles_image.octavie(_modele(('G', 'G', 'G')), _page((False, True)))[1] == []


XML = """<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Ténor</part-name></score-part></part-list>
<part id="P1">
<measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>
<clef><sign>G</sign><line>2</line></clef></attributes>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type></note>
</measure>
</part></score-partwise>
"""


def test_seconde_lecture_de_homr_ecrit_la_cle_vue_sur_l_image(tmp_path, monkeypatch):
    """Lecture sans Audiveris : la portée descendue d'après l'image est réécrite dans la partition retenue."""
    lu = tmp_path / 'lu.musicxml'
    lu.write_text(XML, encoding='utf-8')
    (tmp_path / 'homr').mkdir()
    monkeypatch.setattr(lecture, 'HOMR2', [])
    vus = []

    def cles(modele, png):
        vus.append(png.name)
        p = modele['portees'][0]
        return dict(modele, portees=[dict(p, cle='G8b', notes=[dict(n, pitch=n['pitch'] - 12) for n in p['notes']])]), [0]
    monkeypatch.setattr(lecture, '_cles_image', cles)
    sortie = lecture._seconde_lecture(lu, [1], tmp_path, None, trame='homr')
    assert vus == ['page001.png']
    m = lecture.lire_musicxml(sortie, 'omr', reprises=False)
    assert [n['pitch'] for n in m['portees'][0]['notes']] == [60] and m['portees'][0]['cle'] == 'G8b'


def test_cles_image_lit_la_page_nettoyee(tmp_path):
    import cv2
    encre = _page((False, True))
    png = tmp_path / 'page001.png'
    cv2.imencode('.png', np.where(encre, 0, 255).astype(np.uint8))[1].tofile(str(png))
    assert lecture._cles_image(_modele(), png)[1] == [1]
    assert lecture._cles_image(_modele(), tmp_path / 'absente.png')[1] == []


# --- systèmes à accolade (paroles et noms des pupitres d'un scan lu par homr seul) ----------------------------

def _accolade(hauts=(50, 150), lignes=None, pente=0.0, larg=(20, 480), forme=(300, 500)):
    encre = np.zeros(forme, bool)
    for haut in hauts:
        for k in range(5):
            y = haut + 10 * k
            for x in range(*larg):
                yy = int(round(y + pente * (x - 250) + (lignes(x) if lignes else 0)))
                encre[yy, x] = True
    return encre


def test_accolade_retrouvee_quand_la_boite_deborde_des_lignes():
    """La boîte de homr déborde souvent des lignes (notes au-dessus et au-dessous de la portée)."""
    encre = _accolade()
    b = {'gauche': 20, 'droite': 480, 'haut': 42, 'bas': 198, 'interligne': 35}
    sous = paroles_homr.sous_portees(encre, b)
    assert [(s['haut'], s['bas']) for s in sous] == [pytest.approx((50, 90), abs=1.5), pytest.approx((150, 190), abs=1.5)]


def test_accolade_retrouvee_quand_les_lignes_penchent():
    """Scan pas tout à fait droit : homr lit l'image d'origine, les lignes y penchent (ici 8 pixels sur 460)."""
    encre = _accolade(pente=8 / 460)
    b = {'gauche': 20, 'droite': 480, 'haut': 50, 'bas': 190, 'interligne': 35}
    assert len(paroles_homr.sous_portees(encre, b)) == 2


def test_accolade_retrouvee_quand_les_lignes_fines_ondulent():
    """Lignes d'un pixel qui ondulent d'une rangée à l'autre (scan) : sans épaissir, aucun long trait ne reste."""
    encre = _accolade(lignes=lambda x: (x // 10) % 2)
    b = {'gauche': 20, 'droite': 480, 'haut': 50, 'bas': 190, 'interligne': 35}
    assert len(paroles_homr.sous_portees(encre, b)) == 2


def test_portee_seule_qui_deborde_n_est_pas_coupee():
    encre = _accolade(hauts=(60,))
    b = {'gauche': 20, 'droite': 480, 'haut': 52, 'bas': 108, 'interligne': 10}
    assert paroles_homr.sous_portees(encre, b) == [b]



_PAGE_LIEE = '''<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>P1</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>2</divisions><time><beats>2</beats><beat-type>4</beat-type>
</time><clef><sign>G</sign><line>2</line></clef></attributes>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><tie type="start" /><voice>1</voice>
<type>quarter</type><notations><tied type="start" /></notations></note>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><tie type="stop" /><voice>1</voice>
<type>quarter</type><notations><tied type="stop" /></notations></note>
</measure></part></score-partwise>'''


def test_liaisons_de_homr_retirees(tmp_path):
    """Les homr récents (509, 617) lient à tort deux notes répétées : la page relue garde deux noires."""
    x = tmp_path / 'page001.musicxml'
    x.write_text(_PAGE_LIEE, encoding='utf-8')
    m = lecture._lit_omr(x)
    notes = [n for p in m['portees'] for n in p['notes']]
    assert [(n['pitch'], n['dur']) for n in notes] == [(72, 1), (72, 1)]
    assert '<tie' not in x.read_text(encoding='utf-8')


def test_systeme_reduit_range_dans_les_parties_du_haut(monkeypatch):
    """Code principal de homr : Kyrie à 2 portées puis Gloria à 4, homr ne sait pas ranger le Kyrie (il lirait chaque
    portée à part, bout à bout) ; ses portées vont aux deux parties du haut."""
    import sys
    import types
    from moteur import homr_lecteur
    homr = types.ModuleType('homr')
    sp = types.ModuleType('homr.staff_parsing')
    sp._assign_parts = lambda staffs: None
    homr.staff_parsing = sp
    monkeypatch.setitem(sys.modules, 'homr', homr)
    monkeypatch.setitem(sys.modules, 'homr.staff_parsing', sp)
    homr_lecteur._aligne_parties()
    systemes = [types.SimpleNamespace(staffs=[1, 2]), types.SimpleNamespace(staffs=[1, 2, 3, 4])]
    assert sp._assign_parts(systemes) == [(0, 1), (0, 1, 2, 3)]


def test_piano_d_un_systeme_reduit_reste_au_piano():
    """« Voix, piano » puis « trois voix, piano » : homr hésite sur la place de la voix et renonce ; le piano du premier
    système va quand même au piano, pas à la deuxième voix. Une forme inconnue garde les parties du haut."""
    from moteur.homr_lecteur import _places
    v, p = False, True
    assert _places([(v, p), (v, v, v, p)]) == [(0, 3), (0, 1, 2, 3)]
    assert _places([(v, v, v, p), (v, v), (p,)]) == [(0, 1, 2, 3), (0, 1), (3,)]
    assert _places([(p, v), (v, v, p)]) == [(0, 1), (0, 1, 2)]
    # deux systèmes aussi fournis de formes différentes : celui qui convient
    assert _places([(v, v, v), (v, v, p), (v, p)]) == [(0, 1, 2), (0, 1, 2), (0, 2)]


_DEUX_VOIX = '''<part id="P1"><measure number="1"><attributes><divisions>1</divisions></attributes>
<note><pitch><step>E</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><staff>1</staff></note>
<note><pitch><step>D</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><staff>1</staff></note>
<backup><duration>2</duration></backup>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><voice>2</voice><staff>1</staff></note>
</measure></part>'''


def test_paroles_aussi_sur_la_seconde_voix_de_la_portee():
    """homr 617 écrit sopranes et altos d'une portée comme deux voix : la note de l'alto qui attaque avec la soprane
    reçoit la même syllabe ; une soprane seule (instant 1) n'entraîne rien."""
    import xml.etree.ElementTree as ET
    from fractions import Fraction as F
    part = ET.fromstring(_DEUX_VOIX)
    autres = paroles_homr.autres_voix(part)
    assert list(autres) == [(0, F(0), 1)]
    assert [n.findtext('voice') for n in autres[(0, F(0), 1)]] == ['2']


def test_attaque_rangee_a_la_mesure_de_sa_place_dans_le_musicxml():
    """homr 617 : une partie absente des 12 premières mesures (2e chœur pendant le Kyrie) n'a pas ces mesures dans son
    flux ; son attaque prend le rang de la mesure du MusicXML où homr a écrit une note à la même place."""
    from moteur import homr_lecteur
    texte = ('<part id="P1"><measure number="1"><note/><!-- imgpos: 10, 20 --></measure></part>'
             '<part id="P2"><measure number="1"><note><rest/></note></measure>'
             '<measure number="2"><note/><!-- imgpos: 637, 1776 --></measure></part>')
    pos = {'parties': [[{'x': 10.2, 'y': 19.8, 'mesure': 0}], [{'x': 636.5, 'y': 1776.4, 'mesure': 0}]]}
    homr_lecteur.mesures_par_imgpos(pos, texte)
    assert [a['mesure'] for v in pos['parties'] for a in v] == [0, 1]


def test_systemes_releves_quand_un_systeme_a_moins_de_portees():
    """homr 617 : Kyrie à 2 portées puis Gloria à 4 sur la même page ; les systèmes viennent du relevé de la lecture
    (système et voix de chaque portée), pas du rang voix × système qui ne tombe plus juste."""
    def b(haut, s, v):
        return {'haut': haut, 'bas': haut + 40, 'gauche': 0, 'droite': 900, 'interligne': 10, 'systeme': s, 'voix': v}
    pos = {'parties': [[], [], [], []],
           'portees': {'0': b(100, 0, 0), '1': b(400, 1, 0), '2': b(200, 0, 1), '3': b(500, 1, 1), '4': b(600, 1, 2),
                       '5': b(700, 1, 3)}}
    sy = paroles_homr.systemes(pos)
    assert [[(v, i) for v, i, _ in s] for s in sy] == [[(0, 0), (1, 2)], [(0, 1), (1, 3), (2, 4), (3, 5)]]
