"""Lecteur de lignes de paroles : petit réseau convolutif entraîné avec la perte CTC sur les lignes de
entrainement/lignes_paroles.py (faux scans des PDF du réglage, texte exact).

Réseau : image de la ligne ramenée à 32 pixels de haut, convolutions 2D (la hauteur est réduite à 1, la largeur
divisée par 4), puis convolutions 1D dilatées le long de la ligne (contexte de quelques lettres), et une sortie par
colonne (lettres de ALPHABET + « blanc » du CTC). Tout est convolutif : export ONNX simple, rapide dans le navigateur.
La position de chaque lettre lue (colonne où elle sort) sert à la rendre à la syllabe d'Audiveris qui la couvre.

Usage (.venv-gpu) :
  python -X utf8 entrainement/ocr_crnn.py entraine [époques] [--cpu] [--reprise]
  python -X utf8 entrainement/ocr_crnn.py exporte          -> livraisons/05/ocr_paroles.onnx
  python -X utf8 entrainement/ocr_crnn.py evalue [modele.pt]   (validation : erreur par lettre, lignes justes)
"""
import json
import math
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
DONNEES = RACINE / 'livraisons' / '05' / 'lignes'
SORTIE = RACINE / 'livraisons' / '05'
HAUT = 32
PAS = 4  # colonnes d'image par sortie
ALPHABET = (" -'.,;:!?\"()«»0123456789"
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "àâäæçéèêëîïôöœùûüÿñáíóúÀÂÄÆÇÉÈÊËÎÏÔÖŒÙÛÜŸÑÁÍÓÚß")
INDICE = {c: i + 1 for i, c in enumerate(ALPHABET)}  # 0 = blanc du CTC


def encode(texte):
    return [INDICE[c] for c in texte if c in INDICE]


def _redimensionne(im, l, haut):
    """cv2.resize (aire si on réduit) ; à défaut de cv2 (Python ARM64 natif sans roue OpenCV), PIL."""
    try:
        import cv2
    except ImportError:
        from PIL import Image
        g = Image.fromarray(im)
        return np.asarray(g.resize((l, haut), Image.Resampling.BOX if im.shape[0] > haut else Image.Resampling.BILINEAR))
    return cv2.resize(im, (l, haut), interpolation=cv2.INTER_AREA if im.shape[0] > haut else cv2.INTER_LINEAR)


def _lit_gris(chemin):
    try:
        import cv2
    except ImportError:
        from PIL import Image
        return np.asarray(Image.open(chemin).convert('L'))
    return cv2.imdecode(np.fromfile(str(chemin), np.uint8), cv2.IMREAD_GRAYSCALE)


def prepare(im, haut=HAUT):
    """Image en gris (numpy uint8) -> float32 [haut, largeur] entre 0 (blanc) et 1 (encre)."""
    h, w = im.shape
    l = max(PAS * 2, int(round(w * haut / h)))
    a = _redimensionne(im, l, haut)
    return 1.0 - a.astype(np.float32) / 255.0


def modele():
    import torch.nn as nn

    def bloc(i, o, pool):
        return [nn.Conv2d(i, o, 3, padding=1), nn.BatchNorm2d(o), nn.ReLU(inplace=True)] + \
            ([nn.MaxPool2d(pool)] if pool else [])

    class Lecteur(nn.Module):
        def __init__(self):
            super().__init__()
            self.cnn = nn.Sequential(*bloc(1, 24, (2, 2)), *bloc(24, 48, (2, 2)), *bloc(48, 96, None),
                                     *bloc(96, 96, (2, 1)), *bloc(96, 160, None), *bloc(160, 192, (4, 1)))
            couches = []
            for d in (1, 2, 4, 1):
                couches += [nn.Conv1d(192, 192, 3, padding=d, dilation=d), nn.BatchNorm1d(192), nn.ReLU(inplace=True)]
            self.seq = nn.Sequential(*couches)
            self.sortie = nn.Conv1d(192, len(ALPHABET) + 1, 1)

        def forward(self, x):  # x : [N, 1, 32, L] -> log-probabilités [N, C, L/4]
            f = self.cnn(x).squeeze(2)
            f = f + self.seq(f)
            return self.sortie(f).log_softmax(1)
    return Lecteur()


