"""Données d'entraînement par pages entières, seconde étape : chaque portée (ou paire de portées d'une accolade) des
pages de donnees_pages.py est découpée par la chaîne de homr, comme à l'usage : page ramenée à 1 920 px de large
(resize_image), CLAHE (color_adjust), lignes de la portée retrouvées dans son cadre (detect_staff_simple, le chemin
« positions des portées » de homr), deux portées réunies pour une accolade (Staff.merge), redressement et pose sur
la toile du transformeur (prepare_staff_image), les portées voisines bornant le cadre (StaffRegions).

Se lance avec l'environnement de homr (livraisons/01/venv_homr_main) et le paquet homr du modèle 465 :
  livraisons/01/venv_homr_main/Scripts/python.exe -X utf8 entrainement/decoupe_homr.py [travailleurs]
Sorties dans livraisons/01/donnees_homr : img/*.png, index_entrainement.txt, index_validation.txt (portées seules)
et index_*_accolades.txt (accolades), au format de homr (« image,jetons »). Reprenable : une image déjà faite est
gardée.
"""
import json
import sys
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

RACINE = Path(__file__).resolve().parent.parent
LIVRAISON = RACINE / 'livraisons' / '01'
sys.path.insert(0, str(LIVRAISON / 'homr-465'))
SORTIE = LIVRAISON / 'donnees_homr'
COUVERTURE = 0.9  # part de la largeur du cadre où homr doit retrouver la portée

from homr.autocrop import autocrop  # noqa: E402
from homr.bounding_boxes import BoundingBox  # noqa: E402
from homr.color_adjust import apply_clahe  # noqa: E402
from homr.debug import Debug  # noqa: E402
from homr.model import MultiStaff, Staff, StaffPoint  # noqa: E402
from homr.resize import resize_image  # noqa: E402
from homr.staff_parsing import prepare_staff_image  # noqa: E402
from homr.staff_position_save_load import detect_staff_simple, dummy_staff_from_rect  # noqa: E402
from homr.staff_regions import StaffRegions  # noqa: E402


def portee_homr(debug, image, cadre):
    """Portée de homr retrouvée dans un cadre (pixels de la page à 1 920 px), comme load_staff_positions."""
    x0, y0, x1, y1 = (int(round(v)) for v in cadre)
    boite = BoundingBox([x0, y0, x1, y1], np.array([]))
    zone = boite.increase_size_in_each_dimension(100, image.shape)
    staff = detect_staff_simple(debug, zone.blank_everything_outside_of_box(image), zone)
    if staff is None:
        staff = dummy_staff_from_rect(boite, image.shape)
    return staff


def accolade(haut, bas, tolerance=10):
    """Les deux portées d'une accolade réunies comme Staff.merge, qui n'apparie que des points de même abscisse
    (ceux d'une même détection chez homr) : ici les deux portées sont retrouvées chacune dans son cadre, leurs points
    ne tombent pas aux mêmes abscisses ; chaque point du haut prend le plus proche du bas (à moins de tolerance px)."""
    points = []
    for p in haut.grid:
        q = min(bas.grid, key=lambda q: abs(q.x - p.x))
        if abs(q.x - p.x) <= tolerance:
            points.append(StaffPoint(p.x, sorted(list(p.y) + list(q.y)), (p.angle + q.angle) / 2))
    if not points:
        return None
    staff = Staff(points)
    staff.symbols.extend(haut.symbols + bas.symbols)
    staff.is_grandstaff = True
    return staff


def une_page(ligne):
    """Images des unités d'une page ; renvoie [(jeu, accolade, image, jetons)] (déjà faites comprises)."""
    faites = [u for u in ligne['unites'] if (SORTIE / 'img' / f"{u['nom']}.png").exists()]
    if len(faites) == len(ligne['unites']):
        return [(ligne['jeu'], u['accolade'], str(SORTIE / 'img' / f"{u['nom']}.png"), u['jetons']) for u in faites]
    image = cv2.imread(ligne['page'])
    if image is None or autocrop(image).shape != image.shape:
        return []  # homr rognerait la page : les cadres ne tomberaient plus juste
    f = 1920 / image.shape[1]
    image = resize_image(image)
    gris = apply_clahe(image)
    debug = Debug(image, ligne['page'], False)
    cadres = [[v * f for v in c] for c in ligne['portees']]
    seules = [portee_homr(debug, image, c) for c in cadres]
    sortie = []
    for k, u in enumerate(ligne['unites']):
        img = SORTIE / 'img' / f"{u['nom']}.png"
        try:
            idx = [min(range(len(cadres)), key=lambda j: abs(cadres[j][1] - c[1] * f) + abs(cadres[j][3] - c[3] * f))
                   for c in u['cadres']]
            if any(seules[j] is None for j in idx):
                continue
            if u['accolade']:
                staff = accolade(seules[idx[0]], seules[idx[1]])
                if staff is None:
                    continue
                autres = [MultiStaff([s], []) for j, s in enumerate(seules) if j not in idx and s is not None]
                regions = StaffRegions(autres + [MultiStaff([staff], [])])
            else:
                staff = seules[idx[0]]
                regions = StaffRegions([MultiStaff([s], []) for s in seules if s is not None])
            # portée retrouvée sur toute sa largeur, sinon l'image coupée ne correspondrait plus à la vérité
            largeur = min(cadres[j][2] - cadres[j][0] for j in idx)
            if staff.max_x - staff.min_x < COUVERTURE * largeur:
                continue
            toile, _ = prepare_staff_image(debug, k, staff, gris, regions)
            cv2.imencode('.png', toile)[1].tofile(str(img))
            sortie.append((ligne['jeu'], u['accolade'], str(img), u['jetons']))
        except Exception:  # noqa: BLE001 - une portée que homr ne sait pas redresser : sans elle
            traceback.print_exc()
    return sortie


def _travail(ligne):
    try:
        return une_page(ligne)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return []


def main():
    travailleurs = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    (SORTIE / 'img').mkdir(parents=True, exist_ok=True)
    lignes = [json.loads(li) for li in (SORTIE / 'pages.jsonl').read_text(encoding='utf-8').splitlines()]
    index = {}
    with ProcessPoolExecutor(travailleurs) as ex:
        for k, res in enumerate(ex.map(_travail, lignes, chunksize=4)):
            for jeu, accolade, img, jetons in res:
                index.setdefault((jeu, accolade), []).append(f'{img},{jetons}')
            if k % 50 == 0:
                print(f'{k + 1}/{len(lignes)} pages', flush=True)
    for (jeu, accolade), li in index.items():
        nom = f"index_{jeu}{'_accolades' if accolade else ''}.txt"
        (SORTIE / nom).write_text('\n'.join(sorted(li)) + '\n', encoding='utf-8')
        print(nom, len(li), flush=True)


if __name__ == '__main__':
    main()
