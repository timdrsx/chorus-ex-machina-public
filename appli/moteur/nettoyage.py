"""Nettoyage d'une page scannée avant la reconnaissance optique.

Les scans de qualité moyenne (papier gris, légère rotation, flou, compression JPEG) font
perdre des portées à Audiveris. On remet la page droite, à une résolution où l'interligne
des portées fait environ 22 pixels, on égalise le fond et on binarise localement.
"""
import cv2
import numpy as np

from . import cession

INTERLIGNE_VISEE = 22


def rend_page(page, dpi=300):
    """Page PDF -> image en niveaux de gris (numpy)."""
    import pymupdf
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()


def interligne(gris):
    """Écart typique entre lignes de portée (pixels), par autocorrélation du profil horizontal."""
    # Longueurs de plages verticales (comme Audiveris) : dans chaque colonne, un trait noir suivi du blanc
    # jusqu'au trait suivant ; la longueur la plus fréquente est l'interligne. L'autocorrélation du profil
    # horizontal se trompait sur les scans flous (lignes épaisses) et confondait portées et systèmes.
    _, noir = cv2.threshold(gris, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    cols = noir[:, ::max(1, noir.shape[1] // 400)].T.astype(np.int8)
    hist = np.zeros(200, np.int64)
    for c in cols:
        debuts = np.flatnonzero(np.diff(c) == 1) + 1  # début de chaque trait noir
        d = np.diff(debuts)
        hist += np.bincount(d[d < 200], minlength=200)[:200]
    hist[:6] = 0
    return int(np.argmax(hist)) if hist.max() > 0 else None


def angle(gris):
    """Inclinaison (degrés) qui rend les lignes de portée les plus horizontales."""
    petit = cv2.resize(gris, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    noir = (petit < 140).astype(np.float32)
    h, w = noir.shape
    best, best_a = -1, 0.0
    for a in np.arange(-2.0, 2.01, 0.1):
        cession.cede()  # site : la page reçoit ses réponses pendant la préparation (moteur.cession)
        M = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1)
        r = cv2.warpAffine(noir, M, (w, h), flags=cv2.INTER_NEAREST)
        score = np.var(r.sum(1))
        if score > best:
            best, best_a = score, a
    return float(best_a)


def _debruite(gris, bande=160):
    """Débruitage, le plus long calcul du nettoyage. Sur le site, par bandes, en rendant la main entre deux : chaque
    pixel ne dépend que de ses voisins à 13 pixels au plus (fenêtres de 21 et de 7), le résultat est le même."""
    def f(x):
        return cv2.fastNlMeansDenoising(x, None, h=12, templateWindowSize=7, searchWindowSize=21)
    if not cession.actif():
        return f(gris)
    marge, h, out = 16, gris.shape[0], np.empty_like(gris)
    for y in range(0, h, bande):
        haut = max(0, y - marge)
        out[y:y + bande] = f(gris[haut:min(h, y + bande + marge)])[y - haut:][:bande]
        cession.cede()
        cession.verifie()
    return out


def nettoie(gris):
    h, w = gris.shape
    a = angle(gris)
    if abs(a) >= 0.1:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1)
        gris = cv2.warpAffine(gris, M, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    il = interligne(gris)
    if il and (il < 16 or il > 34):
        f = INTERLIGNE_VISEE / il
        gris = cv2.resize(gris, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC if f > 1 else cv2.INTER_AREA)
    # fond égalisé (ombres, papier jauni), puis binarisation locale
    fond = cv2.morphologyEx(gris, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (31, 31)))
    norm = cv2.divide(gris, fond, scale=255)
    cession.cede()
    norm = _debruite(norm)
    cession.cede()
    bw = cv2.adaptiveThreshold(norm, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 15)
    # petites taches isolées
    n, lab, stats, _ = cv2.connectedComponentsWithStats(255 - bw, connectivity=8)
    petits = np.where(stats[1:, cv2.CC_STAT_AREA] < 4)[0] + 1
    bw[np.isin(lab, petits)] = 255
    return bw, {'angle': round(a, 2), 'interligne': il}


def est_scan(page):
    """Vrai si la page PDF est une image (scan) plutôt que du dessin vectoriel."""
    return bool(page.get_images()) and len(page.get_drawings()) < 50
