"""Compare deux résultats du banc externe, partition par partition (mesures justes par pupitre).

Usage : JEU_EXTERNE=ext_reglage python -X utf8 essais/compare_externe.py <étiquette avant> <étiquette après> [numerique]
Sur B1 (contrôle pur), seuls les totaux sont donnés.
"""
import json
import os
import sys
from pathlib import Path

jeu = os.environ.get('JEU_EXTERNE', 'b1')
base = Path(__file__).resolve().parent.parent / 'livraisons' / jeu
t = sys.argv[3] if len(sys.argv) > 3 else 'numerique'
a, b = ({r['id']: r for r in json.loads((base / f'resultats_{t}_{e}.json').read_text(encoding='utf-8'))}
        for e in sys.argv[1:3])
cle = 'voix_mesures_justes'
v = lambda r: r.get(cle, 0) if 'erreur' not in r else 0  # noqa: E731
mieux = [i for i in a if v(b[i]) > v(a[i]) + 1e-9]
moins = [i for i in a if v(b[i]) < v(a[i]) - 1e-9]
j98 = lambda d: sum(v(r) >= 0.98 for r in d.values())  # noqa: E731
print(f'{jeu} : ≥ 98 % {j98(a)} -> {j98(b)} ; mieux {len(mieux)}, moins bien {len(moins)} ; mesures justes moyennes '
      f'{sum(map(v, a.values())) / len(a):.4f} -> {sum(map(v, b.values())) / len(b):.4f}')
if jeu != 'b1':
    for i in moins:
        print('  recul', i, round(v(a[i]), 4), '->', round(v(b[i]), 4))
