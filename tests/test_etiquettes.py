"""Règle « Scans : les portées sont rangées par pupitre d'après leur étiquette (nom écrit à gauche), pas par position »
(module etiquettes, chantier J).

Audiveris nomme toutes ses parties « Voice » et les range par position : quand une soliste n'a de portée que sur une
page, ou qu'Audiveris lit les deux mains de l'orgue comme deux parties dans un système, ses parties mêlent plusieurs
pupitres. On fabrique ici un MusicXML « à la Audiveris » et son livre .omr (géométrie des portées, image binaire où
les étiquettes sont des taches d'encre), la lecture des taches étant remplacée par un faux lecteur."""
import io
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
import pytest

from moteur import etiquettes, lecture, lignes

# --- les noms ------------------------------------------------------------------------------------


@pytest.mark.parametrize('texte, attendu', [
    ('Soprano', 'Soprano'), ('S', 'Soprano'), ('S.', 'Soprano'), ('Sop.', 'Soprano'), ('Sopran', 'Soprano'),
    ('Soprani', 'Soprano'), ('Dessus', 'Soprano'), ('Alto', 'Alto'), ('A', 'Alto'), ('Alt', 'Alto'),
    ('Contralto', 'Alto'), ('Ténor', 'Ténor'), ('Tenor', 'Ténor'), ('T.', 'Ténor'), ('Tenore', 'Ténor'),
    ('Basse', 'Basse'), ('Bass', 'Basse'), ('B', 'Basse'), ('Basso', 'Basse'), ('Baryton', 'Baryton'),
    ('Sol', 'Soliste'), ('Solo', 'Soliste'), ('Soliste', 'Soliste'), ('Org.', 'Orgue'), ('Orgue', 'Orgue'),
    ('Organ', 'Orgue'), ('Orgel', 'Orgue'), ('Piano', 'Piano'), ('Pno.', 'Piano'), ('Pf.', 'Piano'),
    ('Klavier', 'Piano'), ('S1', 'Soprano 1'), ('Sop. 2', 'Soprano 2'), ('Tenor II', 'Ténor 2'),
    ('B. 1', 'Basse 1'), ('S/A', 'S/A'), ('T.B.', 'T/B'), ('Femmes', 'S/A'), ('Hommes', 'T/B'),
    ('5', 'Soprano'),  # « S » lu « 5 » par l'OCR
    ('T. 8.', 'Ténor'), ("CONTRALTO'S", 'Alto'), ('SOPRANOS', 'Soprano'), ('TÉNORS', 'Ténor'), ('BASSES', 'Basse'),
])
def test_nom_de_pupitre(texte, attendu):
    assert etiquettes.pupitre(texte) == attendu


@pytest.mark.parametrize('texte', ['Bouche fermée', '11', '', 'Voice', 'Ave Maria', 'mf', 'rit.', '*'])
def test_pas_un_nom_de_pupitre(texte):
    assert etiquettes.pupitre(texte) is None


# --- un livre et un MusicXML à la Audiveris -------------------------------------------------------

IL = 20  # interligne (pixels)


def _systeme(parties, y0):
    """parties : [(id, nombre de portées)] -> (élément <system>, [(haut, bas)] des portées)."""
    sy = ET.Element('system')
    y, hauteurs = y0, []
    for pid, n in parties:
        pa = ET.SubElement(sy, 'part', id=str(pid))
        for _ in range(n):
            st = ET.SubElement(pa, 'staff', left='300', right='2000')
            lines = ET.SubElement(st, 'lines')
            for k in range(5):
                li = ET.SubElement(lines, 'line')
                ET.SubElement(li, 'point', x='300', y=str(y + k * IL))
            hauteurs.append((y, y + 4 * IL))
            y += 10 * IL
    ET.SubElement(sy, 'measure')
    return sy, hauteurs


