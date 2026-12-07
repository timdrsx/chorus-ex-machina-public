"""Mesures-pièges de la base de partitions : pour chaque règle du lecteur, deux mesures de PDF du **réglage**
qui se lisent juste grâce à elle (et autrement sans elle : voir tests/outils/fige_base.py, qui les a choisies en
cassant chaque règle). Ce que la règle fixe dans chaque mesure doit rester ce qui a été figé : le rythme (attaques,
durées, nombre de têtes, silences) ou la place des syllabes, pas les hauteurs ni les lettres, qu'une autre correction
peut rectifier sans rien défaire (une clé de sol octaviée enfin reconnue, une lettre enfin lue).

Sauté, avec sa raison, sur une machine sans la base (intégration continue). Les PDF sont désignés par une clé (empreinte
de leur chemin) ; `python -X utf8 tests/outils/trouve.py <clé>` donne le chemin sur une machine qui a la base.
"""
import os
import sys
from pathlib import Path

import pytest

from conftest import BASE, RACINE
from jeux import jeu

sys.path.insert(0, str(Path(__file__).parent / 'outils'))
from fige_base import cle  # noqa: E402

try:
    from base_attendus import PIEGES
except ImportError:  # liste pas encore figée
    PIEGES = []

pytestmark = pytest.mark.base
_LUS = {}


@pytest.fixture(scope='module')
def index():
    """Clé -> chemin (relatif à la racine) de chaque PDF de la base."""
    out = {}
    for d, _sd, fs in os.walk(BASE):
        for f in fs:
            if f.lower().endswith('.pdf'):
                rel = Path(d, f).relative_to(RACINE).as_posix()
                out[cle(rel)] = rel
    return out


def _lecture(chemin):
    if chemin not in _LUS:
        import lit_mesures
        _LUS[chemin] = lit_mesures.lit(chemin)
    return _LUS[chemin]


def test_pieges_figes():
    assert len(PIEGES) >= 20, 'liste des mesures-pièges vide ou tronquée : relancer tests/outils/fige_base.py'


@pytest.mark.parametrize('piege', PIEGES, ids=lambda p: f"{p['mutation']}-{p['cle']}-m{p['mesure']}")
def test_mesure_piege(piege, index):
    chemin = index.get(piege['cle'])
    if chemin is None:
        pytest.skip(f"PDF {piege['cle']} absent de cette copie de la base (base différente de celle du réglage figé)")
    assert jeu(chemin) == 'reglage', 'un test ne lit jamais un fichier du contrôle'
    lu = _lecture(chemin)
    assert lu is not None, f'{chemin} : illisible en vectoriel'
    m = lu['mesures'].get(str(piege['mesure']))
    assert m is not None, f"{chemin} : mesure {piege['mesure']} absente ({len(lu['mesures'])} mesures lues)"
    assert m['alertes'] == [], f"{chemin}, mesure {piege['mesure']} ({piege['regle']}) : {m['alertes']}"
    assert m[piege['facette']] == piege['empreinte'], (
        f"{chemin}, mesure {piege['mesure']} ({piege['regle']}) : {piege['facette']} changé\n"
        f"  lu      {m['resume']}\n  attendu {piege['resume']}")
