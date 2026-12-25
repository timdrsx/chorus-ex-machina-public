"""Réglage du tempo : l'en-tête de l'original, la place des mesures et les indications écrites montrés à côté."""
from fractions import Fraction as F
from types import SimpleNamespace

import cv2
import numpy as np
from moteur import projet


def _place(page, x0, haut):
    return {'page': page, 'x0': x0, 'x1': x0 + 0.2, 'y0': haut - 0.03, 'y1': haut + 0.2,
            'portees': [[haut, haut + 0.02], [haut + 0.1, haut + 0.12]], 'ratio': 0.5}


# deux mesures écrites, chantées deux fois
MESURES = [{'n': k + 1, 'orig': k % 2, 'debut': F(4 * k), 'duree': F(4)} for k in range(4)]


def _reperes(dossier, places, pages=1, indications=(), **etat):
    (dossier / 'pages').mkdir(exist_ok=True)
    for n in range(1, pages + 1):
        cv2.imencode('.png', np.full((200, 100), 255, np.uint8))[1].tofile(str(dossier / 'pages' / f'{n}.png'))
    P = SimpleNamespace(partition={'mesures': MESURES, 'indications': list(indications)}, dir=dossier,
                        etat={'nb_pages': pages, **etat}, edition=lambda: SimpleNamespace(places=lambda: places))
    return projet.Projet.reperes_tempo(P)


def test_l_entete_va_du_haut_de_la_page_a_la_premiere_portee(tmp_path):
    r = _reperes(tmp_path, {0: _place(1, 0.1, 0.3), 1: _place(1, 0.4, 0.3)})
    assert r['entete'] == {'page': 1, 'y0': 0.0, 'y1': r['entete']['y1'], 'ratio': 0.5}
    assert 0.32 < r['entete']['y1'] < 0.4  # la première portée entière, pas la seconde


def test_une_couverture_est_passee(tmp_path):
    assert _reperes(tmp_path, {0: _place(2, 0.1, 0.3)}, pages=2)['entete']['page'] == 2


def test_une_piece_au_milieu_de_la_page_ne_montre_pas_la_precedente(tmp_path):
    e = _reperes(tmp_path, {0: _place(1, 0.1, 0.6)}, parent='messe', partie={'de': 5, 'a': 6})['entete']
    assert 0.45 < e['y0'] < 0.57 and 0.62 < e['y1'] < 0.7
    # la première pièce garde tout le haut de la page
    assert _reperes(tmp_path, {0: _place(1, 0.1, 0.6)}, parent='messe', partie={'de': 0, 'a': 4})['entete']['y0'] == 0


def test_sans_place_le_haut_de_la_premiere_page(tmp_path):
    r = _reperes(tmp_path, {})
    assert r['entete']['page'] == 1 and r['entete']['y1'] > 0.2 and r['mesures'] == [None] * 4


def test_une_mesure_reprise_garde_sa_place(tmp_path):
    a, b = _place(1, 0.1, 0.3), _place(1, 0.4, 0.3)
    assert _reperes(tmp_path, {0: a, 1: b})['mesures'] == [a, b, a, b]


def test_seules_les_indications_de_tempo_une_fois_chacune(tmp_path):
    ind = [{'t': F(9), 'texte': 'rit.'}, {'t': F(9), 'texte': 'rit.'}, {'t': F(0), 'texte': 'Andante'},
           {'t': F(4), 'texte': 'dolce'}, {'t': F(4), 'barre': True}, {'t': F(12), 'texte': 'a tempo'}]
    assert _reperes(tmp_path, {}, indications=ind)['indications'] == [
        {'mesure': 1, 'texte': 'Andante'}, {'mesure': 3, 'texte': 'rit.'}, {'mesure': 4, 'texte': 'a tempo'}]


def test_une_partition_sans_image(tmp_path):
    r = _reperes(tmp_path, {}, pages=0)
    assert r['pages'] == 0 and r['entete'] is None
