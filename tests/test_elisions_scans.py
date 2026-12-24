"""Scans : deux mots chantés sur une même note (« te‿es-pan-te ») gardent leurs deux syllabes ; une syllabe sans note
parce que la lecture a manqué cette note, elle, ne va pas sur la voisine. Tout est fabriqué ici."""
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# la copie cassée par tests/outils/mutations.py (CHORUS_APPLI) si elle est donnée, sinon appli/
sys.path.insert(0, os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parents[1] / 'appli'))
from moteur import place_paroles as P, texte_connu as T  # noqa: E402

IL = 10.0  # interligne


def ligne(*mots, pas=5):
    """Lettres lues d'une ligne : (x du milieu, texte) ; une espace entre deux blocs."""
    out = []
    for x, t in mots:
        x0 = x - pas * len(t) / 2
        out += [(c, x0 + pas * i, x0 + pas * (i + 1), 90) for i, c in enumerate(t)] + [(' ', 0, 0, 0)]
    return out


def pose(lettres, xs_att):
    """Texte et syllabique posés sur chaque note (None : note sans syllabe)."""
    bornes = {}
    _, syl = P.segmente(lettres, bornes=bornes)
    dx = []
    choix = P.place_recale([x for _, x, _ in syl], xs_att, IL, decalage=dx)
    r = P.elisions([(t, s) for t, _, s in syl], [x - dx[0] for _, x, _ in syl], choix, xs_att, IL,
                   P.elidables(syl, bornes))
    out = [None] * len(xs_att)
    for i, j in choix.items():
        out[j] = r[i][1:3] if i in r else (syl[i][0], syl[i][2])
    return out


DEBUT, FIN = [(100, 'na-'), (150, 'da')], [(250, 'pan-'), (300, 'te'), (350, 'nous')]
NOTES = [100, 150, 200, 250, 300, 350]


def test_deux_mots_sur_une_note():
    lues = pose(ligne(*DEBUT, (200, 'te es-'), *FIN), NOTES)
    assert lues[2] == ('te‿es', 'begin') and lues[3] == ('pan', 'middle')


def test_une_note_manquee_ne_colle_pas_les_mots():
    # « es » a sa note sur la page, mais la lecture l'a manquée : il en est loin, « te » reste seul
    lues = pose(ligne(*DEBUT, (200, 'te'), (230, 'es-'), (280, 'pan-'), (320, 'te'), (360, 'nous')),
                [100, 150, 200, 280, 320, 360])
    assert lues[2] == ('te', 'single')
    # même serrés : la note est sous « te », pas au milieu des deux mots
    lues = pose(ligne(*DEBUT, (200, 'te'), (220, 'esse-'), (280, 'pan-'), (320, 'te'), (360, 'nous')),
                [100, 150, 196, 280, 320, 360])
    assert '‿' not in lues[2][0]
    # écartés de plus d'une espace : deux syllabes écrites sous deux notes
    lues = pose(ligne(*DEBUT, (198, 'te'), (222, 'es-'), *FIN), [100, 150, 209, 250, 300, 350])
    assert '‿' not in lues[2][0]


def test_consonnes_et_textes_serres():
    assert pose(ligne(*DEBUT, (200, 'il te'), *FIN), NOTES)[2][0] in ('il', 'te')
    serre = pose(ligne((100, 'il a eu'), (150, 'une idee a'), (200, 'te es')), [100, 150, 200])
    assert not any(x and '‿' in x[0] for x in serre)


def test_ligne_reposee_sur_les_notes_de_homr(tmp_path):
    # Audiveris a manqué la note : la ligne gardée dit que « te » et « es » peuvent se réunir, à 9 dixièmes du milieu
    lignes = [{'partie': 0, 'portee': '1', 'indice': 0, 'systeme': 0, 'couplet': 1, 'syllabes': [
        [100, 'na', 'begin', None, None], [120, 'da', 'end', None, None], [131, 'te', 'single', None, 9.0],
        [149, 'es', 'begin', None, None], [160, 'pan', 'end', None, None]]}]
    f = tmp_path / 'lu.lignes.json'
    P.ecrit_lignes(lignes, f)
    notes = [{'t': t, 'pitch': h, 'mesure': 1, 'dur': 1, 'paroles': {}} for t, h in enumerate((60, 62, 64, 65))]
    aud = {0: {0: [(100.0, 60, 1, 0.0), (120.0, 62, 1, 0.25), (160.0, 65, 1, 0.75)]}}
    out = P.reporte_lignes(P.lit_lignes(f), ({1: 0}, aud), {0: notes}, {1: (0, 0, 4)})
    assert [n['paroles'][1]['texte'] for n in out[0]] == ['na', 'da', 'te‿es', 'pan']


def test_ligne_reunie_ecrite_puis_relue(tmp_path):
    ly = ET.Element('lyric')
    ET.SubElement(ly, 'syllabic').text = 'begin'
    ET.SubElement(ly, 'text').text = 'te‿es'
    f = tmp_path / 'lu.lignes.json'
    P.ecrit_lignes([{'partie': 0, 'portee': '1', 'indice': 0, 'systeme': 0, 'couplet': 1,
                     'syllabes': [[10, 'te', 'single', ly, None]]}], f)
    assert P.lit_lignes(f)[0][0]['syllabes'] == [[10.0, 'te‿es', 'begin']]


def test_le_texte_latin_connu_garde_les_deux_mots():
    corpus = T.Corpus(['Kyrie eleison Christe eleison'])
    syl = [('Ky', 'begin'), ('ri', 'middle'), ('e‿e', 'middle'), ('lei', 'middle'), ('sun', 'end'), ('Chri', 'begin'),
           ('ste', 'end')]
    assert T.corrige_ligne(syl, corpus) == ['Ky', 'ri', 'e‿e', 'lei', 'son', 'Chri', 'ste']