def livre(tmp_path, systemes):
    """Livre .omr d'une page : systemes = [[(id, portées, étiquette ou None, étiquette entre les portées ?)]].
    Chaque étiquette est une tache d'encre à gauche de la portée ; le faux lecteur la lit d'après sa hauteur."""
    root = ET.Element('sheet')
    sc = ET.SubElement(root, 'scale')
    ET.SubElement(sc, 'interline', main=str(IL))
    page = ET.SubElement(root, 'page')
    image = np.full((3000 * len(systemes) + 200, 2100), 255, np.uint8)
    lues = {}
    y = 100
    for parties in systemes:
        sy, hauteurs = _systeme([(p[0], p[1]) for p in parties], y)
        page.append(sy)
        k = 0
        for pid, n, nom, entre in parties:
            if nom:
                if entre:
                    yc = (hauteurs[k][1] + hauteurs[k + 1][0]) // 2
                else:
                    yc = (hauteurs[k][0] + hauteurs[k][1]) // 2
                image[yc - IL // 2: yc + IL // 2, 200:280] = 0
                lues[yc] = nom
            k += n
        y = hauteurs[-1][1] + 12 * IL
    f = tmp_path / 'partition.omr'
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(image).save(buf, 'PNG')
    with zipfile.ZipFile(f, 'w') as z:
        z.writestr('sheet#1/sheet#1.xml', ET.tostring(root))
        z.writestr('sheet#1/BINARY.png', buf.getvalue())
    return f, lues


@pytest.fixture
def faux_lecteur(monkeypatch):
    """Remplace la lecture des taches (PP-OCR) : chaque tache est lue d'après sa hauteur."""
    lues = {}

    def lit(encre, boites, lecteur=None):
        out = []
        for x0, y0, x1, y1 in boites:
            yc = (y0 + y1) / 2
            nom = next((v for y, v in lues.items() if abs(y - yc) < IL), '')
            out.append(nom if isinstance(nom, tuple) else (nom, 99.0))
        return out
    monkeypatch.setattr(etiquettes, 'lit_boites', lit)
    return lues


def note_xml(pas, octave, dur=4, staff=None, voix=1):
    s = f'<note><pitch><step>{pas}</step><octave>{octave}</octave></pitch><duration>{dur}</duration>' \
        f'<voice>{voix}</voice><type>whole</type>'
    return s + (f'<staff>{staff}</staff>' if staff else '') + '</note>'


def silence_xml(dur=4, staff=None):
    return f'<note><rest measure="yes"/><duration>{dur}</duration><voice>1</voice>' + \
        (f'<staff>{staff}</staff>' if staff else '') + '</note>'


def musicxml(tmp_path, parties):
    """parties : {id: (portées, clés, [contenu de chaque mesure])} ; un système par mesure. Clés : G, F, g (sol
    octaviée)."""
    sps = ''.join(f'<score-part id="P{pid}"><part-name>Voice</part-name></score-part>' for pid in parties)
    corps = ''
    for pid, (n, cles, mesures) in parties.items():
        attrs = '<attributes><divisions>1</divisions><key><fifths>0</fifths></key><time><beats>4</beats>' \
                '<beat-type>4</beat-type></time>' + (f'<staves>{n}</staves>' if n > 1 else '') + ''.join(
                    f'<clef number="{k + 1}"><sign>{c.upper()}</sign><line>{4 if c == "F" else 2}</line>'
                    + ('<clef-octave-change>-1</clef-octave-change>' if c == 'g' else '') + '</clef>'
                    for k, c in enumerate(cles)) + '</attributes>'
        ms = ''
        for j, contenu in enumerate(mesures):
            pr = '<print new-system="yes"/>' if j else ''
            ms += f'<measure number="{j + 1}" width="300">{pr}{attrs if j == 0 else ""}{contenu}</measure>'
        corps += f'<part id="P{pid}">{ms}</part>'
    f = tmp_path / 'partition.musicxml'
    f.write_text(f'<?xml version="1.0"?><score-partwise version="3.1"><part-list>{sps}</part-list>{corps}'
                 '</score-partwise>', encoding='utf-8')
    return f


def hauteurs(portee):
    return [n['pitch'] for n in sorted(portee['notes'], key=lambda n: n['t'])]


def test_soliste_et_orgue_dun_seul_systeme(tmp_path, faux_lecteur):
    """Système 1 : S, A, orgue (2 portées). Système 2 : Sol, S, A, orgue lu comme deux parties d'une portée.
    Audiveris range par position : P1 = S puis Sol, P2 = A puis S, P3 = vide puis A. Les étiquettes rangent par
    pupitre ; l'orgue reste un clavier à deux portées, jamais mêlé à une voix."""
    f, lues = livre(tmp_path, [
        [(1, 1, 'S', False), (2, 1, 'A', False), (4, 2, 'Org.', True)],
        [(1, 1, 'Sol', False), (2, 1, 'S', False), (3, 1, 'A', False), (5, 1, 'Org.', True), (6, 1, None, False)],
    ])
    faux_lecteur.update(lues)
    xml = musicxml(tmp_path, {
        1: (1, 'G', [note_xml('C', 5), note_xml('G', 5)]),          # S, puis Sol
        2: (1, 'G', [note_xml('E', 4), note_xml('D', 5)]),          # A, puis S
        3: (1, 'G', [silence_xml(), note_xml('F', 4)]),             # rien, puis A
        4: (2, 'GF', [note_xml('C', 4, staff=1) + '<backup><duration>4</duration></backup>'
                      + note_xml('C', 3, staff=2, voix=5), silence_xml(staff=1)]),
        5: (1, 'G', [silence_xml(), note_xml('E', 4)]),             # orgue main droite (système 2)
        6: (1, 'F', [silence_xml(), note_xml('E', 3)]),             # orgue main gauche (système 2)
    })
    lu = lecture.regroupe_parties(xml, tmp_path / 'lu.musicxml', f)
    part = lecture.lire_musicxml(lu, 'omr', reprises=False)
    par_nom = {p['nom']: p for p in part['portees']}
    assert list(par_nom) == ['Soliste', 'Soprano', 'Alto', 'Orgue (1)', 'Orgue (2)']
    assert hauteurs(par_nom['Soliste']) == [79]
    assert hauteurs(par_nom['Soprano']) == [72, 74]
    assert hauteurs(par_nom['Alto']) == [64, 65]
    assert hauteurs(par_nom['Orgue (1)']) == [60, 64]
    assert hauteurs(par_nom['Orgue (2)']) == [48, 52]
    # durées : la soliste se tait toute la première mesure
    assert [m['duree'] for m in part['mesures']] == [4, 4]
    st = {s['nom']: s['chante'] for s in lignes.structure_auto(part)}
    assert st['Soliste'] and st['Soprano'] and st['Alto']
    assert not st['Orgue (1)'] and not st['Orgue (2)']


def test_systeme_sans_etiquette_comme_son_voisin(tmp_path, faux_lecteur):
    """Étiquettes au 1er système seulement (noms abrégés illisibles ensuite) : un système de même forme garde
    les mêmes pupitres."""
    f, lues = livre(tmp_path, [
        [(1, 1, 'Ténor', False), (2, 1, 'Basse', False)],
        [(1, 1, None, False), (2, 1, None, False)],
    ])
    faux_lecteur.update(lues)
    xml = musicxml(tmp_path, {1: (1, 'G', [note_xml('C', 4), note_xml('D', 4)]),
                              2: (1, 'F', [note_xml('C', 3), note_xml('D', 3)])})
    lu = lecture.regroupe_parties(xml, tmp_path / 'lu.musicxml', f)
    part = lecture.lire_musicxml(lu, 'omr', reprises=False)
    assert [p['nom'] for p in part['portees']] == ['Ténor', 'Basse']
    assert hauteurs(part['portees'][0]) == [60, 62]


def test_systeme_sans_etiquette_avec_une_portee_de_moins(tmp_path, faux_lecteur):
    """Étiquettes au 1er système ; au 2e, sans étiquette, l'alto se tait et sa portée est masquée : chaque partie
    garde la colonne de sa partie d'Audiveris (même numéro), pas la première colonne libre."""
    f, lues = livre(tmp_path, [
        [(1, 1, 'S', False), (2, 1, 'A', False), (3, 1, 'T', False)],
        [(1, 1, None, False), (3, 1, None, False)],
    ])
    faux_lecteur.update(lues)
    xml = musicxml(tmp_path, {1: (1, 'G', [note_xml('C', 5), note_xml('D', 5)]),
                              2: (1, 'G', [note_xml('E', 4), silence_xml()]),
                              3: (1, 'G', [note_xml('C', 4), note_xml('D', 4)])})
    lu = lecture.regroupe_parties(xml, tmp_path / 'lu.musicxml', f)
    part = lecture.lire_musicxml(lu, 'omr', reprises=False)
    assert [(p['nom'], hauteurs(p)) for p in part['portees']] == [
        ('Soprano', [72, 74]), ('Alto', [64]), ('Ténor', [60, 62])]


def test_systeme_sans_etiquette_comme_le_systeme_de_meme_forme(tmp_path, faux_lecteur):
    """Sol, S, A au 1er système ; S, A au 2e ; au 3e, deux portées sans étiquette (parties d'Audiveris nouvelles) :
    elles suivent le système nommé de même forme (S, A), pas les premières colonnes (Sol, S)."""
    f, lues = livre(tmp_path, [
        [(1, 1, 'Sol', False), (2, 1, 'S', False), (3, 1, 'A', False)],
        [(2, 1, 'S', False), (3, 1, 'A', False)],
        [(4, 1, None, False), (5, 1, None, False)],
    ])
    faux_lecteur.update(lues)
    xml = musicxml(tmp_path, {1: (1, 'G', [note_xml('G', 5), silence_xml(), silence_xml()]),
                              2: (1, 'G', [note_xml('C', 5), note_xml('D', 5), silence_xml()]),
                              3: (1, 'G', [note_xml('C', 4), note_xml('D', 4), silence_xml()]),
                              4: (1, 'G', [silence_xml(), silence_xml(), note_xml('E', 5)]),
                              5: (1, 'G', [silence_xml(), silence_xml(), note_xml('E', 4)])})
    lu = lecture.regroupe_parties(xml, tmp_path / 'lu.musicxml', f)
    part = lecture.lire_musicxml(lu, 'omr', reprises=False)
    assert [(p['nom'], hauteurs(p)) for p in part['portees']] == [
        ('Soliste', [79]), ('Soprano', [72, 74, 76]), ('Alto', [60, 62, 64])]


def test_systeme_sans_etiquette_meme_cle(tmp_path, faux_lecteur):
    """S, T (sol octaviée), B nommés au 1er système ; au 2e, chœur serré sur deux portées sans étiquette, que
    les parties 2 et 3 d'Audiveris portent : la portée en clé de sol va au soprano (même clé), pas au ténor
    (même numéro de partie, mais clé de sol octaviée)."""
    f, lues = livre(tmp_path, [
        [(1, 1, 'S', False), (2, 1, 'T', False), (3, 1, 'B', False)],
        [(2, 1, None, False), (3, 1, None, False)],
    ])
    faux_lecteur.update(lues)
    xml = musicxml(tmp_path, {1: (1, 'G', [note_xml('C', 5), silence_xml()]),
                              2: (1, 'g', [note_xml('C', 4), '<attributes><clef><sign>G</sign><line>2</line></clef>'
                                           '</attributes>' + note_xml('E', 5)]),
                              3: (1, 'F', [note_xml('C', 3), note_xml('D', 3)])})
    lu = lecture.regroupe_parties(xml, tmp_path / 'lu.musicxml', f)
    part = lecture.lire_musicxml(lu, 'omr', reprises=False)
    assert [(p['nom'], hauteurs(p)) for p in part['portees']] == [
        ('Soprano', [72, 76]), ('Ténor', [60]), ('Basse', [48, 50])]


def test_etiquette_lue_a_moitie(tmp_path, faux_lecteur):
    """« S A » empilés lus « S » seul dans un système, « S A » dans un autre : une seule colonne S/A (pas une colonne
    Soprano pour la moitié de la pièce)."""
    f, lues = livre(tmp_path, [
        [(1, 1, None, False), (2, 1, None, False)],
        [(1, 1, 'S', False), (2, 1, 'T B', False)],
        [(1, 1, 'S A', False), (2, 1, 'T B', False)],
    ])
    faux_lecteur.update(lues)
    xml = musicxml(tmp_path, {1: (1, 'G', [note_xml('C', 5), note_xml('D', 5), note_xml('E', 5)]),
                              2: (1, 'F', [note_xml('C', 3), note_xml('D', 3), note_xml('E', 3)])})
    lu = lecture.regroupe_parties(xml, tmp_path / 'lu.musicxml', f)
    part = lecture.lire_musicxml(lu, 'omr', reprises=False)
    assert [(p['nom'], hauteurs(p)) for p in part['portees']] == [('S/A', [72, 74, 76]), ('T/B', [48, 50, 52])]


def test_partition_ouverte_puis_serree():
    """S, A, T, B sur quatre portées, puis « S A » et « T B » sur deux : les colonnes ouvertes restent (Soprano et
    Alto sont deux à pouvoir rejoindre S/A ; Ténor et Basse aussi)."""
    def sy(noms):
        return {'parties': [{'id': str(k + 1), 'portees': [(0, 0, 0)], 'noms': [n]} for k, n in enumerate(noms)],
                'mesures': 1}
    _, ordre = etiquettes.colonnes([sy(['Soprano', 'Alto', 'Ténor', 'Basse']), sy(['S/A', 'T/B'])])
    assert set(ordre) == {'Soprano', 'Alto', 'Ténor', 'Basse', 'S/A', 'T/B'}


def test_sans_etiquettes_rangement_par_position(tmp_path, faux_lecteur):
    """Aucune étiquette lisible : rien ne change (rangement d'Audiveris)."""
    f, lues = livre(tmp_path, [[(1, 1, None, False), (2, 1, None, False)], [(1, 1, None, False), (2, 1, None, False)]])
    xml = musicxml(tmp_path, {1: (1, 'G', [note_xml('C', 4), note_xml('D', 4)]),
                              2: (1, 'F', [note_xml('C', 3), note_xml('D', 3)])})
    lu = lecture.regroupe_parties(xml, tmp_path / 'lu.musicxml', f)
    root = ET.parse(lu).getroot()
    assert [p.get('id') for p in root.findall('part')] == ['P1', 'P2']


def test_etiquettes_douteuses_ignorees(tmp_path, faux_lecteur):
    """Étiquettes lues avec une confiance faible : on ne les croit pas, rien ne change."""
    f, lues = livre(tmp_path, [[(1, 1, 'S', False), (2, 1, 'A', False)], [(1, 1, 'A', False), (2, 1, 'S', False)]])
    faux_lecteur.update({y: (v, 30.0) for y, v in lues.items()})
    xml = musicxml(tmp_path, {1: (1, 'G', [note_xml('C', 4), note_xml('D', 4)]),
                              2: (1, 'G', [note_xml('C', 3), note_xml('D', 3)])})
    lu = lecture.regroupe_parties(xml, tmp_path / 'lu.musicxml', f)
    assert [p.get('id') for p in ET.parse(lu).getroot().findall('part')] == ['P1', 'P2']


def test_colonnes_une_etiquette_isolee_ne_suffit_pas():
    """Une seule étiquette lue sur une partition de quatre portées : peut-être une lecture de hasard."""
    sy = {'parties': [{'id': str(k), 'portees': [(0, 0, 0)], 'noms': ['Basse' if k == 2 else None]}
                      for k in range(4)], 'mesures': 1}
    assert etiquettes.colonnes([sy]) is None


def test_marge_lettres_et_accolades():
    """Dans la marge : les lettres sont gardées, une accolade (trait haut) et une poussière ne le sont pas."""
    encre = np.zeros((1000, 1000), bool)
    portees = [(400, 200, 280), (400, 400, 480)]
    encre[230:250, 300:330] = True       # lettre à hauteur de la 1re portée
    encre[180:500, 345:357] = True       # accolade (épaisse), tout contre la lettre
    encre[400:450, 250:254] = True       # trait fin (bord du scan), moins haut qu'une accolade
    encre[600:601, 50:51] = True         # poussière (hors du système de toute façon)
    encre[430:431, 100:101] = True       # poussière
    boites = etiquettes.boites_marge(encre, portees, IL)
    assert boites == [(300, 230, 330, 250)]
