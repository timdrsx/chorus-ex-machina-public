"""Apprend les chiffres de n-olet écrits en police de texte (Finale : Times gras italique ; Sibelius : Opus Text ;
MuseScore : Edwin italique…) sur les PDF du jeu de réglage lus à ≥ 98 % : dans un PDF tout en contours, le « 3 » d'un
triolet n'a plus de police qui le désigne, seul son dessin reste. apprend_formes.py les laisse de côté (ce sont des
caractères de texte). Ce script écrit leurs formes dans appli/moteur/formes_nolets.npz, à part de la grande
bibliothèque, avec la liste des formes « autre » de celle-ci presque identiques à l'une d'elles (le même chiffre
en texte), que formes.bibliotheque() retire au chargement.

Usage : python -X utf8 essais/apprend_nolets.py
"""
import json
import sys
from collections import Counter

import numpy as np
import pymupdf

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from jeux import controle  # noqa: E402
from moteur import formes as Fo, texte_pdf as T, vectoriel as V  # noqa: E402

ev = json.load(open('essais/eval_vect.json', encoding='utf-8'))
fichiers = [x['f'] for x in ev if (x.get('fiab') or 0) >= 0.98 and not controle(x['f'])]
base = Fo.Bibliotheque.charge()

nouvelles = []  # (code, forme)
for f in fichiers:
    d = pymupdf.open(f)
    for p in list(d)[:4]:
        st = T.portees_page(p)
        if not st:
            continue
        sp = float(np.median([s.sp for s in st]))
        gl = [g for g in V.glyphes_page(p, V.noms_glyphes(d, p)) if 0xE880 <= g.c <= 0xE889]
        if not gl:
            continue
        P = Fo.Page(p)
        for g in gl:
            r = P.glyphe_en(g.x, g.y)
            fo = P.forme(r[0], r[1], sp) if r else None
            if fo is not None and not any(c == g.c and abs(fo.l - x.l) < 0.15 and abs(fo.h - x.h) < 0.15
                                          and np.abs(fo.sig - x.sig).mean() < 0.02 for c, x in nouvelles):
                nouvelles.append((g.c, fo))
    print(f'{len(nouvelles):4d} formes  {f[-60:]}', flush=True)
print('chiffres de n-olet appris', Counter(hex(c) for c, _ in nouvelles))
nolets = Fo.Bibliotheque(np.array([c for c, _ in nouvelles], np.int32),
                         np.array([[fo.l, fo.h] for _, fo in nouvelles], np.float32),
                         np.array([[fo.dx, fo.dy] for _, fo in nouvelles], np.float32),
                         np.array([fo.sig for _, fo in nouvelles], np.float32))
# formes « autre » de la grande bibliothèque trop proches d'un chiffre de n-olet : retirées au chargement
# (même critère que Bibliotheque.sans_conflits, mais contre les seuls chiffres de n-olet)
retirees = []
for i in np.nonzero(base.codes == 0)[0]:
    dt = np.abs(np.log((base.tailles[i] + 0.1) / (nolets.tailles + 0.1))).max(axis=1)
    ok = dt < 0.25
    if ok.any() and (np.abs(nolets.flous[ok] - base.flous[i]).mean(axis=(1, 2)) < 0.05).any():
        retirees.append(i)
retirees = np.array(retirees, np.int32)
print('formes « autre » retirées (identiques à un chiffre de n-olet)', len(retirees))
np.savez_compressed(Fo.NOLETS, codes=nolets.codes, tailles=nolets.tailles, origines=nolets.origines, sigs=nolets.sigs,
                    retirees=retirees, taille_base=np.int32(len(base.codes)))
