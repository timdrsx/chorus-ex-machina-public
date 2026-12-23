"""Clé d'ut dessinée en contours (PDF sans police de musique) : reconnue à sa géométrie, la bibliothèque de formes n'en
a pas. Une barre de reprise, elle aussi haute de quatre interlignes, n'en est pas une."""
from types import SimpleNamespace

import pymupdf
import pytest

from moteur import formes

SP, HAUT, X = 6.0, 100.0, 60.0


def _page(dessin, milieu):
    """Page où `dessin` (polygones en interlignes, y vers le bas depuis le milieu) forme un seul tracé."""
    page = pymupdf.open().new_page()
    sh = page.new_shape()
    for poly in dessin:
        sh.draw_polyline([(X + x * SP, milieu + y * SP) for x, y in poly + poly[:1]])
    sh.finish(fill=(0, 0, 0), color=None, closePath=True)
    sh.commit()
    st = SimpleNamespace(top=HAUT, bottom=HAUT + 4 * SP, sp=SP, x0=50.0, x1=500.0)
    return [s for s in formes.reconnait_contours(page, page.get_drawings(), [st])]


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _miroir(poly):
    return [(x, -y) for x, y in poly]


BOUCLE = [(1.0, -0.1), (1.35, -0.9), (1.6, -0.35), (2.0, -0.3), (2.2, -1.0), (2.0, -1.7), (1.6, -1.8), (1.3, -1.4),
          (1.1, -1.5), (1.4, -1.95), (2.1, -2.0), (2.7, -1.5), (2.75, -0.8), (2.4, -0.15), (1.8, -0.05), (1.35, 0.0)]
CLE_UT = [_rect(0, -2, 0.5, 2), _rect(0.72, -2, 0.9, 2), BOUCLE, _miroir(BOUCLE)]
REPRISE = [_rect(0, -2, 0.5, 2), _rect(0.8, -2, 0.95, 2), _rect(1.7, -0.7, 2.1, -0.3), _rect(1.7, 0.3, 2.1, 0.7)]


@pytest.mark.parametrize('ligne', [2, 3])
def test_cle_ut_sur_sa_ligne(ligne):
    """Alto : troisième ligne ; ténor : quatrième. L'origine du symbole est sur la ligne du do."""
    y = HAUT + (4 - ligne) * SP
    cles = [s for s in _page(CLE_UT, y) if s[0] == 0xE05C]
    assert len(cles) == 1 and abs(cles[0][2] - y) < 0.1 * SP and abs(cles[0][1] - X) < 0.2 * SP


def test_barre_de_reprise_n_est_pas_une_cle():
    assert not [s for s in _page(REPRISE, HAUT + 2 * SP) if s[0] == 0xE05C]


def test_dessin_dissymetrique_refuse():
    """Deux barres puis une boucle en haut et un pavé en bas : pas une clé d'ut."""
    assert not [s for s in _page(CLE_UT[:3] + [_rect(1.0, 1.0, 2.7, 2)], HAUT + 2 * SP) if s[0] == 0xE05C]
