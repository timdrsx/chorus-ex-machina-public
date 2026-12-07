"""Image d'une mesure (toutes portées du système) + objets lus dans chaque portée.

Usage : python -X utf8 essais/voir_mesure.py fichier.pdf numéro_de_mesure image.png
"""
import sys

import numpy as np
import pymupdf

sys.path.insert(0, 'appli')
from moteur import texte_pdf as T, vectoriel as V  # noqa: E402

f, n, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
sys.path.insert(0, 'essais')
from jeux import controle  # noqa: E402

if controle(f) and '--controle' not in sys.argv:
    sys.exit('fichier du jeu de contrôle : on ne le diagnostique pas (ajouter --controle pour forcer)')
r = V.lit(f)
m = next(x for x in r['mesures'] if x['n'] == n)
d = pymupdf.open(f)
p = d[m['page'] - 1]
st = T.portees_page(p)
sp = float(np.median([s.sp for s in st]))
sys_st = [s for s in st if s.top >= m['ytop'] - 1]
x0, x1 = m['x']
# système : portées jusqu'au prochain grand écart
verts, polys, courbes = V.traits_page(p, sp)
groupes = V.systemes_page(st, verts)
g = next(g for g in groupes if abs(st[g[0]].top - m['ytop']) < 1)
sst = [st[i] for i in g]
p.get_pixmap(dpi=200, clip=pymupdf.Rect(x0 - 5, sst[0].top - 6 * sp, x1 + 5, sst[-1].bottom + 6 * sp)).save(out)
gl = V.glyphes_page(p, V.noms_glyphes(d, p))
hampes = [v for v in verts if 0.8 * sp < v[2] - v[1] < 9 * sp]
tt = np.median([g.taille for g in gl if g.c in V.TETES])
print(f"mesure {n} : chiffrage {m['ts']}, durée {m['duree']}, x {x0:.0f}-{x1:.0f}, interligne {sp:.2f}")
for k, s in enumerate(sst):
    mid = (s.top + s.bottom) / 2
    mine = [g for g in gl if min(range(len(sst)), key=lambda i: abs(g.y - (sst[i].top + sst[i].bottom) / 2)) == k
            and sst[0].top - 7 * sp < g.y < sst[-1].bottom + 7 * sp]
    objs = V._objets(s, mine, hampes, polys, mine, tt, lambda m_: None)
    print(f'  portée {k} :', ' '.join(f"{o['kind']}{'↑' if o['up'] else '↓' if o['up'] is False else ''}{o['dur']}"
                                     f"{'·' if o.get('points') else ''}{'³' if o.get('nolet') else ''}@{o['segx']:.0f}"
                                     for o in sorted(objs, key=lambda o: o['segx']) if x0 < o['segx'] < x1))
for a in r['alertes']:
    if a.get('mesure') == str(n):
        print('  !', a['texte'], 'portée', a['portee'])
