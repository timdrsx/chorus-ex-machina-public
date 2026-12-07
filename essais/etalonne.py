"""Étalonnage des polices musicales : pour chaque code de glyphe, taille (en interlignes), position dans la
portée, et ce qu'il y a autour (hampe au bout, à côté d'une tête…). Usage : etalonne.py police [fichiers…]"""
import json
import sys
from collections import defaultdict

import numpy as np
import pymupdf

sys.path.insert(0, 'appli')
from moteur import texte_pdf as T  # noqa: E402

police = sys.argv[1]
inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
fichiers = sys.argv[2:] or [x['f'] for x in inv if x.get('genre', '').startswith('vectoriel')][:400]
stats = defaultdict(lambda: {'n': 0, 'w': [], 'h': [], 'pos': [], 'tige': 0, 'f': set()})
for f in fichiers:
    try:
        d = pymupdf.open(f)
    except Exception:  # noqa: BLE001
        continue
    for pg in list(d)[:2]:
        tr = [t for t in pg.get_texttrace() if police.lower() in t['font'].lower()]
        if not tr:
            continue
        st = T.portees_page(pg)
        if not st:
            continue
        sp = np.median([s.sp for s in st])
        verts = []
        for dr in pg.get_drawings():
            for it in dr['items']:
                if it[0] == 'l' and abs(it[1].x - it[2].x) < 0.3 and abs(it[1].y - it[2].y) > 1.5 * sp:
                    verts.append((it[1].x, min(it[1].y, it[2].y), max(it[1].y, it[2].y)))
        for t in tr:
            for c in t['chars']:
                x0, y0, x1, y1 = c[3]
                ox, oy = c[2]
                k = c[0]
                s = stats[k]
                s['n'] += 1
                s['f'].add(f[-20:])
                s['w'].append((x1 - x0) / sp)
                s['h'].append((y1 - y0) / sp)
                p = min(st, key=lambda q: abs((q.top + q.bottom) / 2 - oy))
                s['pos'].append((p.bottom - oy) / (p.sp / 2))
                if any(abs(v[0] - x0) < 0.3 * sp or abs(v[0] - x1) < 0.3 * sp for v in verts
                       if v[1] - 0.5 * sp < oy < v[2] + 0.5 * sp):
                    s['tige'] += 1
for code, s in sorted(stats.items(), key=lambda kv: -kv[1]['n'])[:60]:
    ch = chr(code) if code < 0xE000 else ''
    try:
        mac = ch.encode('mac_roman')[0] if ch else None
    except Exception:  # noqa: BLE001
        mac = None
    print(f"{code:04X} {ch!r:6s} mac={str(hex(mac)) if mac is not None else '-':6s} n={s['n']:5d} "
          f"l={np.median(s['w']):.2f} pos={np.percentile(s['pos'], 10):5.1f}/{np.median(s['pos']):5.1f}/{np.percentile(s['pos'], 90):5.1f} "
          f"hampe={s['tige'] / s['n']:.0%}")
