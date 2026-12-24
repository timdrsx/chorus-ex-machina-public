"""Scans lus par homr seul, sans Audiveris (chantier 07h) : chemin de lecture.omr et paroles posées à la place des
notes donnée par homr (paroles_homr)."""
import json
import xml.etree.ElementTree as ET
from fractions import Fraction as F

import pytest

PIL = pytest.importorskip('PIL')
from PIL import Image, ImageDraw  # noqa: E402

from moteur import lecture, lignes, paroles_homr  # noqa: E402

XML = """<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Voix</part-name></score-part></part-list>
<part id="P1">
<measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>
<clef><sign>G</sign><line>2</line></clef></attributes>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type></note>
<note><pitch><step>D</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type></note>
<note><pitch><step>E</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type></note>
<note><rest/><duration>1</duration><voice>1</voice><type>quarter</type></note>
</measure>
<measure number="2">
<note><pitch><step>F</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>half</type></note>
<note><pitch><step>A</step><octave>4</octave></pitch><duration>2</duration><voice>1</voice><type>half</type></note>
<note><chord/><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>half</type></note>
</measure>
</part></score-partwise>
"""
# attaques de homr (mesure, instant en noires, x sur la page) ; le silence n'a pas de syllabe
ATTAQUES = [(0, 0, 100), (0, 1, 180), (0, 2, 260), (1, 0, 380), (1, 2, 460)]
SYLLABES = ['lu', 'mi', 'ne', 'bel', 'le']


def _page(dossier):
    h = dossier / 'homr'
    h.mkdir(parents=True)
    img = Image.new('L', (600, 260), 255)
    d = ImageDraw.Draw(img)
    for k in range(5):
        d.line([(50, 60 + 10 * k), (560, 60 + 10 * k)], fill=0, width=1)
    for _, _, x in ATTAQUES:  # syllabes sous la portée
        d.rectangle([x - 10, 125, x + 10, 132], fill=0)
    img.save(h / 'page001.png')
    parties = [[{'portee': 0, 'mesure': m, 'rang': i, 't': t, 'x': x, 'y': 80, 'silence': False}
                for i, (m, t, x) in enumerate(ATTAQUES)]
               + [{'portee': 0, 'mesure': 0, 'rang': 9, 't': 3, 'x': 330, 'y': 80, 'silence': True}]]
    pos = {'echelle': 1.0, 'recadree': False, 'largeur': 600, 'hauteur': 260, 'parties': parties,
           'portees': {'0': {'gauche': 50, 'droite': 560, 'haut': 60, 'bas': 100, 'interligne': 10}}}
    (h / 'page001.positions.json').write_text(json.dumps(pos), encoding='utf-8')


def _lecteur(crops):
    """Lecteur factice : les syllabes, chacune centrée sous son attaque (x relatifs à la boîte, qui commence à
    gauche - 3 interlignes = 20)."""
    lettres = []
    for s, (_, _, x) in zip(SYLLABES, ATTAQUES):
        x0 = x - 20 - 4 * len(s)
        lettres += [(c, x0 + 8 * i, x0 + 8 * i + 7, 95.0) for i, c in enumerate(s)] + [(' ', 0, 0, 95.0)]
    return [lettres for _ in crops]


def test_paroles_posees_sur_les_notes_de_homr(tmp_path):
    _page(tmp_path)
    xml = tmp_path / 'lu.musicxml'
    xml.write_text(XML, encoding='utf-8')
    n = paroles_homr.pose(xml, tmp_path, [1], lecteurs=[_lecteur], lexique=None)
    assert n == 5
    root = ET.parse(xml).getroot()
    lues = [(m.get('number'), n_.findtext('pitch/step'), n_.findtext('lyric/text'))
            for m in root.iter('measure') for n_ in m.findall('note') if n_.find('lyric') is not None]
    assert lues == [('1', 'C', 'lu'), ('1', 'D', 'mi'), ('1', 'E', 'ne'), ('2', 'F', 'bel'), ('2', 'A', 'le')]