def charge_tsv(nom):
    out = []
    for ligne in open(DONNEES / nom, encoding='utf-8'):
        img, _, texte = ligne.rstrip('\n').partition('\t')
        if encode(texte):
            out.append((img, texte))
    return out


def lot(exemples, rng=None):
    """Images empilées (complétées de blanc à droite), cibles concaténées, longueurs."""
    ims = []
    for img, texte in exemples:
        a = prepare(_lit_gris(DONNEES / 'img' / img))
        if rng is not None:
            # un peu de variété : contraste, épaisseur apparente
            a = np.clip(a * rng.uniform(0.7, 1.2) + rng.uniform(-0.05, 0.05), 0, 1)
        ims.append(a)
    # largeurs arrondies à 128 colonnes : peu de formes différentes, DirectML ne recompile pas à chaque lot
    L = max(a.shape[1] for a in ims)
    L += (-L) % 128
    x = np.zeros((len(ims), 1, HAUT, L), np.float32)
    for i, a in enumerate(ims):
        x[i, 0, :, :a.shape[1]] = a
    cibles = [encode(t) for _, t in exemples]
    return x, cibles, [a.shape[1] // PAS for a in ims]


def decode(logp, longueur=None):
    """Décodage glouton : [(lettre, colonne de sortie)] (la colonne du milieu de chaque lettre sortie)."""
    best = logp.argmax(0)[:longueur] if longueur else logp.argmax(0)
    out, prec, debut = [], 0, 0
    for t, k in enumerate(list(best) + [0]):
        if k != prec:
            if prec:
                out.append((ALPHABET[prec - 1], (debut + t - 1) / 2))
            debut = t
        prec = k
    return out


def distance(a, b):
    d = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, cb in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (ca != cb))
    return d[-1]


def evalue(net, val, appareil, n=2000):
    import torch
    net.eval()
    err = tot = justes = 0
    ex = sorted(val[:n], key=lambda e: len(e[1]))
    with torch.no_grad():
        for i in range(0, len(ex), 32):
            x, cibles, longs = lot(ex[i:i + 32])
            logp = net(torch.from_numpy(x).to(appareil)).cpu().numpy()
            for k, (img, texte) in enumerate(ex[i:i + 32]):
                lu = ''.join(c for c, _ in decode(logp[k], longs[k]))
                vrai = ''.join(c for c in texte if c in INDICE)
                err += distance(lu, vrai)
                tot += len(vrai)
                justes += lu == vrai
    net.train()
    return err / max(1, tot), justes / max(1, len(ex))


def d_avance(fils, f, n, avance=8):
    """f(0), f(1)... calculés dans des fils avec au plus « avance » résultats d'avance (mémoire bornée) ; cv2
    rend la main pendant le décodage des images."""
    from collections import deque
    file = deque(fils.submit(f, k) for k in range(min(avance, n)))
    for k in range(avance, n + avance):
        r = file.popleft().result()
        if k < n:
            file.append(fils.submit(f, k))
        yield r


def pas_lot(net, opt, ctc, appareil, x, cibles, longs, pas, pas_total, cumul):
    """Un pas d'apprentissage (taux en cosinus) ; renvoie la perte cumulée."""
    import torch
    for gr in opt.param_groups:
        gr['lr'] = 1e-3 * 0.5 * (1 + math.cos(math.pi * pas / pas_total))
    logp = net(torch.from_numpy(x).to(appareil))
    # la perte CTC se calcule sur le processeur (pas de CTC sous DirectML)
    lp = logp.cpu().permute(2, 0, 1)
    cib = torch.tensor([c for cs in cibles for c in cs], dtype=torch.long)
    perte = ctc(lp, cib, torch.tensor(longs, dtype=torch.long), torch.tensor([len(c) for c in cibles]))
    opt.zero_grad()
    perte.backward()
    torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
    opt.step()
    return cumul + float(perte)


