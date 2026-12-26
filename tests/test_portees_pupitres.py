"""L'éditeur montre une portée par pupitre, du début à la fin (`lignes.separe`) : jamais « Soprano / Alto » sur une portée,
ni « S/A » et « T/B » à côté de quatre portées à moitié vides. Les pistes chantées ne changent pas."""
import xml.etree.ElementTree as ET
from fractions import Fraction as F

import graveur as G
import pytest
from graveur import Mesure, Note as N
from moteur import lignes, projet
from test_pistes_ouvert_serre import MESURES, ouvertes, portee


def separe(*portees):
    part = {'mesures': MESURES, 'portees': list(portees), 'alertes': []}
    neuve, st = lignes.separe(part)
    chantees = [s for s in st if s['chante']]
    noms = [pu['nom'] for s in chantees for pu in s['pupitres']]
    assert len(noms) == len(set(noms)) == len(chantees)  # un pupitre, une portée
    assert [s['index'] for s in st] == list(range(len(neuve['portees'])))
    avant = lignes.toutes(part, lignes.structure_auto(part))
    apres = lignes.toutes(neuve, st)
    assert chante(apres) == chante(avant)
    return neuve, st


def chante(L):
    return {k: [(e['t'], e['dur'], e['pitch'], e.get('texte')) for e in x['evts'] if e['pitch']] for k, x in L.items()}


SERREES = (0, 1), (2, 3)


def test_serree_puis_ouverte_nommees():
    # une partition serrée puis ouverte : S/A et T/B, puis S, A, T, B
    neuve, st = separe(portee('S/A', 'G', {74: (0, 1), 69: (0, 1)}), portee('T/B', 'F', {62: (0, 1), 50: (0, 1)}),
                       *ouvertes((2, 3), ('Soprano', 'Alto', 'Ténor', 'Basse')))
    assert [p['nom'] for p in neuve['portees']] == ['Soprano', 'Alto', 'Ténor', 'Basse']
    assert [p['cle'] for p in neuve['portees']] == ['G', 'G', 'G8b', 'F']  # la clé du ténor écrit seul
    assert all(len({x['mesure'] for x in p['notes']}) == 8 for p in neuve['portees'])  # aucune portée à moitié vide


def test_serree_du_debut_a_la_fin():
    neuve, _ = separe(portee('S/A', 'G', {74: range(4), 69: range(4)}), portee('T/B', 'F', {62: range(4), 50: range(4)}))
    assert [{x['pitch'] for x in p['notes']} for p in neuve['portees']] == [{74}, {69}, {62}, {50}]
    assert {x['voix'] for p in neuve['portees'] for x in p['notes']} == {'1'}  # une seule voix : pas de silences en trop


def test_choeur_qui_se_resserre():
    s, a, t, b = ouvertes((0, 1))
    neuve, st = separe(portee('Soprano', 'G', {72: (0, 1), 74: (2, 3), 69: (2, 3)}), a,
                       portee('Tenor', 'F', {60: (0, 1), 62: (2, 3), 50: (2, 3)}), b)
    assert [sorted({x['pitch'] for x in p['notes']}) for p in neuve['portees']] == [[72, 74], [67, 69], [60, 62], [48, 50]]
    assert not any('tutti' in x or 'rang' in x for x in st)


def test_partition_ouverte_inchangee():
    part = {'mesures': MESURES, 'portees': ouvertes(range(4)), 'alertes': []}
    assert lignes.separe(part)[0] is part


def test_paroles_sous_chaque_pupitre():
    # paroles écrites sur les notes du haut seulement : la portée des altis les montre aussi
    sa = portee('S/A', 'G', {74: range(4), 69: range(4)})
    for x in sa['notes']:
        if x['pitch'] == 69:
            x['paroles'] = {}
    neuve, _ = separe(sa, portee('T/B', 'F', {62: range(4), 50: range(4)}))
    assert all(x['paroles'][1]['texte'] == 'la' for x in neuve['portees'][1]['notes'])