def test_syllabe_lue_un_peu_loin_de_sa_note_est_posee(tmp_path):
    """La première syllabe est écrite à 2 interlignes de sa note, seule attaque libre : elle est posée (la place des
    notes que donne homr n'est pas exacte), sans déplacer les autres."""
    _page(tmp_path)
    xml = tmp_path / 'lu.musicxml'
    xml.write_text(XML, encoding='utf-8')

    def decale(crops):
        return [[(c, a - 20, b - 20, k) if i < 2 else (c, a, b, k) for i, (c, a, b, k) in enumerate(ligne)]
                for ligne in _lecteur(crops)]
    assert paroles_homr.pose(xml, tmp_path, [1], lecteurs=[decale], lexique=None) == 5
    assert ET.parse(xml).getroot().find('.//note').findtext('lyric/text') == 'lu'


def test_mots_colles_separes_sur_le_chemin_du_site(tmp_path):
    """« mine » lu sans espace sous deux notes serrées : « mi » et « ne » vont chacun à la leur."""
    from moteur import ocr_paroles
    _page(tmp_path)
    f = tmp_path / 'homr' / 'page001.positions.json'
    pos = json.loads(f.read_text(encoding='utf-8'))
    next(a for a in pos['parties'][0] if a['x'] == 260)['x'] = 196
    f.write_text(json.dumps(pos), encoding='utf-8')
    xml = tmp_path / 'lu.musicxml'
    xml.write_text(XML, encoding='utf-8')

    def colle(crops):
        lettres = []
        for s, x in (('lu', 100), ('mine', 188), ('bel', 380), ('le', 460)):
            x0 = x - 20 - 4 * len(s)
            lettres += [(c, x0 + 8 * i, x0 + 8 * i + 7, 95.0) for i, c in enumerate(s)] + [(' ', 0, 0, 95.0)]
        return [lettres for _ in crops]
    mots = {s: 50 for s in SYLLABES}
    assert paroles_homr.pose(xml, tmp_path, [1], lecteurs=[colle], lexique=ocr_paroles.Lexique(mots, mots)) == 5
    assert [e.text for e in ET.parse(xml).getroot().iter('text')] == SYLLABES


def test_chemin_du_site_lit_des_bandes_resserrees(monkeypatch):
    """Les paroles de homr seul sont lues par un PP-OCR à bandes resserrées ; celles d'Audiveris non."""
    demandes = []
    monkeypatch.setattr(paroles_homr.ocr_paroles, 'PPOCR', 'x')
    monkeypatch.setattr(paroles_homr.ocr_paroles, 'MODELE', None)
    monkeypatch.setattr(paroles_homr.ocr_paroles.Lexique, 'charge', classmethod(lambda cls: object()))
    monkeypatch.setattr(paroles_homr.ocr_paroles, 'ppocr_decodeur',
                        lambda lexique, serre=False, **k: demandes.append(serre) or (lambda ims: []))
    paroles_homr.lecteurs_et_lexique()
    assert demandes == [True]


def test_portees_de_homr_rangees_par_systeme():
    """homr numérote les portées voix par voix (voix × systèmes + système) : chaque système regroupe ses portées de
    haut en bas."""
    b = lambda h: {'haut': h, 'bas': h + 40, 'gauche': 0, 'droite': 500, 'interligne': 10}  # noqa: E731
    pos = {'parties': [[], []], 'portees': {'0': b(100), '1': b(400), '2': b(200), '3': b(500)}}
    assert [[i for _, i, _ in sy] for sy in paroles_homr.systemes(pos)] == [[0, 2], [1, 3]]


def test_notes_xml_premiere_note_de_chaque_instant():
    part = ET.fromstring(XML).find('part')
    idx = paroles_homr.notes_xml(part)
    assert sorted(k for k in idx if len(k) == 2) == [(0, F(0)), (0, F(1)), (0, F(2)), (1, F(0)), (1, F(2))]
    assert idx[(0, F(1), 1)] is idx[(0, F(1))]
    assert idx[(1, F(2))].findtext('pitch/step') == 'A'


