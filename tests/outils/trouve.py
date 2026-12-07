"""Chemin du PDF de la base qui porte une clé de tests/base_attendus.py (sur une machine qui a la base).

    python -X utf8 tests/outils/trouve.py 1a2b3c4d5e6f [autres clés...]
"""
import os
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
from fige_base import cle  # noqa: E402

voulues = set(sys.argv[1:])
for d, _sd, fs in os.walk(RACINE / 'base'):
    for f in fs:
        rel = Path(d, f).relative_to(RACINE).as_posix()
        if f.lower().endswith('.pdf') and cle(rel) in voulues:
            print(cle(rel), rel)
