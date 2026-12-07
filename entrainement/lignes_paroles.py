"""Données d'entraînement du lecteur de lignes de paroles : lignes de texte découpées dans de faux scans de nos PDF
numériques, avec leur texte exact (texte du PDF).

Source : les PDF numériques du jeu de **réglage** (essais/eval_vect.json) ; le contrôle n'y entre jamais (vérifié par
programme). Les chants du banc de faux scans (essais/banc_scans.json) sont tenus à l'écart de l'entraînement : leurs
lignes servent à la validation, et la mesure des paroles sur ce banc reste honnête.

Chaque page est rendue plusieurs fois, chacune à une résolution et avec un profil d'abîmage tirés au sort
(entrainement/degradations.py, ceux du chantier 01, différents de ceux du banc), remise à 300 dpi comme le fait
l'appli (nettoyage.rend_page), puis mise dans l'une des deux formes que voit le lecteur : page grise au fond égalisé
(ocr_paroles.page_grise) ou page binarisée d'Audiveris (nettoyage.nettoie). Chaque ligne de texte (syllabes du PDF de
même ligne de base, texte_pdf.syllabes_page) est découpée avec du jeu sur les bords, comme l'appli découpe une ligne
de paroles autour des boîtes des syllabes d'Audiveris. Texte : syllabes liées par « - », mots séparés par une espace.

Usage : python -X utf8 entrainement/lignes_paroles.py [variantes] [travailleurs]
  sorties dans livraisons/05/lignes : img/*.png, entrainement.tsv et validation.tsv (« image<TAB>texte »).
"""
import hashlib
import json
import os
import sys
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path, PureWindowsPath

import cv2
import numpy as np
import pymupdf

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(RACINE / 'essais'))
sys.path.insert(0, str(ICI))
import degradations as D  # noqa: E402
import jeux  # noqa: E402
from moteur import nettoyage, ocr_paroles, texte_pdf  # noqa: E402

for _var in ('TMP', 'TEMP'):  # rien sur le disque C
    os.environ[_var] = str(next((p for p in RACINE.parents if p.name == 'Chorus ex machina'), RACINE.parent) / 'tmp')
SORTIE = RACINE / 'livraisons' / '05' / 'lignes'
GRAINE = 2605
REMPLACE = str.maketrans({'’': "'", '‘': "'", 'ﬁ': 'fi', 'ﬂ': 'fl', '–': '-', '—': '-', ' ': ' '})


def chant(f):
    return str(PureWindowsPath(f).parent)


def partage():
    """(entraînement, validation) : PDF numériques du réglage ; la validation est faite des chants du banc de faux
    scans. Refuse tout PDF du contrôle."""
    ev = json.load(open(RACINE / 'essais' / 'eval_vect.json', encoding='utf-8'))
    tous = sorted(e['f'] for e in ev if e['jeu'] == 'reglage')
    banc = {chant(r['f']) for r in json.load(open(RACINE / 'essais' / 'banc_scans.json', encoding='utf-8'))}
    fuite = [f for f in tous if jeux.controle(f)]
    if fuite:
        raise SystemExit(f'PDF du contrôle dans les données : {fuite}')
    return [f for f in tous if chant(f) not in banc], [f for f in tous if chant(f) in banc]


def lignes_page(page):
    """Lignes de texte d'une page : [(texte, x0, x1, ligne de base, taille)] en points PDF."""
    syl = [s for s in texte_pdf.syllabes_page(page) if s['t'].strip()]
    syl.sort(key=lambda s: (round(s['y']), s['x0']))
    groupes = []
    for s in sorted(syl, key=lambda s: s['y']):
        g = next((g for g in groupes if abs(g[0]['y'] - s['y']) < 0.3 * s['taille']
                  and abs(g[0]['taille'] - s['taille']) < 0.25 * s['taille']), None)
        if g is None:
            groupes.append([s])
        else:
            g.append(s)
    out = []
    for g in groupes:
        g.sort(key=lambda s: s['x0'])
        # deux syllabes très éloignées (autre colonne, autre portée du même système) : lignes distinctes
        morceaux, cur = [], [g[0]]
        for a, b in zip(g, g[1:]):
            if b['x0'] - (2 * a['x'] - a['x0']) > 12 * a['taille']:
                morceaux.append(cur)
                cur = []
            cur.append(b)
        morceaux.append(cur)
        for m in morceaux:
            texte = ''
            for a in m:
                t = a['t'].translate(REMPLACE)
                texte += t + ('-' if a['lie'] and a is not m[-1] else ' ')
            texte = ' '.join(texte.split())
            if len(texte) >= 2 and sum(c.isalpha() for c in texte) >= 2:
                out.append((texte, m[0]['x0'], 2 * m[-1]['x'] - m[-1]['x0'], m[0]['y'], m[0]['taille']))
    return out


