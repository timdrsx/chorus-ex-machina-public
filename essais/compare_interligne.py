"""Ancienne (autocorrélation) contre nouvelle (plages verticales) mesure d'interligne sur tous les vrais scans :
quelles pages changent de traitement dans nettoyage.nettoie (agrandies ou réduites autrement)."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pymupdf

sys.path.insert(0, 'appli')
from moteur import nettoyage as N  # noqa: E402


def ancienne(gris):
    noir = (gris < 128).astype(np.float32)
    prof = noir.sum(1)
    prof = prof - prof.mean()
    ac = np.correlate(prof, prof, 'full')[len(prof) - 1:]
    ac[:6] = 0
    lo, hi = 6, min(80, len(ac) - 1)
    return int(np.argmax(ac[lo:hi]) + lo)


def facteur(il):
    return round(N.INTERLIGNE_VISEE / il, 2) if il and (il < 16 or il > 34) else 1.0


if __name__ == '__main__':
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    out = []
    for e in inv:
        if e['genre'].startswith('vectoriel'):
            continue
        try:
            doc = pymupdf.open(e['f'])
        except Exception:  # noqa: BLE001
            continue
        for i, pg in enumerate(doc, 1):
            if not N.est_scan(pg):
                continue
            g = N.rend_page(pg)
            # comme nettoyage.nettoie : la mesure se fait sur la page redressée
            ang = N.angle(g)
            if abs(ang) >= 0.1:
                h, w = g.shape
                M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1)
                g = cv2.warpAffine(g, M, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
            a, n = ancienne(g), N.interligne(g)
            out.append({'f': e['f'], 'page': i, 'ancienne': a, 'nouvelle': n, 'fa': facteur(a), 'fn': facteur(n)})
    json.dump(out, open('essais/compare_interligne.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    ch = [o for o in out if o['fa'] != o['fn']]
    print(len(out), 'pages de scans,', len(ch), 'changent de traitement,', len({o['f'] for o in ch}), 'fichiers')
