"""Fichiers sous 98 % d'un logiciel donné : fiabilité, nombre et type d'alertes, exemple de mesure."""
import json
import re
import sys
from collections import Counter

sys.path.insert(0, 'appli')
from moteur import vectoriel as V  # noqa: E402

sys.path.insert(0, 'essais')
from jeux import controle  # noqa: E402

genre = sys.argv[1]
res = json.load(open('essais/eval_vect.json', encoding='utf-8'))
for r in sorted((r for r in res if r['genre'] == genre and not controle(r['f']) and r.get('fiab') is not None and r['fiab'] < 0.98),
                key=lambda r: r['fiab']):
    m = V.lire_modele(r['f'])
    c = Counter()
    for a in m['alertes']:
        t = re.sub(r'x=\d+', 'x=…', a['texte'])
        t = re.sub(r'voix \d', 'voix', t)
        c[t] += 1
    ex = next((a for a in m['alertes'] if a.get('mesure')), None)
    print(f"{r['fiab']:4.0%} {len(m['mesures']):3d}m {r['f'][-48:]:48s} " + ' ; '.join(f'{n}× {t}' for t, n in c.most_common(3))
          + (f"  [ex. p{ex['page']} m{ex['mesure']} portée {ex['portee']}]" if ex else ''))
