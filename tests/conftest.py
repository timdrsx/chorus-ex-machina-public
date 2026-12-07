"""Réglages communs de la suite : chemins, base de la chorale (facultative), lecture des PDF gravés.

La suite se lance depuis n'importe où ; les chemins sont ramenés à la racine du projet (ceux des essais en dépendent).
`CHORUS_APPLI` et `CHORUS_ESSAIS` désignent d'autres copies de `appli/` et `essais/` (tests/outils/mutations.py :
la suite y est jouée contre un moteur cassé exprès, sans toucher à la copie de travail).
"""
import os
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
APPLI = Path(os.environ.get('CHORUS_APPLI') or RACINE / 'appli')
ESSAIS = Path(os.environ.get('CHORUS_ESSAIS') or RACINE / 'essais')
BASE = RACINE / 'base'

os.chdir(RACINE)
for p in (APPLI, ESSAIS, RACINE / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

RAISON_BASE = ("base de partitions absente (hors git) : ce test lit des PDF du réglage ; il tourne sur une "
               "machine qui a la base")


def base_presente():
    return BASE.is_dir() and any(BASE.iterdir())


@pytest.fixture
def lire(tmp_path):
    """Grave une partition de test (graveur.Partition) dans un PDF temporaire et le lit : modèle du lecteur."""
    import graveur
    from moteur import vectoriel

    def _lire(part, nom='piece.pdf'):
        chemin = graveur.grave(part, tmp_path / nom)
        return vectoriel.lire_modele(str(chemin))
    return _lire


def pytest_collection_modifyitems(config, items):
    if base_presente():
        return
    saute = pytest.mark.skip(reason=RAISON_BASE)
    for item in items:
        if 'base' in item.keywords:
            item.add_marker(saute)
