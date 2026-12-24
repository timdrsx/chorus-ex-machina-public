"""Un pupitre écrit tantôt sur sa portée (partition ouverte), tantôt sur une portée serrée S/A ou T/B, fait une seule
piste du début à la fin (`lignes._suites`, `_resserre`, `_noms_serres`, `_enchaine`). Pièces de 8 mesures de 4 temps, 4
systèmes de 2 mesures."""
from fractions import Fraction as F
from types import SimpleNamespace

import pytest

from moteur import lignes, projet

MESURES = [{'n': k + 1, 'orig': k, 'num': str(k + 1), 'passage': 1, 'debut': F(4 * k), 'duree': F(4), 'sys': k // 2}
           for k in range(8)]


def portee(nom, cle, voix):
    """voix : {hauteur: systèmes où elle sonne} ; chaque hauteur est une voix (une hampe), une noire par temps."""
    notes = [{'t': F(t), 'dur': F(1), 'pitch': h, 'voix': str(k + 1), 'paroles': {1: {'texte': 'la', 'syl': 'single'}},
              'po': False, 'mesure': 1 + t // 4, 'passage': 1}
             for k, (h, systemes) in enumerate(voix.items()) for s in systemes for t in range(8 * s, 8 * s + 8)]
    return {'nom': nom, 'cle': cle, 'armure': 0, 'notes': sorted(notes, key=lambda x: x['t']), 'silences': [],
            'instrument': ''}


def ouvertes(systemes, noms=('Soprano', 'Alto', 'Tenor', 'Bass')):
    return [portee(n, c, {h: systemes}) for n, c, h in zip(noms, ('G', 'G', 'G8b', 'F'), (72, 67, 60, 48))]


def lit(*portees):
    part = {'mesures': MESURES, 'portees': list(portees)}
    st = lignes.structure_auto(part)
    L = lignes.toutes(part, st)
    for x in L.values():  # chaque ligne couvre la pièce, sans trou ni recouvrement
        t = F(0)
        for e in x['evts']:
            assert e['t'] == t and e['dur'] > 0
            t += e['dur']
        assert t == 32
    return {k: [e['pitch'] for e in x['evts'] if e['pitch']] for k, x in L.items()}, st, part


SATB = {'Soprano': [72] * 16 + [74] * 16, 'Alto': [67] * 16 + [69] * 16,
        'Tenor': [60] * 16 + [62] * 16, 'Bass': [48] * 16 + [50] * 16}


def test_ouverte_puis_serree_nommee():
    L, st, _ = lit(*ouvertes((0, 1)), portee('S/A', 'G', {74: (2, 3), 69: (2, 3)}),
                   portee('T/B', 'F', {62: (2, 3), 50: (2, 3)}))
    assert L == SATB
    assert all(s['chante'] for s in st)  # l'éditeur cache les portées non chantées


def test_serree_sans_nom_puis_ouverte():
    L, _, _ = lit(portee('Portée 1', 'G', {74: (0, 1), 69: (0, 1)}), portee('Portée 2', 'F', {62: (0, 1), 50: (0, 1)}),
                  *ouvertes((2, 3)))
    assert L == {'Soprano': [74] * 16 + [72] * 16, 'Alto': [69] * 16 + [67] * 16,
                 'Tenor': [62] * 16 + [60] * 16, 'Bass': [50] * 16 + [48] * 16}


def test_dechant_au_dessus_du_choeur_reste_a_part():
    # « Soprano » et « S/A » dans un même système (le 2e) : deux pistes
    L, _, _ = lit(portee('Soprano', 'G', {79: (0, 1)}), portee('S/A', 'G', {74: (1, 2, 3), 69: (1, 2, 3)}),
                  portee('T/B', 'F', {62: (1, 2, 3), 50: (1, 2, 3)}))
    assert L['Soprano'] == [79] * 16 and L['Soprano (2)'] == [74] * 24


def test_divisions_communes_aux_deux_ecritures():
    # sopranes divisées sur la portée serrée seulement : les deux pistes chantent aussi le début à l'unisson
    o = ouvertes((0, 1))[:2]
    sa = portee('S/A', 'G', {77: (2, 3), 69: (2, 3)})
    sa['notes'] += [dict(x, pitch=74) for x in sa['notes'] if x['pitch'] == 77]
    L, _, _ = lit(*o, sa, portee('T/B', 'F', {62: range(4), 50: range(4)}))
    assert L['Soprano 1 (aigu)'] == [72] * 16 + [77] * 16
    assert L['Soprano 2 (grave)'] == [72] * 16 + [74] * 16
    assert L['Alto'] == SATB['Alto'][:16] + [69] * 16


def test_choeur_resserre_sur_les_portees_des_sopranes_et_tenors():
    s, a, t, b = ouvertes((0, 1))
    s = portee('Soprano', 'G', {72: (0, 1), 74: (2, 3), 69: (2, 3)})
    t = portee('Tenor', 'F', {60: (0, 1), 62: (2, 3), 50: (2, 3)})
    L, _, _ = lit(s, a, t, b)
    assert L == SATB


def test_sopranes_seules_a_se_diviser_ne_prennent_pas_les_altis():
    # les altis et basses se taisent, les ténors restent à une voix : les sopranes se divisent
    s, a, t, b = ouvertes((0, 1))
    s = portee('Soprano', 'G', {72: (0, 1), 74: (2, 3), 69: (2, 3)})
    t = portee('Tenor', 'F', {60: range(4)})
    part = {'mesures': MESURES, 'portees': [s, a, t, b]}
    assert lignes._resserre(part, [0, 1, 2, 3]) == {}


def test_un_choeur_range_sur_d_autres_portees_n_est_pas_deux_choeurs():
    L, _, _ = lit(portee('Portée 1', 'G', {74: (2, 3), 69: (2, 3)}), portee('Portée 2', 'F', {62: (2, 3), 50: (2, 3)}),
                  portee('Portée 3', 'G', {72: (0, 1), 67: (0, 1)}), portee('Portée 4', 'F', {60: (0, 1), 48: (0, 1)}))
    assert L == {{'Tenor': 'Ténor', 'Bass': 'Basse'}.get(k, k): v for k, v in SATB.items()}


def test_etiquette_lue_a_moitie():
    L, _, _ = lit(portee('S. A.', 'G', {72: range(4), 67: range(4)}), portee('T. B.', 'F', {60: (0, 1), 48: (0, 1)}),
                  portee('B.', 'F', {62: (2, 3), 50: (2, 3)}))
    assert L['Ténor'] == SATB['Tenor'] and L['Basse'] == SATB['Bass']


@pytest.mark.parametrize('nom, attendu', [('Sopranos (en fa)', None), ('S A', ['Soprano', 'Alto']),
                                          ('Sopranos-Altos', ['Soprano', 'Alto']), ('Sop. A.', ['Soprano', 'Alto'])])
def test_nom_de_portee_serree(nom, attendu):
    assert lignes._serree(nom, 'G') == attendu


def test_note_tenue_au_dela_de_son_systeme():
    n = {'pitch': 60}
    out = lignes._enchaine([dict(n, t=F(0), dur=F(5))], [dict(n, t=F(4), dur=F(1)), dict(n, t=F(6), dur=F(1))])
    assert [(e['t'], e['dur'], e['pitch']) for e in out] == [
        (0, 4, 60), (4, 1, 60), (5, 1, None), (6, 1, 60)]


def enregistre(part, st):
    P = SimpleNamespace(partition=part, etat={'reglages': {'voix': {}}}, voix_defaut=dict, sauve=lambda: None,
                        controle_perime=lambda: None)
    projet.Projet.maj_structure(P, st)
    return P.etat['structure']


def test_reglages_acceptent_le_meme_nom_sur_deux_portees_qui_se_suivent():
    _, st, part = lit(*ouvertes((0, 1)), portee('S/A', 'G', {74: (2, 3), 69: (2, 3)}),
                      portee('T/B', 'F', {62: (2, 3), 50: (2, 3)}))
    assert enregistre(part, st) == st


def test_reglages_refusent_le_meme_nom_sur_deux_portees_ensemble():
    _, st, part = lit(*ouvertes(range(4)))
    st[1]['pupitres'][0].update(nom='Soprano', lignes=['Soprano'])
    with pytest.raises(ValueError):
        enregistre(part, st)
