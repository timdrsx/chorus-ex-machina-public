"""Scan qu'Audiveris coupe en mouvements (`lecture._assemble_mouvements`) : remis en un seul morceau, avec ses sauts de
page, ses positions et ses numéros de parties, pour que la seconde lecture et les étiquettes s'en servent. Et trois
défauts voisins : octaves comparées entre systèmes différents, mesure courte de la partition de contrôle, réseau de
paroles sans son alphabet."""
import os
import sys
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction as F
from pathlib import Path

APPLI = os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parent.parent / 'appli')
if APPLI not in sys.path:
    sys.path.insert(0, APPLI)

from moteur import arbitre, etiquettes, lecture, lignes, ocr_paroles  # noqa: E402


def mouvement(chemin, parties, div=2):
    """MusicXML d'Audiveris : parties = [(clé, [[pas, ...] par mesure])], noires à 3/4."""
    root = ET.Element('score-partwise')
    liste = ET.SubElement(root, 'part-list')
    for k, (cle, mesures) in enumerate(parties, 1):
        fiche = ET.SubElement(liste, 'score-part', id=f'P{k}')
        ET.SubElement(fiche, 'part-name').text = f'n{k}'
        p = ET.SubElement(root, 'part', id=f'P{k}')
        for j, notes in enumerate(mesures):
            m = ET.SubElement(p, 'measure', number=str(j + 1), width='100')
            if j == 0:
                ET.SubElement(m, 'print')
                m.append(ET.fromstring(
                    f'<attributes><divisions>{div}</divisions><key><fifths>1</fifths></key><time><beats>3</beats>'
                    f'<beat-type>4</beat-type></time><clef><sign>{cle}</sign></clef></attributes>'))
            for i, (pas, octave) in enumerate(notes):
                m.append(ET.fromstring(f'<note default-x="{10 * i}"><pitch><step>{pas}</step><octave>{octave}</octave>'
                                       f'</pitch><duration>{div}</duration><voice>1</voice></note>'))
    ET.ElementTree(root).write(chemin)
    return chemin


def livre(chemin, pages):
    """book.xml : pages = [(feuille, début de mouvement, nombre de systèmes)]."""
    root = ET.Element('book')
    for feuille, debut, n in pages:
        f = root.find(f'sheet[@number="{feuille}"]')
        f = ET.SubElement(root, 'sheet', number=str(feuille)) if f is None else f
        page = ET.SubElement(f, 'page', {'movement-start': 'true'} if debut else {})
        for _ in range(n):
            ET.SubElement(page, 'system')
    with zipfile.ZipFile(chemin, 'w') as z:
        z.writestr('book.xml', ET.tostring(root))
    return chemin


def deux_mouvements(tmp_path, pages):
    a = mouvement(tmp_path / 'a.musicxml', [('G', [[('C', 5)] * 3] * 2), ('F', [[('C', 3)] * 3] * 2)])
    b = mouvement(tmp_path / 'b.musicxml', [('G', [[('D', 5)] * 3])], div=4)
    r = lecture._assemble_mouvements([a, b], livre(tmp_path / 'l.omr', pages), tmp_path / 's.musicxml')
    return r and (ET.parse(r[0]).getroot(), r[1], r[0])


def test_mouvement_en_haut_de_page(tmp_path):
    root, decalages, f = deux_mouvements(tmp_path, [(1, True, 1), (2, True, 1)])
    assert decalages == [0, 2]
    assert [p.get('id') for p in root.findall('part')] == ['P1', 'P2', 'P3']
    for p in root.findall('part'):
        ms = p.findall('measure')
        assert [m.get('number') for m in ms] == ['1', '2', '3']
        assert [m.find('print[@new-page="yes"]') is not None for m in ms] == [False, False, True]
    # positions gardées, et chaque note à sa place
    assert [n.get('default-x') for n in root.findall('part')[2].findall('measure')[2].findall('note')] == ['0', '10', '20']
    m = lecture.lire_musicxml(f, 'omr', reprises=False)
    assert [x['duree'] for x in m['mesures']] == [3, 3, 3]
    assert [[(n['t'], n['pitch']) for n in p['notes']] for p in m['portees']] == [
        [(t, 72) for t in range(6)], [(t, 48) for t in range(6)], [(t, 74) for t in range(6, 9)]]


