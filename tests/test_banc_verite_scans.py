"""Chantier 08, étape 4 : le banc des mesures certifiées voit ce qu'on abîme, et seulement ce qui est certifié."""
import os
import sys
from fractions import Fraction as F
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / 'essais'))


@pytest.fixture(scope='module')
def B():
    ici = os.getcwd()
    try:
        import banc_verite_scans
        import banc_verite_vrais  # noqa: F401 - se place dans le dossier des données
    finally:
        os.chdir(ici)
    return banc_verite_scans


GAMME = (60, 62, 64, 65, 67, 69, 71, 72)


def _partition(decalage=0, mesures=8, sans=(), syllabe='la', paroles_sur=0):
    """Deux portées, une mesure de deux blanches par degré ; la seconde portée une octave et demie plus bas."""
    gardees = [i for i in range(mesures) if i not in sans]
    ms = [{'n': j + 1, 'orig': j, 'passage': 1, 'debut': F(4 * j), 'duree': F(4)} for j in range(len(gardees))]
    portees = []
    for k, base in enumerate((0, -19)):
        notes = [{'t': F(4 * j + d), 'dur': F(2), 'pitch': GAMME[i % 8] + base + decalage + d, 'mesure': j + 1,
                  'paroles': {1: {'texte': f'{syllabe}{i}'}} if d == 0 and k == paroles_sur else {}}
                 for j, i in enumerate(gardees) for d in (0, 2)]
        portees.append({'nom': f'P{k}', 'notes': notes})
    return {'mesures': ms, 'portees': portees}


def _scan(B, mesures=8, certifiees=True, octave_sure=True):
    """Systèmes certifiés de la même musique, quatre mesures par système."""
    cols = B.colonnes(_partition(mesures=mesures))
    return [[{'octave_sure': octave_sure, 'mesures': [
        {'notes_certifiees': certifiees, 'paroles_certifiees': certifiees, 'liees': set(), 'totaux': [F(4)], **c[k]}
        for c in cols[a:a + 4]]} for k in (0, 1)] for a in range(0, mesures, 4)]


def test_lecture_parfaite(B):
    c = B.juge(_scan(B), B.colonnes(_partition()))
    assert (c['mesures_certifiees'], c['mesures_justes'], c['notes_justes'], c['notes_en_trop']) == (16, 16, 32, 0)
    assert (c['syllabes'], c['syllabes_justes'], c['syllabes_en_trop']) == (8, 8, 0)


def test_mesure_perdue_ne_decale_pas_les_suivantes(B):
    c = B.juge(_scan(B), B.colonnes(_partition(sans=(2,))))
    assert (c['notes'], c['notes_justes'], c['notes_en_trop']) == (32, 28, 0)
    assert c['mesures_perdues'] == 2 and c['syllabes_justes'] == 7


def test_mesure_mal_lue_reste_jugee(B):
    """Une mesure sans rien de commun est placée entre ses voisines : ses fausses notes comptent en trop."""
    p = _partition()
    for q in p['portees']:
        for n in q['notes']:
            n['pitch'] += (n['mesure'] == 3) * 1
    c = B.juge(_scan(B), B.colonnes(p))
    assert (c['notes_justes'], c['notes_en_trop'], c['mesures_perdues']) == (28, 4, 0)


def test_duree_fausse_garde_la_hauteur(B):
    p = _partition()
    p['portees'][0]['notes'][0]['dur'] = F(1)
    c = B.juge(_scan(B), B.colonnes(p))
    assert (c['notes_justes'], c['hauteurs_justes'], c['mesures_justes']) == (31, 32, 15)


def test_octave_comptee_a_part_si_elle_est_sure(B):
    p = _partition(decalage=12)
    assert B.juge(_scan(B), B.colonnes(p))['notes_octave'] == 32
    c = B.juge(_scan(B, octave_sure=False), B.colonnes(p))
    assert (c['notes_justes'], c['notes_octave']) == (32, 0)


def test_syllabe_sur_l_autre_portee(B):
    c = B.juge(_scan(B), B.colonnes(_partition(paroles_sur=1)))
    assert (c['syllabes_justes'], c['syllabes_ailleurs']) == (0, 8)


def test_rien_de_certifie_rien_de_juge(B):
    c = B.juge(_scan(B, certifiees=False), B.colonnes(_partition(decalage=1)))
    assert c['notes'] == c['notes_en_trop'] == c['syllabes'] == 0 and c['mesures'] == 16


def test_note_tenue_par_dessus_la_barre(B):
    """Le moteur fond deux notes liées de part et d'autre de la barre : la même musique que l'image."""
    p = _partition()
    ns = p['portees'][0]['notes']
    ns[1]['pitch'] = ns[2]['pitch']
    ref = B.colonnes(p)
    ns[1]['dur'] = F(4)
    ns[1]['paroles'], ns[2:3] = {}, []
    assert B.colonnes(p)[1][0]['notes'] == ref[1][0]['notes']


def test_reprise_comptee_une_fois_paroles_reunies(B):
    p = _partition(mesures=2)
    p['mesures'][1].update(orig=0, passage=2)
    cols = B.colonnes(p)
    assert len(cols) == 1 and len(cols[0][0]['notes']) == 2 and {s for _, s in cols[0][0]['syl']} == {'la'}


def test_abimer_fait_baisser_le_score_d_autant(B):
    c = B.juge(_scan(B, mesures=80), B.abime(B.colonnes(_partition(mesures=80)), 0.2))
    assert 0.7 < c['notes_justes'] / c['notes'] < 0.9


def test_controle_en_totaux_seulement(B):
    r = B.resume([('a', 'reglage', 100, B.Counter(notes=2), None), ('b', 'controle', 300, B.Counter(notes=3), None)])
    assert list(r['scans']) == ['a'] and r['jeux']['controle']['notes'] == 3
    assert list(r['resolutions']['controle']) == ['plus de 250 dpi']
    assert not any('b' == l.split()[0] for l in B.compare(r, r))


def _serre(B, scan):
    """Le même scan, ses deux portées imprimées sur une seule (chœur serré)."""
    return [[dict(a, mesures=[dict(x, notes=x['notes'] | y['notes'], syl=x['syl'] | y['syl'])
                              for x, y in zip(a['mesures'], b['mesures'])])] for a, b in scan]


def test_portee_serree_repartie_sur_deux_lignes(B):
    """Une portée « S/A » que le moteur sépare en deux pupitres est juste en entier ; une voix fausse se voit."""
    c = B.juge(_serre(B, _scan(B)), B.colonnes(_partition()))
    assert (c['notes'], c['notes_justes'], c['notes_en_trop']) == (32, 32, 0)
    p = _partition()
    for n in p['portees'][1]['notes']:
        n['pitch'] += 1
    c = B.juge(_serre(B, _scan(B)), B.colonnes(p))
    assert c['notes_justes'] == 16


def test_portees_ouvertes_jamais_reunies(B):
    """Autant de lignes que de portées imprimées : aucune réunion possible."""
    cols = B.colonnes(_partition())
    assert B._portees_serrees({k: [x[k] for x in cols] for k in (0, 1)}, 2) == {}
