"""Diagnostic du texte des paroles lues sur les faux scans du RÉGLAGE (jamais le contrôle) : lignes de la vérité
dont des syllabes manquent ou sont fausses, avec la ligne lue en face.

Usage : python -X utf8 essais/diag_lignes.py [n chants] [--debut=k] [--variantes=...]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_paroles as E  # noqa: E402

if __name__ == '__main__':
    import warnings
    warnings.filterwarnings('ignore')
    n = int(next((a for a in sys.argv[1:] if a.isdigit()), 20))
    debut = int(next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--debut=')), 0))
    variantes = next((a.split('=', 1)[1].split(',') for a in sys.argv[1:] if a.startswith('--variantes=')),
                     'couplets+parasites,rattache,place-ctc-bandes,connu-latin'.split(','))
    R = json.load(open(E.BANCS['reglage'], encoding='utf-8'))[debut:debut + n]
    E.LIGNES = []
    for r in R:
        avant = len(E.LIGNES)
        E.mesure_chant(r, variantes=tuple(variantes))
        dpi = r['pages'][0].get('dpi')
        for manque, notes, vrai, lu in E.LIGNES[avant:]:
            print(f"{Path(r['f']).stem[:24]:24s} {dpi} -{manque:2d} {'N' if notes else ' '} | vrai: {vrai} | lu: {lu}")
