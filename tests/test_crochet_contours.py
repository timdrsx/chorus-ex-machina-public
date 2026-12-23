"""Crochet dessiné en contours, un peu différent de ceux de la bibliothèque : accepté un peu au-delà du seuil, lui seul."""
from types import SimpleNamespace

import pymupdf
import pytest

from moteur import formes

SP = 6.0


@pytest.mark.parametrize('code, distance, lu', [(0xE243, 0.135, True), (0xE243, 0.16, False), (0xE4E5, 0.135, False)])
def test_crochet_au_dela_du_seuil(monkeypatch, code, distance, lu):
    page = pymupdf.open().new_page()
    forme = page.new_shape()
    forme.draw_bezier((100, 100), (108, 106), (108, 112), (104, 119))
    forme.draw_line((104, 119), (100, 108))
    forme.finish(fill=(0, 0, 0), color=None, closePath=True)
    forme.commit()
    monkeypatch.setattr(formes, 'bibliotheque', lambda: SimpleNamespace(reconnait=lambda f: (code, distance, (0.0, 0.0))))
    st = SimpleNamespace(sp=SP, top=100.0, bottom=100.0 + 4 * SP, x0=50.0, x1=400.0)
    assert [r[0] for r in formes.reconnait_contours(page, page.get_drawings(), [st])] == ([code] if lu else [])