def test_mouvement_au_milieu_d_une_page(tmp_path):
    root, _, _ = deux_mouvements(tmp_path, [(1, True, 1), (1, True, 1)])
    m = root.find('part').findall('measure')[2]
    assert m.find('print[@new-page="yes"]') is None and m.find('print[@new-system="yes"]') is not None


def test_livre_qui_ne_correspond_pas(tmp_path):
    assert deux_mouvements(tmp_path, [(1, True, 1), (2, False, 1)]) is None


def test_etiquettes_du_second_mouvement(tmp_path, monkeypatch):
    root, decalages, _ = deux_mouvements(tmp_path, [(1, True, 1), (2, True, 1)])

    def partie(num, nom):
        return {'id': num, 'portees': [(0, 0, 0)], 'noms': [nom]}
    monkeypatch.setattr(etiquettes, 'systemes_livre', lambda livre: [
        {'parties': [partie('1', 'Soprano'), partie('2', 'Basse')], 'mesures': 2},
        {'parties': [partie('1', 'Soprano')], 'mesures': 1}])
    assert lecture._par_etiquettes(root, tmp_path / 'l.omr', decalages)
    haut = root.find('part').findall('measure')
    assert [[n.findtext('pitch/step') for n in m.findall('note')] for m in haut] == [['C'] * 3, ['C'] * 3, ['D'] * 3]


def test_ordre_des_mouvements():
    fs = [Path(f'x/partition.mvt{k}.mxl') for k in (10, 2, 1)]
    assert [f.stem[-2:] for f in sorted(fs, key=lecture._rang_mouvement)] == ['t1', 't2', '10']


def test_octaves_comparees_dans_le_meme_systeme():
    def portee(cle, h, mesure):
        return {'cle': cle, 'notes': [{'pitch': h, 'mesure': mesure}]}
    # chœur du 2e système : son soprano n'est pas « sous » la basse du piano du 1er
    m = {'mesures': [{'n': 1, 'sys': 0}, {'n': 2, 'sys': 1}],
         'portees': [portee('G', 67, 1), portee('F', 57, 1), portee('G', 67, 2), portee('F', 55, 2)]}
    assert arbitre.descend_octaves(m) == (m, [])
    m['mesures'][1]['sys'] = 0
    assert arbitre.descend_octaves(m)[1] == [2]


def test_mesure_courte_de_la_partition_de_controle(tmp_path):
    mes = [dict(n=k + 1, num=str(k + 1), debut=F(d), duree=F(l), ts=(4, 4), passage=1)
           for k, (d, l) in enumerate([(0, 4), (4, 1), (5, 4)])]
    part = {'titre': 't', 'mesures': mes, 'tempos': [], 'portees': [{'cle': 'G', 'armure': 0}]}
    evts = [dict(t=m['debut'], dur=m['duree'], pitch=60) for m in mes]
    lignes.musicxml_controle(part, {'Soprano': {'portee': 0, 'evts': evts}}, tmp_path / 'c.musicxml')
    assert [m['duree'] for m in lecture.lire_musicxml(tmp_path / 'c.musicxml', 'x')['mesures']] == [4, 1, 4]


def test_reseau_de_paroles_sans_alphabet(tmp_path):
    f = tmp_path / 'ocr_paroles.onnx'
    f.write_bytes(b'')
    assert ocr_paroles._modele_installe([f]) is None
    f.with_suffix('.json').write_text('{}')
    assert ocr_paroles._modele_installe([f]) == f
