"""Méthode rapide du site (rapport 31) : 8 passes seulement là où le modèle greffé existe, et par défaut sur un téléphone."""
import sys
from pathlib import Path

from moteur import chant

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'navigateur' / 'py'))
import site_web  # noqa: E402


def test_hors_du_site_huit_passes_deviennent_vingt(monkeypatch):
    assert [chant.passes(q) for q in (4, 8, 20, 40)] == [4, 20, 20, 40]
    monkeypatch.setattr(chant, 'RAPIDE', True)
    assert [chant.passes(q) for q in (4, 8, 20, 40)] == [4, 8, 20, 40]


def test_telephone_rapide_sauf_choix():
    class P:
        etat = {}

    def ouvre(reglages):
        init, defaut = site_web._qualite_telephone(lambda self, i: setattr(self, 'etat', {'reglages': reglages}), lambda self: {'qualite': 20})
        p = P()
        init(p, 'x')
        return p.etat['reglages'], defaut(p)

    assert ouvre({'qualite': 20}) == ({'qualite': 8}, {'qualite': 8})  # projet d'avant, projet neuf
    assert ouvre({'qualite': 20, 'qualite_choisie': True})[0]['qualite'] == 20
    assert ouvre({'qualite': 40})[0]['qualite'] == 40
    assert ouvre(None)[0] is None  # partition pas encore lue
