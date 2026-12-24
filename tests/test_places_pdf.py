"""Place de chaque mesure sur l'original, pour un PDF lu exactement : l'éditeur montre l'extrait de la mesure à côté de
ce qui a été lu (sur téléphone, une mesure à la fois)."""
from fractions import Fraction as F
from types import SimpleNamespace

import graveur as G
import pymupdf
from graveur import Mesure, Note as N
from moteur import edition, lignes, parties, projet, vectoriel

SATB2 = [G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')]


def _mesure():
    return Mesure([[[N(('C5',), F(2)), N(('D5',), F(2))]], [[N(('C3',), F(4))]]])


def _partition():
    return G.Partition(SATB2, [G.Systeme([0, 1], [_mesure(), _mesure()]), G.Systeme([0, 1], [_mesure(), _mesure()])])


def test_chaque_mesure_a_sa_place(lire):
    b = [m['boite'] for m in lire(_partition())['mesures']]
    assert len(b) == 4 and all(x['page'] == 1 for x in b)
    for x in b:
        assert 0 <= x['x0'] < x['x1'] <= 1 and 0 <= x['y0'] < x['portees'][0][0] < x['portees'][-1][1] < x['y1'] <= 1
        assert len(x['portees']) == 2
    # deux mesures d'un système : l'une à droite de l'autre ; deux systèmes : l'un sous l'autre, sans se mordre
    assert b[0]['x1'] <= b[1]['x0'] + 1e-3 and b[0]['y0'] == b[1]['y0']
    assert b[0]['y1'] < b[2]['portees'][0][0] and b[2]['y0'] > b[0]['portees'][-1][1]


def test_l_extrait_s_arrete_avant_les_systemes_voisins():
    # systèmes serrés : 40 points entre deux portées, moins que la marge des paroles (7 interlignes de 8)
    def mesure(haut):
        return {'page': 1, 'x': (100, 200), 'cadre': {'x0': 50, 'x1': 500, 'portees': [(haut, haut + 32)], 'sp': 8,
                                                      'tourne': pymupdf.Identity, 'page': (600, 800)}}
    a, b = vectoriel._boites([mesure(100), mesure(172)])
    assert 132 < a['y1'] * 800 < 172 and 132 < b['y0'] * 800 < 172


def _edition(part, dossier):
    """Éditeur d'un projet lu exactement, sans passer par le dépôt d'un fichier."""
    P = SimpleNamespace(dir=dossier, etat={})
    lues = projet.Projet._ecrit_boites(P, part)
    src = dossier / 'lu.musicxml'
    lignes.musicxml_portees(part, src)
    E = edition.Edition(dossier)
    E.cree(src)
    E.boites = lambda: projet.Projet.boites(P)
    return E.charge(), lues


def test_les_places_suivent_les_mesures_ajoutees_et_retirees(lire, tmp_path):
    E, lues = _edition(lire(_partition()), tmp_path)
    assert E.places() == dict(enumerate(lues))
    E.applique('mesure', 'm0-1', ou='avant')
    assert E.places() == {0: lues[0], 2: lues[1], 3: lues[2], 4: lues[3]}
    E.applique('supprime_mesure', 'm0-0')
    assert E.places() == {1: lues[1], 2: lues[2], 3: lues[3]}


def test_une_autre_partition_n_a_pas_de_place(lire, tmp_path):
    E, lues = _edition(lire(_partition()), tmp_path)
    E.boites = lambda: lues[:2]
    assert E.places() == {}


def test_une_partie_compte_ses_pages_depuis_la_sienne(lire, tmp_path):
    part = lire(_partition())
    for m in part['mesures'][2:]:
        m['boite'] = dict(m['boite'], page=3)
        m['page'] = 3
    P = SimpleNamespace(dir=tmp_path, etat={'parent': 'x'})
    assert [b['page'] for b in projet.Projet._ecrit_boites(P, parties.decoupe(part, 2, 3))] == [1, 1]
