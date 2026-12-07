"""Construit la bibliothèque de formes (appli/moteur/formes_ref.npz) à partir des PDF du jeu de réglage lus à
≥ 98 % : chaque glyphe décodé par sa police donne une forme étiquetée par son code SMuFL ; tout autre caractère
(lettres, nuances, symboles non utilisés) donne une forme « autre » (code 0), pour savoir refuser.

Usage : python -X utf8 essais/apprend_formes.py [nb_fichiers]
"""
import json
import sys
from collections import Counter, defaultdict

import numpy as np
import pymupdf

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from jeux import controle  # noqa: E402
from moteur import formes as Fo, texte_pdf as T, vectoriel as V  # noqa: E402

ev = json.load(open('essais/eval_vect.json', encoding='utf-8'))
fichiers = [x['f'] for x in ev if (x.get('fiab') or 0) >= 0.98 and not controle(x['f'])]
if len(sys.argv) > 1:
    fichiers = fichiers[:int(sys.argv[1])]

echant = []  # (code, police, forme)
for f in fichiers:
    d = pymupdf.open(f)
    for p in list(d)[:4]:
        st = T.portees_page(p)
        if not st:
            continue
        sp = float(np.median([s.sp for s in st]))
        P = Fo.Page(p)
        gl = V.glyphes_page(p, V.noms_glyphes(d, p))
        votes = defaultdict(Counter)  # (glyphe, échelle) -> codes
        mats = {}
        for g in gl:
            if 0xE880 <= g.c <= 0xE889:
                continue  # chiffres de n-olet : police de texte
            r = P.glyphe_en(g.x, g.y)
            if r:
                cle = (r[0], round(r[1][0], 2), round(r[1][3], 2))
                votes[cle][g.c] += 1
                mats[cle] = (r[1], g.police)
        for t in p.get_texttrace():
            for c in t['chars']:
                r = P.glyphe_en(*c[2])
                if r:
                    cle = (r[0], round(r[1][0], 2), round(r[1][3], 2))
                    votes[cle][0] += 0  # présent, sans code tant qu'aucun glyphe décodé ne le revendique
                    mats.setdefault(cle, (r[1], t['font']))
        for cle, v in votes.items():
            code = max((c for c in v if c), key=lambda c: v[c], default=0)
            m, police = mats[cle]
            fo = P.forme(cle[0], m, sp)
            if fo is not None:
                echant.append((code, police.split('+')[-1], fo))
    print(f'{len(echant):6d} formes  {f[-60:]}', flush=True)

# dédoublonnage : formes presque identiques de même code
garde = []
par_code = defaultdict(list)
for code, police, fo in echant:
    if any(abs(fo.l - g.l) < 0.15 and abs(fo.h - g.h) < 0.15 and np.abs(fo.sig - g.sig).mean() < 0.02
           for g in par_code[code]):
        continue
    par_code[code].append(fo)
    garde.append((code, fo, police))
print('formes gardées', len(garde), Counter(c for c, _, _ in garde).most_common(12))
bib = Fo.Bibliotheque(np.array([c for c, _, _ in garde], np.int32),
                      np.array([[fo.l, fo.h] for _, fo, _ in garde], np.float32),
                      np.array([[fo.dx, fo.dy] for _, fo, _ in garde], np.float32),
                      np.array([fo.sig for _, fo, _ in garde], np.float32))
bib, gardees = bib.sans_conflits()
print('formes « autre » retirées (identiques à un symbole)', int((~gardees).sum()))
bib.enregistre()
# polices des formes (pour les essais « police inconnue » : retirer une famille et la reconnaître)
np.save('essais/formes_polices.npy', np.array([p for _, _, p in garde])[gardees])
