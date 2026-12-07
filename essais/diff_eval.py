"""Compare essais/eval_vect.json à la référence essais/eval_vect_avant.json : fiabilité et paroles."""
import json

a = {x['f']: x for x in json.load(open('essais/eval_vect_avant.json', encoding='utf-8'))}
b = {x['f']: x for x in json.load(open('essais/eval_vect.json', encoding='utf-8'))}
n98 = lambda d: sum(1 for x in d.values() if (x.get('fiab') or 0) >= 0.98)  # noqa: E731
import sys  # noqa: E402

sys.path.insert(0, 'essais')
from jeux import jeu  # noqa: E402

print('≥ 98 % : avant', n98(a), 'après', n98(b))
for j in ('reglage', 'controle'):
    aj = {f: x for f, x in a.items() if jeu(f) == j}
    bj = {f: x for f, x in b.items() if jeu(f) == j}
    lis = lambda d: sum(1 for x in d.values() if x.get('fiab') is not None)  # noqa: E731
    print(f"  jeu {j:9s} : ≥ 98 % avant {n98(aj)} après {n98(bj)} ; lisibles avant {lis(aj)} après {lis(bj)} ; "
          f"reculs {sum(1 for f in bj if (bj[f].get('fiab') or 0) < (aj.get(f, {}).get('fiab') or 0) - 0.001)} "
          f"sur {len(bj)}")
for f in b:
    if jeu(f) == 'controle':
        continue  # le contrôle ne se regarde pas fichier par fichier
    x, y = a.get(f, {}), b[f]
    fa, fb = x.get('fiab') or 0, y.get('fiab') or 0
    if abs(fa - fb) > 0.001:
        print(f"{'+' if fb > fa else '-'} {fa:5.1%} -> {fb:5.1%}  {f[-60:]}")
    if y.get('paroles', 0) < x.get('paroles', 0):
        print(f"  paroles {x.get('paroles')} -> {y.get('paroles')}  {f[-60:]}")
    if 'erreur' in y:
        print('  ERREUR', y['erreur'], f[-60:])
