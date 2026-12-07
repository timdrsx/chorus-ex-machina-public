"""Objets lus (têtes groupées, durées, hampes) d'une portée d'une page, entre deux abscisses.

Usage : python -X utf8 essais/debug_mesure.py fichier.pdf page(1..) portée(0..) x0 x1
"""
import sys

import numpy as np
import pymupdf

sys.path.insert(0, 'appli')
from moteur import texte_pdf as T, vectoriel as V  # noqa: E402

f, pno, k, x0, x1 = sys.argv[1], int(sys.argv[2]) - 1, int(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5])
sys.path.insert(0, 'essais')
from jeux import controle  # noqa: E402

if controle(f) and '--controle' not in sys.argv:
    sys.exit('fichier du jeu de contrôle : on ne le diagnostique pas (ajouter --controle pour forcer)')
d = pymupdf.open(f)
p = d[pno]
st = T.portees_page(p)
sp = float(np.median([s.sp for s in st]))
gl = V.glyphes_page(p, V.noms_glyphes(d, p))
verts, polys, courbes = V.traits_page(p, sp)
hampes = [v for v in verts if 0.8 * sp < v[2] - v[1] < 9 * sp]
s0 = st[k]
mid = lambda s: (s.top + s.bottom) / 2  # noqa: E731
mine = [g for g in gl if min(range(len(st)), key=lambda i: abs(g.y - mid(st[i]))) == k]
tt = np.median([g.taille for g in gl if g.c in V.TETES])
print(f'interligne {sp:.2f}  portée {k} : haut {s0.top:.1f} bas {s0.bottom:.1f}')
objs = V._objets(s0, mine, hampes, polys, mine, tt, lambda m: print('   alerte', m))
for o in sorted(objs, key=lambda o: o['segx']):
    if x0 < o['segx'] < x1:
        print(o['kind'], f"x={o['segx']:.1f}", 'durée', o['dur'], 'hampe en haut' if o['up'] else 'hampe en bas' if o['up'] is False else '-',
              [round(y, 1) for y in o['ys']], 'points' if o.get('points') else '', 'n-olet' if o.get('nolet') else '')
print('glyphes :', ' '.join(f'{g.c:04X}@{g.x:.0f},{g.y:.0f}' for g in sorted(mine, key=lambda g: g.x) if x0 < g.x < x1))
print('ligatures :', [(round(min(q.x for q in pts)), round(max(q.x for q in pts)), round(min(q.y for q in pts), 1),
                       round(max(q.y for q in pts), 1)) for pts in polys if x0 < min(q.x for q in pts) < x1
                      and s0.top - 6 * sp < min(q.y for q in pts) < s0.bottom + 6 * sp])