def entraine(epoques, cpu=False, reprise=False):
    import torch
    appareil = torch.device('cpu')
    if not cpu:
        import torch_directml
        appareil = torch_directml.device()
    import os
    torch.set_num_threads(int(os.environ.get('CHORUS_FILS', 4)))
    ent, val = charge_tsv('entrainement.tsv'), charge_tsv('validation.tsv')
    print(f'{len(ent)} lignes d\'entraînement, {len(val)} de validation', flush=True)
    net = modele().to(appareil)
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
    point = SORTIE / 'ocr_crnn.pt'
    debut = 0
    if reprise and point.exists():
        etat = torch.load(point, map_location='cpu', weights_only=False)
        net.load_state_dict(etat['poids'])
        opt.load_state_dict(etat['opt'])
        debut = etat['epoque'] + 1
    ctc = torch.nn.CTCLoss(blank=0, zero_infinity=True)
    rng = np.random.default_rng(0)
    taille = 24
    pas_total = epoques * math.ceil(len(ent) / taille)
    meilleur = 9.0
    for ep in range(debut, epoques):
        random.Random(ep).shuffle(ent)
        # lots de lignes de longueurs voisines (moins de blanc à calculer)
        groupes = [ent[i:i + taille * 50] for i in range(0, len(ent), taille * 50)]
        lots = []
        for g in groupes:
            g = sorted(g, key=lambda e: len(e[1]))
            lots += [g[i:i + taille] for i in range(0, len(g), taille)]
        random.Random(ep + 1000).shuffle(lots)
        t0, cumul = time.time(), 0.0
        graines = rng.integers(0, 1 << 30, len(lots))
        with ThreadPoolExecutor(4) as fils:
            prets = d_avance(fils, lambda k: lot(lots[k], np.random.default_rng(graines[k])), len(lots))
            for b, (x, cibles, longs) in enumerate(prets):
                cumul = pas_lot(net, opt, ctc, appareil, x, cibles, longs, ep * len(lots) + b, pas_total, cumul)
                if b % 200 == 199:
                    print(f'époque {ep} lot {b + 1}/{len(lots)} perte {cumul / 200:.3f} '
                          f'{(time.time() - t0) / (b + 1):.2f} s/lot', flush=True)
                    cumul = 0.0
        cer, lj = evalue(net, val, appareil)
        print(f'== époque {ep} : validation {cer:.2%} d\'erreurs par lettre, {lj:.1%} de lignes justes '
              f'({time.time() - t0:.0f} s)', flush=True)
        etat = {'poids': {k: v.cpu() for k, v in net.state_dict().items()}, 'opt': opt.state_dict(), 'epoque': ep,
                'cer': cer}
        torch.save(etat, point)
        if cer < meilleur:
            meilleur = cer
            torch.save(etat, SORTIE / 'ocr_crnn_meilleur.pt')


def exporte(src=None):
    import torch
    net = modele()
    net.load_state_dict(torch.load(src or SORTIE / 'ocr_crnn_meilleur.pt', map_location='cpu',
                                   weights_only=False)['poids'])
    net.eval()
    x = torch.zeros(1, 1, HAUT, 400)
    out = SORTIE / 'ocr_paroles.onnx'
    torch.onnx.export(net, x, str(out), input_names=['image'], output_names=['logp'], opset_version=17,
                      dynamic_axes={'image': {0: 'n', 3: 'largeur'}, 'logp': {0: 'n', 2: 'colonnes'}})
    (SORTIE / 'ocr_paroles.json').write_text(json.dumps({'alphabet': ALPHABET, 'haut': HAUT, 'pas': PAS},
                                                        ensure_ascii=False), encoding='utf-8')
    print('->', out)


if __name__ == '__main__':
    action = sys.argv[1]
    if action == 'entraine':
        entraine(int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 12,
                 cpu='--cpu' in sys.argv, reprise='--reprise' in sys.argv)
    elif action == 'exporte':
        exporte(sys.argv[2] if len(sys.argv) > 2 else None)
    elif action == 'evalue':
        import torch
        net = modele()
        net.load_state_dict(torch.load(sys.argv[2] if len(sys.argv) > 2 else SORTIE / 'ocr_crnn_meilleur.pt',
                                       map_location='cpu', weights_only=False)['poids'])
        print(evalue(net, charge_tsv('validation.tsv'), torch.device('cpu'), n=100000))
