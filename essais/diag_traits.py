"""Diagnostic des traits d'union des paroles lues sur les faux scans du RÉGLAGE (jamais le contrôle) : exemples
d'erreurs de syllabique (begin/middle/end/single) parmi les syllabes lues justes dans leur ligne.

Usage : python -X utf8 essais/diag_traits.py [n chants] [--variantes=...]
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_paroles as E  # noqa: E402

if __name__ == '__main__':
    import warnings
    warnings.filterwarnings('ignore')
    n = int(next((a for a in sys.argv[1:] if a.isdigit()), 20))
    variantes = next((a.split('=', 1)[1].split(',') for a in sys.argv[1:] if a.startswith('--variantes=')),
                     'couplets+parasites,rattache,place-ctc-bandes,connu-latin'.split(','))
    R = json.load(open(E.BANCS['reglage'], encoding='utf-8'))[:n]
    E.EXEMPLES = []
    for r in R:
        avant = len(E.EXEMPLES)
        E.mesure_chant(r, variantes=tuple(variantes))
        for v, l, i, j, sv, sl in E.EXEMPLES[avant:]:
            def montre(s, k):
                return ' '.join(('[' if q == k else '') + t + {'begin': '-', 'middle': '-', 'end': '', 'single': ''}[y]
                                + (']' if q == k else '') for q, (t, y) in enumerate(s[max(0, k - 4):k + 5], max(0, k - 4)))
            print(f"{Path(r['f']).stem[:30]:30s} {v:>6s}>{l:6s} | vrai: {montre(sv, i)} | lu: {montre(sl, j)}")
    print(Counter(f'{v}>{l}' for v, l, *_ in E.EXEMPLES).most_common())