def test_scan_lu_par_homr_seul_sans_audiveris(tmp_path, monkeypatch):
    """CHORUS_SCANS=homr (le site) : homr lit chaque page, Audiveris n'est jamais appelé, l'arbitre passe sur la
    trame de homr."""
    x = tmp_path / 'homr' / 'page001.musicxml'
    x.parent.mkdir()
    x.write_text(XML, encoding='utf-8')
    appels = []
    monkeypatch.setattr(lecture, '_homr', lambda png, programme=None: appels.append(png) or x)
    trames = []
    monkeypatch.setattr(lecture, '_seconde_lecture',
                        lambda lu, pages, out, progres=None, trame='audiveris': trames.append(trame) or lu)
    monkeypatch.setattr(paroles_homr, 'pose', lambda *a, **k: 0)
    lu, illisibles = lecture._homr_seul(tmp_path, 1)
    assert appels and trames == ['homr'] and illisibles == []
    assert ET.parse(lu).getroot().find('part') is not None


def test_titre_de_partie_lu_au_dessus_du_systeme(tmp_path):
    """Messe lue par homr seul (pas de livre d'Audiveris) : le titre écrit au-dessus d'un système, à gauche, ouvre
    une partie ; un texte qui commence loin à droite (indication de tempo) n'en est pas un."""
    from moteur import parties
    h = tmp_path / 'homr'
    h.mkdir()
    img = Image.new('L', (600, 400), 255)
    d = ImageDraw.Draw(img)
    portees = {}
    for s, haut in enumerate((80, 260)):
        for k in range(5):
            d.line([(50, haut + 10 * k), (560, haut + 10 * k)], fill=0, width=1)
        portees[str(s)] = {'gauche': 50, 'droite': 560, 'haut': haut, 'bas': haut + 40, 'interligne': 10}
    d.rectangle([55, 50, 110, 62], fill=0)    # « Kyrie » au-dessus du 1er système, à gauche
    d.rectangle([400, 230, 470, 242], fill=0)  # « Andante » au-dessus du 2e, à droite
    img.save(h / 'page001.png')
    pos = {'recadree': False, 'parties': [[]], 'portees': portees}
    (h / 'page001.positions.json').write_text(json.dumps(pos), encoding='utf-8')
    part = {'mesures': [{'orig': i, 'page': 1, 'sys': i // 2} for i in range(4)]}

    def lecteur(images):
        return [[(c, 0, 1, 90.0) for c in ('Kyrie' if im.size[0] < 100 else 'Gloria')] for im in images]
    assert parties.titres_homr(tmp_path, part, lecteur) == {0: 'Kyrie'}


def test_titres_d_un_scan_sans_livre_lus_par_homr(tmp_path, monkeypatch):
    from moteur import parties
    (tmp_path / 'omr').mkdir()
    monkeypatch.setattr(parties, 'titres_homr', lambda dossier, part, lecteur=None: {0: 'Kyrie'})
    assert parties.titres({'omr': True, 'source': 'scan', 'mesures': []}, tmp_path / 'x.pdf', tmp_path) == {0: 'Kyrie'}


def test_systeme_a_accolade_coupe_en_deux_portees():
    """homr lit un système à accolade (SATB serré) comme une seule portée dont la boîte couvre les deux : les deux
    portées réelles sont retrouvées par leurs lignes sur l'image."""
    import numpy as np
    encre = np.zeros((300, 500), bool)
    for haut in (50, 150):
        for k in range(5):
            encre[haut + 10 * k, 20:480] = True
    b = {'gauche': 20, 'droite': 480, 'haut': 50, 'bas': 190, 'interligne': 35}
    sous = paroles_homr.sous_portees(encre, b)
    assert [(s['haut'], s['bas'], s['interligne']) for s in sous] == [pytest.approx((50, 90, 10), abs=1),
                                                                      pytest.approx((150, 190, 10), abs=1)]
    seule = dict(b, bas=90, interligne=10)
    assert paroles_homr.sous_portees(encre, seule) == [seule]


# --- chantier 07 (scans sur le site) : noms des pupitres et place des mesures sans livre d'Audiveris ---------------

def test_noms_des_portees_lus_dans_la_marge_d_un_systeme_a_accolade():
    """Scan lu par homr seul : les étiquettes de la marge nomment les portées ; un système à accolade (une seule
    boîte de homr pour deux portées) est d'abord coupé en ses deux portées."""
    import numpy as np
    from moteur import etiquettes
    encre = np.zeros((320, 920), bool)
    for haut in (100, 200):
        for k in range(5):
            encre[haut + 10 * k, 200:900] = True
    encre[114:126, 120:150] = True   # étiquette courte devant la portée du haut
    encre[214:226, 100:150] = True   # étiquette longue devant celle du bas
    pos = {'parties': [[]], 'portees': {'0': {'gauche': 200, 'droite': 900, 'haut': 100, 'bas': 240,
                                              'interligne': 35}}}

    def lecteur(images):
        return [[(c, 5 * i, 5 * i + 4, 95.0) for i, c in enumerate('Soprano' if im.size[0] < 45 else 'Basse')]
                for im in images]
    assert etiquettes.noms_homr(pos, encre, lecteur) == {(0, 1): 'Soprano', (0, 2): 'Basse'}


XML_ACCOLADE = """<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name><part-abbreviation>Pno</part-abbreviation></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>1</divisions><time><beats>2</beats><beat-type>4</beat-type></time>
<staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef><clef number="2"><sign>F</sign><line>4</line></clef></attributes>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>half</type><staff>1</staff></note>
<backup><duration>2</duration></backup>
<note><pitch><step>C</step><octave>3</octave></pitch><duration>2</duration><voice>5</voice><type>half</type><staff>2</staff></note>
</measure></part></score-partwise>
"""


def test_accolade_nommee_defaite_en_deux_parties(tmp_path):
    """Les deux portées d'une accolade de homr nommées « S/A » et « T/B » deviennent deux parties à leur nom (une
    partie MusicXML n'a qu'un nom)."""
    x = tmp_path / 'page001.musicxml'
    # comme homr : l'accolade est un « Piano » jusque dans son instrument
    x.write_text(XML_ACCOLADE.replace('<part-abbreviation>Pno</part-abbreviation>',
                                      '<part-abbreviation>Pno</part-abbreviation><score-instrument id="P1-I1">'
                                      '<instrument-name>Piano</instrument-name></score-instrument>'), encoding='utf-8')
    out = lecture._assemble([(1, x)], tmp_path / 'a.musicxml', noms={1: {(0, 1): 'S/A', (0, 2): 'T/B'}})
    root = ET.parse(out).getroot()
    assert [sp.findtext('part-name') for sp in root.iter('score-part')] == ['S/A', 'T/B']
    # l'abréviation de homr (« Pno ») ne reste pas à côté du nom lu (montrée au début des systèmes suivants)
    assert [sp.findtext('part-abbreviation') for sp in root.iter('score-part')] == [None, None]
    assert len(root.findall('part')) == 2
    part = lecture.lire_musicxml(out, 'Scan (reconnaissance optique)')
    assert [p['nom'] for p in part['portees']] == ['S/A', 'T/B']
    # ni l'instrument de homr (« Piano » pour toute accolade) : sinon le chœur passerait pour un clavier
    assert all('piano' not in p['instrument'].lower() for p in part['portees'])
    assert all(s['chante'] for s in lignes.structure_auto(part))


def test_scan_par_homr_seul_garde_les_noms_lus(tmp_path, monkeypatch):
    x = tmp_path / 'homr' / 'page001.musicxml'
    x.parent.mkdir()
    x.write_text(XML, encoding='utf-8')
    monkeypatch.setattr(lecture, '_homr', lambda png, programme=None: x)
    monkeypatch.setattr(lecture, '_seconde_lecture', lambda lu, pages, out, progres=None, trame='audiveris': lu)
    monkeypatch.setattr(paroles_homr, 'pose', lambda *a, **k: 0)
    monkeypatch.setattr(lecture, '_noms_page', lambda out, pg: {(0, 1): 'Alto'})
    lu, _ = lecture._homr_seul(tmp_path, 1)
    assert [sp.findtext('part-name') for sp in ET.parse(lu).getroot().iter('score-part')] == ['Alto']


XML_3 = XML.replace('</part></score-partwise>', """<measure number="3">
<note><pitch><step>G</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type></note>
</measure></part></score-partwise>""")


def test_place_des_mesures_sur_le_scan_sans_livre():
    """Sans livre d'Audiveris, la place des mesures vient des attaques de homr : une mesure va du milieu de l'écart
    avec la précédente au milieu de l'écart avec la suivante, la première d'un système part du bord des portées."""
    from moteur import doute
    b = lambda h: {'gauche': 200, 'droite': 900, 'haut': h, 'bas': h + 40, 'interligne': 10}  # noqa: E731
    att = [(0, 0, 300), (0, 0, 350), (0, 1, 500), (0, 1, 600), (1, 2, 300)]  # (portée de homr, mesure, x)
    pos = {'largeur': 1000, 'hauteur': 1000, 'recadree': False, 'portees': {'0': b(100), '1': b(400)},
           'parties': [[{'portee': p, 'mesure': m, 'rang': 0, 't': 0.0, 'x': x, 'y': 0, 'silence': False}
                        for p, m, x in att]]}
    boites, geo = doute.mesures_homr(pos)
    assert boites == {0: (0, 200, 425.0), 1: (0, 425.0, 900), 2: (1, 200, 900)}
    root = ET.fromstring(XML_3)
    ctx = doute.Contexte(root, lecteurs={'homr': {1: doute.lit(root)}}, grille=doute.lit(root), positions={1: pos})
    pl = doute.places(ctx)
    assert sorted(pl) == [0, 1, 2]
    assert (pl[1]['page'], pl[1]['x0'], pl[1]['x1']) == (1, 0.425, 0.9)
    assert pl[2]['y0'] == pytest.approx(0.37) and pl[0]['portees'] == [[0.1, 0.14]]


def test_nature_d_un_fichier_avant_envoi(tmp_path):
    """Le site annonce un scan avant de le lire : une image, ou un PDF dont les pages sont des images."""
    import io
    import pymupdf
    import api
    im = Image.new('L', (800, 1000), 255)
    ImageDraw.Draw(im).line([(50, 100), (750, 100)], fill=0)
    b = io.BytesIO()
    im.save(b, 'PNG')
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=b.getvalue())
    assert api.nature(('scan.pdf', doc.tobytes())) == {'scan': True, 'pages': 3}
    assert api.nature(('page.png', b.getvalue())) == {'scan': True, 'pages': 1}
    assert api.nature(('chant.musicxml', XML.encode('utf-8'))) == {'scan': False, 'pages': None}


def test_doutes_d_un_scan_lu_par_homr_seul_ont_leurs_poids(tmp_path):
    """Un scan lu par homr seul (homr_seul.musicxml dans le dossier omr) est repéré avec les poids appris pour cette
    lecture (doute.POIDS_HOMR) ; une lecture par Audiveris et homr garde doute.POIDS."""
    from moteur import doute
    omr = tmp_path / 'omr'
    omr.mkdir()
    (omr / 'lu.musicxml').write_text(XML_3, encoding='utf-8')
    ctx = doute.Contexte.depuis_omr(omr)
    assert not ctx.seul and doute.poids_de(ctx) is doute.POIDS
    (omr / 'homr_seul.musicxml').write_text(XML_3, encoding='utf-8')
    ctx = doute.Contexte.depuis_omr(omr)
    assert ctx.seul and doute.poids_de(ctx) is doute.POIDS_HOMR
    # mêmes signaux, indices différents : les poids servent bien dans doutes()
    vus = {d['mesure']: d['indice'] for d in doute.doutes(ctx.racine, ctx, seuil=0.0)}
    pareil = {d['mesure']: d['indice'] for d in doute.doutes(ctx.racine, ctx, poids=doute.POIDS_HOMR, seuil=0.0)}
    assert vus == pareil


def _page_xml(hauteurs):
    """MusicXML d'une page de homr : une partie (une portée, une mesure en ronde) par hauteur ; (pas, octave, n) :
    n mesures de cette ronde."""
    tete = '<?xml version="1.0" encoding="utf-8"?>\n<score-partwise version="4.0"><part-list>'
    tete += ''.join(f'<score-part id="P{k}"><part-name>Pno</part-name></score-part>' for k in range(len(hauteurs)))
    note_ = ('<note><pitch><step>{}</step><octave>{}</octave></pitch><duration>4</duration><voice>1</voice>'
             '<type>whole</type>\n</note>')
    corps = ''.join(f"""<part id="P{k}"><measure number="1"><attributes><divisions>1</divisions>
<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
{note_.format(h[0], h[1])}</measure>""" + ''.join(f'<measure number="{j}">{note_.format(h[0], h[1])}</measure>'
                                              for j in range(2, (h[2] if len(h) > 2 else 1) + 1)) + '</part>'
                    for k, h in enumerate(hauteurs))
    return tete + '</part-list>' + corps + '</score-partwise>'


def _lignes_assemblees(tmp_path, pages, noms):
    fichiers = []
    for pg, h in enumerate(pages, 1):
        x = tmp_path / f'page{pg:03d}.musicxml'
        x.write_text(_page_xml(h), encoding='utf-8')
        fichiers.append((pg, x))
    out = lecture._assemble(fichiers, tmp_path / 'a.musicxml', noms=noms)
    root = ET.parse(out).getroot()
    noms_lus = [sp.findtext('part-name') for sp in root.iter('score-part')]
    notes = [[(n.findtext('pitch/step') or '-') + (n.findtext('pitch/octave') or '') for n in p.iter('note')]
             for p in root.findall('part')]
    return list(zip(noms_lus, notes))


def test_pages_de_homr_alignees_par_nom_de_pupitre(tmp_path):
    """Un soliste qui n'entre qu'à la page 2 (portée en plus, au-dessus) ne décale pas les pupitres : les portées
    rejoignent la ligne de leur nom, le soliste ouvre une ligne remplie de silences à la page 1 (un scan du réglage)."""
    lignes = _lignes_assemblees(tmp_path, [[('C', 5), ('C', 3)], [('G', 5), ('D', 5), ('D', 3)]],
                                {1: {(0, 1): 'Soprano', (1, 1): 'Basse'},
                                 2: {(0, 1): 'Soliste', (1, 1): 'Soprano', (2, 1): 'Basse'}})
    assert lignes == [('Soliste', ['-', 'G5']), ('Soprano', ['C5', 'D5']), ('Basse', ['C3', 'D3'])]


def test_ligne_ouverte_apres_une_ligne_deja_appariee_garde_ses_notes(tmp_path):
    """Ténor et Basse qui n'entrent qu'à la page 2, sous les voix de femmes déjà présentes : leurs silences d'avant
    se comptent sur les pages d'avant, pas sur la ligne du Soprano déjà allongée de la page en cours (sinon leurs
    notes tombent après la fin de la partition, et le pupitre se perd : faux scan du Kyrie d'Ecclesia)."""
    lignes = _lignes_assemblees(tmp_path, [[('C', 5), ('A', 4)], [('D', 5), ('B', 4), ('D', 4), ('D', 3)]],
                                {1: {(0, 1): 'Soprano', (1, 1): 'Alto'},
                                 2: {(0, 1): 'Soprano', (1, 1): 'Alto', (2, 1): 'Ténor', (3, 1): 'Basse'}})
    assert lignes == [('Soprano', ['C5', 'D5']), ('Alto', ['A4', 'B4']), ('Ténor', ['-', 'D4']),
                      ('Basse', ['-', 'D3'])]


def test_parties_de_longueurs_differentes_egalisees(tmp_path):
    """homr 617 rend parfois des parties de longueurs différentes sur une même page (8 et 10 mesures), première page
    comprise : les lignes manquantes en fin de page sont des silences, et toutes les lignes gardent le même nombre de
    mesures jusqu'à la fin (sinon les dernières notes d'une ligne tombent en face d'autres mesures ; faux scan 042)."""
    lignes = _lignes_assemblees(tmp_path, [[('C', 5), ('C', 3, 2)], [('D', 5), ('D', 3, 2)]], {})
    assert [n for _, n in lignes] == [['C5', '-', 'D5', '-'], ['C3', 'C3', 'D3', 'D3']]


def test_pages_de_homr_sans_nom_alignees_par_rang(tmp_path):
    """Sans nom lu, les portées se suivent par leur rang, comme avant."""
    lignes = _lignes_assemblees(tmp_path, [[('C', 5), ('C', 3)], [('D', 5), ('D', 3)]], {})
    assert [n for _, n in lignes] == [['C5', 'D5'], ['C3', 'D3']]


def test_nom_mal_lu_sur_une_page_n_ouvre_pas_de_ligne():
    """Une étiquette mal lue sur une page (« Alto » pour « Ténor ») ne coupe pas la ligne en deux."""
    lignes = [('Soprano', 0), ('Ténor', 0), ('Basse', 0)]
    assert lecture._aligne_pages(lignes, [('Soprano', 0), ('Alto', 0), ('Basse', 0)]) == [(0, 0), (1, 1), (2, 2)]
    assert lecture._aligne_pages(lignes, [None, ('Soprano', 0), ('Ténor', 0), ('Basse', 0)]) == [
        (None, 0), (0, 1), (1, 2), (2, 3)]



def test_page_a_moins_de_portees_garde_le_rang_quand_les_noms_ne_tranchent_pas():
    """Page qui a moins de portées que de lignes, noms muets sur les portées en cause : comme l'alignement par rang,
    les portées vont aux premières lignes et la ligne absente est la dernière (pas la première venue)."""
    lignes = [('Soprano', 0), ('Alto', 0), ('Ténor', 0), ('Basse', 0)]
    assert lecture._aligne_pages(lignes, [('Soprano', 0), None, None]) == [(0, 0), (1, 1), (2, 2), (3, None)]
    assert lecture._aligne_pages(lignes, [None, None, ('Basse', 0)]) == [(0, 0), (1, 1), (2, None), (3, 2)]
    # un nom qui tranche l'emporte toujours sur le rang
    assert lecture._aligne_pages(lignes, [None, ('Ténor', 0), ('Basse', 0)]) == [(0, 0), (1, None), (2, 1), (3, 2)]
    assert lecture._aligne_pages([('Soliste', 0)], [('Soliste', 0), None]) == [(0, 0), (None, 1)]

def test_page_en_choeur_serre_repartie_sur_les_pupitres(tmp_path):
    """Partition ouverte (Soprano, Alto) puis chœur serré (« S/A ») : la portée serrée va aux deux lignes, la note du
    haut de chaque accord au Soprano, celle du bas à l'Alto ; une note seule aux deux."""
    fichiers = []
    for pg, x in enumerate([_page_xml([('C', 5), ('A', 4)]),
                            _page_xml([('E', 5)]).replace(
                                '<octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type>\n</note>',
                                '<octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type>\n</note>'
                                '<note><chord/><pitch><step>G</step><octave>4</octave></pitch><duration>4</duration>'
                                '<voice>1</voice><type>whole</type></note>')], 1):
        f = tmp_path / f'page{pg:03d}.musicxml'
        f.write_text(x, encoding='utf-8')
        fichiers.append((pg, f))
    out = lecture._assemble(fichiers, tmp_path / 'a.musicxml',
                            noms={1: {(0, 1): 'Soprano', (1, 1): 'Alto'}, 2: {(0, 1): 'S/A'}})
    root = ET.parse(out).getroot()
    assert [sp.findtext('part-name') for sp in root.iter('score-part')] == ['Soprano', 'Alto']
    assert [[n.findtext('pitch/step') + n.findtext('pitch/octave') for n in p.iter('note')]
            for p in root.findall('part')] == [['C5', 'E5'], ['A4', 'G4']]
    # un nom de chœur serré face à l'un de ses pupitres ne vaut pas deux noms différents
    paires = lecture._aligne_pages([('Soprano', 0), ('Alto', 0), ('Ténor', 0), ('Basse', 0)], [('S/A', 0), ('T/B', 0)])
    assert {k: i for i, k in paires if k is not None} in ({0: 0, 1: 2}, {0: 0, 1: 3}, {0: 1, 1: 2}, {0: 1, 1: 3})


def test_silences_d_une_ligne_absente_ecrivables():
    """Une ligne absente d'une page est remplie de silences que MusicXML sait écrire (mesure de 5 noires : 4 + 1)."""
    assert [r.quarterLength for r in lecture._silences(5)] == [4.0, 1.0]


def test_ligne_ouverte_page_2_garde_les_sauts_de_page(tmp_path):
    """La ligne d'un soliste qui ne chante qu'à la page 2 est la première de la partition : ses mesures de silence
    gardent les sauts de page (la place des mesures sur le scan les lit sur la première ligne)."""
    from music21 import converter
    _lignes_assemblees(tmp_path, [[('C', 5), ('C', 3)], [('G', 5), ('D', 5), ('D', 3)], [('E', 5), ('E', 3)]],
                       {1: {(0, 1): 'Soprano', (1, 1): 'Basse'},
                        2: {(0, 1): 'Soliste', (1, 1): 'Soprano', (2, 1): 'Basse'},
                        3: {(0, 1): 'Soprano', (1, 1): 'Basse'}})
    premiere = converter.parse(str(tmp_path / 'a.musicxml')).parts[0]
    assert premiere.partName == 'Soliste'
    assert lecture._pages_systemes(list(premiere.getElementsByClass('Measure')))[0] == [1, 2, 3]


def _mesure_deux_voix(haut, bas):
    """Mesure à deux voix écrites à part : [(hauteur ou None pour un silence, durée, syllabe)], None = pas écrit."""
    from music21 import note, stream
    m = stream.Measure()
    for nom, contenu, hampe in (('1', haut, 'up'), ('2', bas, 'down')):
        v = stream.Voice(id=nom)
        t = 0.0
        for h, d, *syl in contenu:
            if h != 'vide':
                x = note.Note(h) if h else note.Rest()
                x.quarterLength = d
                if h:
                    x.stemDirection = hampe
                    if syl:
                        x.lyric = syl[0]
                v.insert(t, x)
            else:
                x = note.Rest(quarterLength=d)
                x.style.hideObjectOnPrint = True  # « forward » de MusicXML
                v.insert(t, x)
            t += d
        m.insert(0, v)
    return m


def _lue(m):
    return [(float(x.offset), x.nameWithOctave if x.isNote else '-', float(x.quarterLength), x.lyric)
            for x in m.recurse().notesAndRests]


def test_portee_serree_a_deux_voix_separee_en_deux_pupitres():
    """Chœur serré écrit en deux voix (hampes en haut, hampes en bas) : chaque pupitre ne reçoit que la sienne, avec
    les syllabes, même quand elles se croisent (un scan du réglage, lu par le site)."""
    m = _mesure_deux_voix([('C4', 1.5, 'Jé'), ('G4', .5, 'sus')], [('A4', 1.5), ('B3', .5)])
    assert _lue(lecture._voix_serree(m, 0, 2)) == [(0, 'C4', 1.5, 'Jé'), (1.5, 'G4', .5, 'sus')]
    assert _lue(lecture._voix_serree(m, 1, 2)) == [(0, 'A4', 1.5, 'Jé'), (1.5, 'B3', .5, 'sus')]
    assert not list(lecture._voix_serree(m, 1, 2).voices) and len(list(m.voices)) == 2


def test_voix_serree_unisson_ecrit_une_fois_et_vrai_silence():
    """Là où la seconde voix n'est pas écrite, le pupitre chante l'unisson ; un silence écrit reste un silence."""
    m = _mesure_deux_voix([('E4', 1), ('F4', 1), ('G4', 1)], [('C4', 1), ('vide', 1), (None, 1)])
    assert _lue(lecture._voix_serree(m, 1, 2)) == [(0, 'C4', 1, None), (1, 'F4', 1, None), (2, '-', 1, None)]
    assert [x[1] for x in _lue(lecture._voix_serree(m, 0, 2))] == ['E4', 'F4', 'G4']
