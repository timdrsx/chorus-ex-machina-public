"""Données d'entraînement par pages entières, première étape : pages abîmées et vérité de chaque portée, pour être
découpées ensuite par la chaîne de homr elle-même (entrainement/decoupe_homr.py).

Pourquoi : à l'usage, homr ramène la page à 1 920 px de large, lui applique un CLAHE, retrouve les lignes de chaque
portée, la redresse et la pose sur la toile du transformeur. Les portées de donnees.py, découpées à la résolution
d'origine et abîmées après la découpe, n'ont jamais vu ce chemin : le bruit et les blocs JPEG d'un scan à 150 dpi
arrivent agrandis et lissés. Ici, la page est abîmée en entier, puis découpée comme à l'usage.

Abîmages : la moitié des tirages suit exactement la recette des faux scans du banc (essais/banc_scans.faux_scan :
150/200/300 dpi, page de travers de ±0,8°, flou, contraste resserré, bruit σ 9, JPEG 60), l'autre moitié nos profils
(entrainement/degradations.py) appliqués à la page entière. Mêmes chants que donnees.py : réglage seulement, chants
des 30 premiers rangs du banc de réglage tenus à l'écart (validation), contrôle refusé.

Usage : python -X utf8 entrainement/donnees_pages.py [variantes] [travailleurs]
  sorties dans livraisons/01/donnees_homr : pages/*.png, tok/*.tokens, pages.jsonl (une ligne par page : image,
  dpi, jeu, unités à découper avec leurs cadres en pixels de la page et leur fichier de jetons).
"""
import hashlib
import io
import json
import sys
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageFilter

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import degradations as D  # noqa: E402
import donnees  # noqa: E402

SORTIE = donnees.RACINE / 'livraisons' / '01' / 'donnees_homr'
GRAINE = 2027
PART_BANC = 0.5
DPI_BANC = (150, 200, 300)


def faux_scan_banc(page, dpi, rng):
    """La recette de banc_scans.faux_scan, avec l'angle rendu pour suivre les cadres des portées."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    im = Image.frombytes('L', (pix.width, pix.height), pix.samples)
    ang = float(rng.uniform(-0.8, 0.8))
    im = im.rotate(ang, resample=Image.BICUBIC, fillcolor=255)
    im = im.filter(ImageFilter.GaussianBlur(0.5 + 0.4 * rng.random()))
    a = np.asarray(im).astype(np.float32)
    a = a * 0.92 + 12 + rng.normal(0, 9, a.shape)
    buf = io.BytesIO()
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(buf, 'JPEG', quality=60)
    return np.asarray(Image.open(buf).convert('L')), ang


def nos_profils(page, dpi, rng, profil, sp_px):
    """Nos abîmages, sur la page entière : effets de page, petite rotation, flou, bruit, JPEG."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    a = D.page(a, rng, profil, sp_px)
    ang = float(rng.uniform(-1.5, 1.5) if profil == 'telephone' else rng.uniform(-0.6, 0.6))
    h, w = a.shape
    # même sens que PIL.Image.rotate (angle positif : sens inverse des aiguilles d'une montre)
    M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1.0)
    a = cv2.warpAffine(a, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=float(np.median(a)))
    return D.finition(a, rng, profil), ang


def tourne_cadre(cadre, ang, w, h):
    """Cadre englobant d'un cadre tourné de ang degrés autour du centre de la page (sens de PIL.rotate)."""
    x0, y0, x1, y1 = cadre
    t = np.deg2rad(ang)
    cx, cy = w / 2, h / 2
    pts = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float64) - [cx, cy]
    # repère image (y vers le bas) : une rotation « inverse des aiguilles » de l'image
    rx = pts[:, 0] * np.cos(t) + pts[:, 1] * np.sin(t)
    ry = -pts[:, 0] * np.sin(t) + pts[:, 1] * np.cos(t)
    return [float(rx.min() + cx), float(ry.min() + cy), float(rx.max() + cx), float(ry.max() + cy)]


