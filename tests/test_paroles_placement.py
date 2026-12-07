"""Paroles des scans, chantier M : lignes lues entières reposées sur les notes de homr par leur position horizontale.
Tout est fabriqué ici."""
import os
import sys
from pathlib import Path

# la copie cassée par tests/outils/mutations.py (CHORUS_APPLI) si elle est donnée, sinon appli/
sys.path.insert(0, os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parents[1] / 'appli'))
from moteur import place_paroles as P  # noqa: E402


def _note(t, h, mesure):
    return {'t': t, 'pitch': h, 'mesure': mesure, 'dur': 1, 'paroles': {}}


def test_notes_repetees_departagees_par_leur_place():
    # Audiveris n'a vu que la 2e de trois notes répétées (au quart de la mesure) : elle va avec la 2e de homr
    aud = [(130.0, 60, 1, 0.3)]
    autres = [(0, 60, 1, 0.0), (1, 60, 1, 0.25), (2, 60, 1, 0.5)]
    assert P.aligne_notes(aud, autres) == [(0, 1)]


def test_ligne_entiere_reposee_sur_les_notes_de_homr():
    # mesure 1 : quatre noires do do ré mi ; Audiveris n'a vu que la 1re et la 4e (x 100 et 160) ; mesure 2 : fa
    systeme_de = {1: 0, 2: 0}
    aud = {0: {0: [(100.0, 60, 1, 0.0), (160.0, 64, 1, 0.75), (220.0, 65, 2, 0.0)]}}
    homr = [_note(0, 60, 1), _note(1, 60, 1), _note(2, 62, 1), _note(3, 64, 1), _note(4, 65, 2)]
    pos = {1: (0, 0, 4), 2: (1, 4, 4)}
    lignes = {0: [{'systeme': 0, 'couplet': 1, 'syllabes': [
        [101, 'A', 'single'], [121, 'ni', 'begin'], [139, 'ma', 'end'], [160, 'Chri', 'begin'], [219, 'sti', 'end']]}]}
    out = P.reporte_lignes(lignes, (systeme_de, aud), {0: homr}, pos)
    assert [n['paroles'].get(1, {}).get('texte') for n in out[0]] == ['A', 'ni', 'ma', 'Chri', 'sti']
    assert out[0][3]['paroles'][1]['syl'] == 'begin'
    # les notes d'origine ne sont pas touchées
    assert all(not n['paroles'] for n in homr)


def test_repere_d_une_autre_portee():
    # portée 1 : aucune note vue par Audiveris au milieu de la mesure ; la portée 0, au même instant, en a une
    systeme_de = {1: 0}
    # (espacement non proportionnel aux durées : blanche puis noire, noire)
    aud = {0: {0: [(100.0, 60, 1, 0.0), (160.0, 62, 1, 0.5), (175.0, 64, 1, 1.0)]},
           1: {0: [(100.0, 48, 1, 0.0), (175.0, 52, 1, 1.0)]}}
    h0 = [_note(0, 60, 1), _note(2, 62, 1), _note(4, 64, 2)]
    h1 = [_note(0, 48, 1), _note(2, 50, 1), _note(4, 52, 2)]
    pos = {1: (0, 0, 4), 2: (1, 4, 4)}
    systeme_de[2] = 0
    aud[0][0][2] = (175.0, 64, 2, 0.0)
    aud[1][0][1] = (175.0, 52, 2, 0.0)
    lignes = {1: [{'systeme': 0, 'couplet': 1, 'syllabes': [[100, 'a', 'single'], [160, 'b', 'single'],
                                                            [175, 'c', 'single']]}]}
    out = P.reporte_lignes(lignes, (systeme_de, aud), {0: h0, 1: h1}, pos)
    assert [n['paroles'][1]['texte'] for n in out[1]] == ['a', 'b', 'c']
    assert 0 not in out  # sans ligne de paroles, la portée garde le report d'Audiveris


def test_lignes_lues_ecrites_et_relues(tmp_path):
    import xml.etree.ElementTree as ET
    ly = ET.Element('lyric')
    ET.SubElement(ly, 'syllabic').text = 'single'
    ET.SubElement(ly, 'text').text = 'Dómine'  # corrigé après la pose (texte_connu)
    lignes = [{'partie': 2, 'portee': '1', 'indice': 3, 'systeme': 0, 'couplet': 1,
               'syllabes': [[10.04, 'Domne', 'single', ly], [30.0, 'ris', 'end', None]]}]
    f = tmp_path / 'lu.lignes.json'
    P.ecrit_lignes(lignes, f)
    lu = P.lit_lignes(f)
    assert list(lu) == [3]
    assert lu[3][0]['syllabes'] == [[10.0, 'Dómine', 'single'], [30.0, 'ris', 'end']]
    assert P.lit_lignes(tmp_path / 'absent.json') == {}


def test_alignement_peu_fiable_le_report_d_origine_reste():
    # hauteurs d'Audiveris mal lues (à 131 dpi par exemple) : deux notes sur quatre alignées, les positions estimées
    # ne valent rien, les syllabes qu'il a posées sur ses notes (reportées par lecture._reporte_paroles) restent
    systeme_de = {1: 0}
    aud = {0: {0: [(100.0, 60, 1, 0.0), (120.0, 61, 1, 0.3), (140.0, 63, 1, 0.6), (160.0, 64, 1, 0.9)]}}
    homr = [dict(_note(0, 60, 1), paroles={1: {'texte': 'a', 'syl': 'single'}}),
            dict(_note(2, 62, 1), paroles={1: {'texte': 'b', 'syl': 'single'}}),
            dict(_note(3, 64, 1), paroles={1: {'texte': 'c', 'syl': 'single'}})]
    lignes = {0: [{'systeme': 0, 'couplet': 1, 'syllabes': [[100, 'x', 'single'], [130, 'y', 'single'],
                                                            [160, 'z', 'single']]}]}
    assert P.reporte_lignes(lignes, (systeme_de, aud), {0: homr}, {1: (0, 0, 4)}) == {}