def forme_page(page, rng):
    """Faux scan de la page, remis à 300 dpi, sous l'une des deux formes que voit le lecteur. Renvoie (image,
    échelle en pixels par point PDF)."""
    dpi = D.tire_dpi(rng)
    profil = rng.choice(D.PROFILS, p=D.POIDS_PROFILS)
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).astype(np.float32)
    sp = 7 * dpi / 72  # interligne typique d'une portée (7 points)
    a = D.finition(D.page(a, rng, profil, sp), rng, profil)
    # le scan arrive dans l'appli en PDF à sa résolution, que nettoyage.rend_page rend à 300 dpi
    a = cv2.resize(a, None, fx=300 / dpi, fy=300 / dpi, interpolation=cv2.INTER_CUBIC)
    im = ocr_paroles.page_grise(a) if rng.random() < 0.5 else nettoyage.nettoie(a)[0]
    return im, (im.shape[1] / a.shape[1]) * 300 / 72


def un_pdf(f, variantes, graine, val):
    doc = pymupdf.open(f)
    rng = np.random.default_rng(graine)
    out = []
    for pno, page in enumerate(doc):
        try:
            lignes = lignes_page(page)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            continue
        if not lignes:
            continue
        for v in range(variantes):
            im, z = forme_page(page, rng)
            H, W = im.shape
            for k, (texte, x0, x1, y, taille) in enumerate(lignes):
                h = taille * z
                # comme ocr_paroles.boites_lignes : 0,5 hauteur de part et d'autre, 0,25 au-dessus et au-dessous des
                # lettres, avec du jeu (les boîtes d'Audiveris ne tombent pas pile)
                g = x0 * z - h * rng.uniform(0.2, 0.8)
                d = x1 * z + h * rng.uniform(0.2, 0.8)
                hau = y * z - h * rng.uniform(0.85, 1.15)
                bas = y * z + h * rng.uniform(0.2, 0.5)
                g, d, hau, bas = max(0, int(g)), min(W, int(d)), max(0, int(hau)), min(H, int(bas))
                if d - g < 8 or bas - hau < 8:
                    continue
                crop = im[hau:bas, g:d]
                if rng.random() < 0.3:
                    crop = D.geometrie(crop.astype(np.float32), rng, 'scan', h).clip(0, 255).astype(np.uint8)
                nom = hashlib.md5(f'{f}|{pno}|{v}|{k}'.encode()).hexdigest()[:16] + '.png'
                cv2.imencode('.png', crop)[1].tofile(str(SORTIE / 'img' / nom))
                out.append((nom, texte, val))
    return out


if __name__ == '__main__':
    variantes = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    travailleurs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    (SORTIE / 'img').mkdir(parents=True, exist_ok=True)
    ent, val = partage()
    taches = [(f, variantes if f in ent else 1, GRAINE + i, f in val) for i, f in enumerate(ent + val)]
    lignes = []
    with ProcessPoolExecutor(travailleurs) as ex:
        futs = {ex.submit(un_pdf, *t): t[0] for t in taches}
        for i, fu in enumerate(as_completed(futs)):
            try:
                lignes += fu.result()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            if i % 20 == 0:
                print(f'{i + 1}/{len(taches)} PDF, {len(lignes)} lignes', flush=True)
    for nom, est_val in (('entrainement.tsv', False), ('validation.tsv', True)):
        with open(SORTIE / nom, 'w', encoding='utf-8') as fh:
            for img, texte, v in sorted(lignes):
                if v == est_val:
                    fh.write(f'{img}\t{texte}\n')
    print(f"{len(ent)} PDF d'entraînement, {len(val)} de validation : {len(lignes)} lignes -> {SORTIE}")
