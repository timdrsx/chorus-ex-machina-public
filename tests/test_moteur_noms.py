"""Garde-fou du moteur : une fonction de module définie deux fois écrase la première sans bruit (chantier 07,
pupitres des scans : un second `_remplit` dans lecture.py cassait la seconde lecture, rattrapée par un try)."""
import ast
from pathlib import Path

MOTEUR = Path(__file__).resolve().parent.parent / 'appli' / 'moteur'


def test_aucune_fonction_du_moteur_definie_deux_fois():
    doublons = {}
    for f in sorted(MOTEUR.glob('*.py')):
        noms = [n.name for n in ast.parse(f.read_text(encoding='utf-8')).body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        d = sorted({x for x in noms if noms.count(x) > 1})
        if d:
            doublons[f.name] = d
    assert doublons == {}
