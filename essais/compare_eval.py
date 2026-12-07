"""Compare deux résultats d'eval_vect.py fichier par fichier (fiab, mesures, paroles, perdues, portées).

Usage : python -X utf8 essais/compare_eval.py avant.json [après.json, défaut essais/eval_vect.json]
Le détail par fichier n'est montré que pour le réglage ; le contrôle n'est donné qu'en totaux (règle du projet).
"""
import json
import sys

sys.path.insert(0, 'essais')
from jeux import jeu  # noqa: E402

CHAMPS = ('fiab', 'mesures', 'paroles', 'perdues', 'portees')
a = {x['f']: x for x in json.load(open(sys.argv[1], encoding='utf-8'))}
b = {x['f']: x for x in json.load(open(sys.argv[2] if len(sys.argv) > 2 else 'essais/eval_vect.json', encoding='utf-8'))}
for j in ('reglage', 'controle'):
    fs = [f for f in a if jeu(f) == j]
    diff = [f for f in fs if any(a[f].get(c) != b.get(f, {}).get(c) for c in CHAMPS)]
    faux = lambda d: sum(round((1 - (d[f].get('fiab') or 0)) * (d[f].get('mesures') or 0) * (d[f].get('portees') or 0))  # noqa: E731
                         for f in fs if d[f].get('mesures'))
    par = lambda d: sum(d[f].get('paroles') or 0 for f in fs)  # noqa: E731
    n98 = lambda d: sum((d[f].get('fiab') or 0) >= 0.98 for f in fs)  # noqa: E731
    print(f'{j}: ≥98 % {n98(a)} -> {n98(b)} ; portées-mesures fausses {faux(a)} -> {faux(b)} ; paroles {par(a)} -> '
          f'{par(b)} ; fichiers différents {len(diff)} (mieux {sum((b[f].get("fiab") or 0) > (a[f].get("fiab") or 0) for f in diff)}, '
          f'moins bien {sum((b[f].get("fiab") or 0) < (a[f].get("fiab") or 0) for f in diff)})')
    if j == 'reglage':
        for f in diff:
            print('   ', f, {c: (a[f].get(c), b[f].get(c)) for c in CHAMPS if a[f].get(c) != b[f].get(c)})