def un_pdf(f, variantes, jeu):
    r, systemes = donnees.lit_systemes(f)
    if r is None:
        return []
    cle = hashlib.md5(f.encode('utf-8')).hexdigest()[:10]
    rng0 = np.random.default_rng([GRAINE, int(cle, 16)])
    doc = pymupdf.open(f)
    par_page = {}
    for i, s in enumerate(systemes):
        par_page.setdefault(s['page'], []).append((i, s))
    lignes = []
    for pno, liste in par_page.items():
        unites = []
        for i, s in liste:
            for k in range(len(s['portees'])):
                unites.append((i, (k,), donnees.verite_portee(r, s, k), f's{i}_k{k}'))
                unites.append((i, (k, k + 1), donnees.verite_accolade(r, s, k), f's{i}_a{k}'))
        unites = [u for u in unites if u[2]]
        if not unites:
            continue
        toutes = [st for _, s in liste for st in s['portees']]
        for v in range(variantes):
            rng = np.random.default_rng(rng0.integers(1 << 62))
            banc = rng.random() < PART_BANC
            if banc:
                dpi, profil = int(rng.choice(DPI_BANC)), 'banc'
                a, ang = faux_scan_banc(doc[pno], dpi, rng)
            else:
                dpi = D.tire_dpi(rng)
                profil = str(rng.choice(D.PROFILS, p=D.POIDS_PROFILS))
                sp_px = float(np.median([st['sp'] for st in toutes])) * dpi / 72
                a, ang = nos_profils(doc[pno], dpi, rng, profil, sp_px)
            h, w = a.shape
            nom = f'{cle}_p{pno + 1}_v{v}'
            cv2.imencode('.png', a)[1].tofile(str(SORTIE / 'pages' / f'{nom}.png'))

            def cadre(st):
                return tourne_cadre([st['x0'] * dpi / 72, st['top'] * dpi / 72, st['x1'] * dpi / 72,
                                     st['bottom'] * dpi / 72], ang, w, h)
            sortie = []
            for i, ks, jetons, suffixe in unites:
                s = systemes[i]
                n = f'{nom}_{suffixe}'
                (SORTIE / 'tok' / f'{n}.tokens').write_text('\n'.join(jetons), encoding='utf-8', newline='\n')
                sortie.append({'nom': n, 'cadres': [cadre(s['portees'][k]) for k in ks], 'accolade': len(ks) == 2,
                               'jetons': str(SORTIE / 'tok' / f'{n}.tokens')})
            lignes.append({'page': str(SORTIE / 'pages' / f'{nom}.png'), 'f': f, 'jeu': jeu, 'dpi': dpi,
                           'profil': profil, 'portees': [cadre(st) for st in toutes], 'unites': sortie})
    return lignes


def _travail(f, variantes, jeu):
    try:
        return un_pdf(f, variantes, jeu)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return []


def main():
    variantes = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    travailleurs = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    for d in ('pages', 'tok'):
        (SORTIE / d).mkdir(parents=True, exist_ok=True)
    ent, val = donnees.partage()
    taches = [(f, variantes, 'entrainement') for f in ent] + [(f, max(1, variantes // 2), 'validation') for f in val]
    with open(SORTIE / 'pages.jsonl', 'w', encoding='utf-8') as fj, \
            ProcessPoolExecutor(travailleurs) as ex:
        futurs = {ex.submit(_travail, *t): t for t in taches}
        for k, fu in enumerate(as_completed(futurs)):
            for li in fu.result():
                fj.write(json.dumps(li, ensure_ascii=False) + '\n')
            fj.flush()
            print(f'{k + 1}/{len(taches)} {Path(futurs[fu][0]).stem[:40]}', flush=True)
    json.dump({'entrainement': ent, 'validation': val}, open(SORTIE / 'chants.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
