"""Petite note (appoggiature) d'un PDF lu à la forme de ses signes : reconnue à la largeur de sa tête, elle ne compte pas
dans la mesure. Les autres signes gardent leur taille."""
import pymupdf
import pytest

from moteur import formes, vectoriel

SP = 6.0
NOIRE, RONDE = 0xE0A4, 0xE0A2


@pytest.fixture
def tailles(monkeypatch):
    """Taille, en interlignes, que reçoivent les signes (code, largeur en interlignes) dessinés sur une page."""
    def _tailles(signes):
        page = pymupdf.open().new_page()
        rec = []
        for i, (code, largeur) in enumerate(signes):
            x, w = 60 + 30 * i, largeur * SP
            page.draw_oval(pymupdf.Rect(x, 100 - SP / 2, x + w, 100 + SP / 2), color=None, fill=(0, 0, 0))
            rec.append((code, x, 100.0, w, SP, 'police'))
        monkeypatch.setattr(formes, 'reconnait_caracteres', lambda *a: (rec, set()))
        return [round(float(g.taille) / SP, 2) for g in sorted(vectoriel.glyphes_page(page, {}), key=lambda g: g.x)]
    return _tailles


def test_petite_note(tailles):
    assert tailles([(NOIRE, 1.2), (NOIRE, 0.82), (NOIRE, 1.2), (NOIRE, 1.2)]) == [4, 2.73, 4, 4]


def test_les_autres_signes_gardent_leur_taille(tailles):
    assert tailles([(NOIRE, 1.2), (NOIRE, 1.3), (RONDE, 1.7), (RONDE, 1.1), (NOIRE, 1.2)]) == [4] * 5
