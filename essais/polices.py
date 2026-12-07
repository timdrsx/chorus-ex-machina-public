"""Inventaire des polices musicales des PDF numériques de la base : nom, type, codes utilisés."""
import json
import sys
from collections import Counter, defaultdict

import pymupdf

sys.path.insert(0, 'appli')
from moteur.texte_pdf import POLICES_MUSIQUE  # noqa: E402

inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
par_police = defaultdict(Counter)
fichiers = defaultdict(set)
types = {}
for x in inv:
    if not x.get('genre', '').startswith('vectoriel'):
        continue
    try:
        d = pymupdf.open(x['f'])
    except Exception:  # noqa: BLE001
        continue
    for pg in list(d)[:2]:
        for f in pg.get_fonts():
            types[f[3].split('+')[-1]] = f[2]
        for t in pg.get_texttrace():
            nom = t['font'].split('+')[-1]
            if any(m in nom.lower() for m in POLICES_MUSIQUE) or t.get('type') == 3:
                for c in t['chars']:
                    par_police[nom][c[0]] += 1
                fichiers[nom].add(x['genre'])
for nom, c in sorted(par_police.items(), key=lambda kv: -sum(kv[1].values())):
    print(f'{nom:28s} {types.get(nom, "?"):8s} {sum(c.values()):7d} car. {len(c):3d} codes  {sorted(fichiers[nom])}')
    print('     ', ' '.join(f'{k:04X}:{v}' for k, v in c.most_common(28)))