def test_note_tenue_de_l_autre_voix_pas_reprise():
    # le ténor finit avant la basse, sans silence écrit : il se tait, il ne glisse pas sur la note de la basse
    p = portee('T/B', 'F', {62: (0,), 50: (0,)})
    p['notes'] = [dict(p['notes'][0], t=F(0), dur=d, pitch=h, voix=v, mesure=1) for h, d, v in ((62, F(1), '1'),
                                                                                             (50, F(4), '2'))]
    notes, _ = lignes._part_du_pupitre(p, [1, 1], 0)
    assert [(x['pitch'], x['dur']) for x in notes] == [(62, 1)]


def test_liaison_entre_deux_mesures_aux_voix_numerotees_autrement(tmp_path):
    sa = portee('S/A', 'G', {74: range(4), 69: range(4)})
    for x in sa['notes']:
        if x['pitch'] == 74 and x['mesure'] == 2:
            x['voix'] = '3'
            x['liee'] = x['t'] == 4
    mesures = [dict(m, ts=(4, 4)) for m in MESURES]
    part = {'mesures': mesures, 'portees': [sa, portee('T/B', 'F', {62: range(4), 50: range(4)})], 'alertes': []}
    f = tmp_path / 'lu.musicxml'
    lignes.musicxml_portees(lignes.separe(part)[0], f)
    m1, m2 = ET.parse(f).getroot().find('part').findall('measure')[:2]
    assert [n.find('tie').get('type') for n in (m1.findall('note')[-1], m2.find('note'))] == ['start', 'stop']


def test_remarques_et_piano_suivent_leur_portee():
    piano = dict(portee('Piano', 'G', {60: range(4)}))
    part = {'mesures': MESURES, 'portees': [portee('S/A', 'G', {74: range(4), 69: range(4)}),
                                           portee('T/B', 'F', {62: range(4), 50: range(4)}), piano],
            'alertes': [{'mesure': '1', 'portee': 1, 'texte': 'x'}, {'mesure': None, 'portee': None, 'texte': 'y'}]}
    neuve, st = lignes.separe(part)
    assert [a['portee'] for a in neuve['alertes']] == [2, None]  # T/B : la portée du ténor
    assert neuve['portees'][4] is piano and not st[4]['chante']


@pytest.fixture
def pdf_serre(tmp_path, monkeypatch):
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    m = Mesure([[[N(('E5',), F(2), paroles={1: ('la', 'single')}), N(('D5',), F(2), paroles={1: ('li', 'single')})], [N(('G4',), F(4))]],
                [[N(('B3',), F(4))], [N(('G2',), F(2)), N(('C3',), F(2))]]])
    part = G.Partition([G.Portee('S/A', 'G'), G.Portee('T/B', 'F')], [G.Systeme([0, 1], [m, m]), G.Systeme([0, 1], [m, m])])
    return part


def test_projet_editeur_et_relecture(pdf_serre, tmp_path):
    f = tmp_path / 'choeur.pdf'
    G.grave(pdf_serre, f)
    P = projet.Projet.creer('choeur.pdf', f.read_bytes())
    P.lire()
    noms = ['Soprano', 'Alto', 'Ténor', 'Basse']
    assert P.etat['statut'] == 'pret', P.etat.get('erreur')
    assert [s['nom'] for s in P.etat['structure']] == noms
    E = P.edition()
    assert [x.findtext('part-name') for x in E.root.findall('part-list/score-part')] == noms
    avant = chante(P.lignes())
    n = next(x for x in E.index()['portees'][1] if not x['silence'])
    P.edite('hauteur', n['id'], pas=1)
    P.relire_si_besoin()
    assert [s['nom'] for s in P.etat['structure']] == noms  # la relecture d'une correction garde les portées
    apres = chante(P.lignes())
    assert {k for k in avant if avant[k] != apres[k]} == {'Alto'}
