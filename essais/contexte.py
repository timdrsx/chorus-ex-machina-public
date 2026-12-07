"""Voisinage de quelques codes de glyphes (police donnée) : ce qui est autour, en interlignes."""
import json
import sys

import numpy as np
import pymupdf

sys.path.insert(0, 'appli')
from moteur import texte_pdf as T  # noqa: E402

police, codes = sys.argv[1], [int(c, 16) for c in sys.argv[2].split(',')]
inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
vus = {c: 0 for c in codes}
for x in inv:
    if not x.get('genre', '').startswith('vectoriel'):
        continue
    d = pymupdf.open(x['f'])
    pg = d[0]
    gl = [(c[0], c[2][0], c[2][1]) for t in pg.get_texttrace() if police.lower() in t['font'].lower() for c in t['chars']]
    if not gl:
        continue
    st = T.portees_page(pg)
    if not st:
        continue
    sp = np.median([s.sp for s in st])
    for code, gx, gy in gl:
        if code in vus and vus[code] < 4:
            vus[code] += 1
            pres = sorted(((c, (ox - gx) / sp, (oy - gy) / sp) for c, ox, oy in gl if abs(ox - gx) < 2.5 * sp
                           and abs(oy - gy) < 4 * sp and not (ox == gx and oy == gy)), key=lambda v: abs(v[1]))[:6]
            print(f'{code:04X} {chr(code)!r} {x["f"][-35:]:35s}', ' '.join(f'{chr(c)!r}{dx:+.1f},{dy:+.1f}' for c, dx, dy in pres))
    if all(v >= 4 for v in vus.values()):
        break
