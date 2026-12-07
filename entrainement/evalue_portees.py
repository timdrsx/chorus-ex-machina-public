"""Lecture autorégressive (comme homr à l'usage) des portées de validation, découpées comme dans nos données, et
distance d'édition à la vérité : sépare ce que l'affinage apprend sur nos portées de ce que perd la chaîne complète
de homr (découpe des portées, segmentation).

Symbole comparé : rythme, hauteur, altération, position (sans liaisons ni articulations, absentes de nos vérités).
Taux d'erreur = distance d'édition / longueur de la vérité, sur N portées des chants tenus à l'écart (jamais du
contrôle), sans les abîmages aléatoires de homr.

Usage : .venv-gpu/Scripts/python.exe -X utf8 entrainement/evalue_portees.py N poids1.pth [poids2.pth ...]
        [--accolades] [--homr]   (« 465 » = poids d'origine ; --accolades : paires de portées lues ensemble ;
        --homr : portées passées par le prétraitement de homr, page ramenée à 1 920 px de large et CLAHE)
"""
import random
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import affine  # noqa: E402


def cle(s):
    return f'{s.rhythm} {s.pitch} {s.lift} {s.position}'


def distance(a, b):
    prec = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cour = [i]
        for j, y in enumerate(b, 1):
            cour.append(min(prec[j] + 1, cour[j - 1] + 1, prec[j - 1] + (x != y)))
        prec = cour
    return prec[-1]


def pretraite_homr(img, dpi):
    """Ce que homr fait à la page avant de découper les portées (main.load_and_preprocess_predictions) : largeur
    ramenée à 1 920 px (resize.py), puis CLAHE (color_adjust.py, 8 × 8 tuiles sur la page). Page A4 supposée."""
    import cv2
    gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    f = 1920 / (8.27 * dpi)
    gris = cv2.resize(gris, (max(1, round(gris.shape[1] * f)), max(1, round(gris.shape[0] * f))),
                      interpolation=cv2.INTER_CUBIC)
    tuile = 1920 / 8  # tuiles de la page (hauteur A4 / 8 ≈ largeur / 8 × 1,41)
    grille = (max(1, round(gris.shape[1] / tuile)), max(1, round(gris.shape[0] / (tuile * 1.414))))
    return cv2.createCLAHE(clipLimit=1.0, tileGridSize=grille).apply(gris)


def portees(n):
    from homr.staff_parsing import add_image_into_tr_omr_canvas
    from training.transformer.image_utils import ndarray_to_tensor, pad_to_3_dims, prepare_for_tensor, \
        read_image_to_ndarray
    from training.transformer.training_vocabulary import read_tokens
    index = 'index_validation_accolades.txt' if '--accolades' in sys.argv else 'index_validation.txt'
    lignes = (affine.DONNEES / index).read_text(encoding='utf-8').splitlines()
    random.Random(1).shuffle(lignes)
    dpi = {}
    if '--homr' in sys.argv:
        import json
        for nom in ('meta.jsonl', 'meta_accolades.jsonl'):
            for li in (affine.DONNEES / nom).read_text(encoding='utf-8').splitlines():
                m = json.loads(li)
                dpi[m['nom']] = m['dpi']
    for ligne in lignes[:n]:
        image, jetons = ligne.split(',')
        img = read_image_to_ndarray(image)
        if dpi:
            img = pretraite_homr(img, dpi[Path(image).stem])
        img = add_image_into_tr_omr_canvas(img)
        x = pad_to_3_dims(ndarray_to_tensor(prepare_for_tensor(img)))
        yield x[None], [cle(s) for s in read_tokens(jetons) if s.rhythm != 'chord']


def main():
    n = int(sys.argv[1])
    lots = list(portees(n))
    for poids in [a for a in sys.argv[2:] if not a.startswith('--')]:
        m, _ = affine.charge(torch.device('cpu'))
        if poids != '465':
            m.load_state_dict(torch.load(poids, map_location='cpu', weights_only=False), strict=False)
        m.eval()
        err = tot = 0
        for x, verite in lots:
            lu = [cle(s) for s in m.generate(x) if s.rhythm != 'chord']
            err += distance(lu, verite)
            tot += len(verite)
        print(f'{poids}: {err / tot:.2%} d\'erreurs de symboles ({tot} symboles, {len(lots)} portées)', flush=True)


if __name__ == '__main__':
    main()
