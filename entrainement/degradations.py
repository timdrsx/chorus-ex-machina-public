"""Abîmer une page rendue comme un vrai scan, une photocopie ou une photo de téléphone (tirages reproductibles).

Les effets qui ne déplacent rien (éclairage, ombre, photocopie, crayon, grain du papier) s'appliquent à la page
entière ; ceux qui déplacent (rotation, perspective, courbure) s'appliquent à chaque portée découpée, comme ce qui
reste après le redressement des portées par homr. Tout passe par un numpy.random.Generator donné.
"""
import cv2
import numpy as np

PROFILS = ('propre', 'scan', 'photocopie', 'telephone')
POIDS_PROFILS = (0.1, 0.4, 0.25, 0.25)


def tire_dpi(rng):
    """100 à 300 dpi ; un tiers des vrais scans de la base est à 150 dpi ou moins : on en met la moitié."""
    return int(rng.uniform(100, 160)) if rng.random() < 0.5 else int(rng.uniform(160, 300))


def _champ_lisse(rng, h, w, echelle):
    """Bruit lent (taches, grain du papier) entre -1 et 1."""
    gh, gw = max(2, h // echelle), max(2, w // echelle)
    a = cv2.resize(rng.standard_normal((gh, gw)).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    return np.clip(a / 2.5, -1, 1)


def eclairage(a, rng, fort=False):
    """Lumière inégale (dégradé), ombre portée à bord flou (main, pli) : multiplie la page."""
    h, w = a.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ang = rng.uniform(0, 2 * np.pi)
    d = (np.cos(ang) * xx / w + np.sin(ang) * yy / h)
    d = (d - d.min()) / max(1e-6, np.ptp(d))
    gain = 1 - rng.uniform(0.05, 0.35 if fort else 0.15) * d
    if fort and rng.random() < 0.6:
        # ombre : demi-plan flou
        ang2 = rng.uniform(0, 2 * np.pi)
        c = rng.uniform(0.2, 0.8)
        proj = np.cos(ang2) * (xx / w - c) + np.sin(ang2) * (yy / h - c)
        flou = rng.uniform(0.02, 0.15)
        ombre = 1 / (1 + np.exp(-proj / flou))
        gain *= 1 - rng.uniform(0.15, 0.45) * ombre
    gain *= 1 + 0.04 * _champ_lisse(rng, h, w, 200)
    return a * gain


def photocopie(a, rng):
    """Une ou plusieurs générations de photocopie : contraste dur, traits épaissis ou amincis, grain, traînées."""
    for _ in range(int(rng.integers(1, 4))):
        a = cv2.GaussianBlur(a, (0, 0), rng.uniform(0.3, 0.9))
        seuil, raideur = rng.uniform(140, 200), rng.uniform(0.03, 0.10)
        a = 255 / (1 + np.exp(-(a - seuil) * raideur))
        k = int(rng.integers(0, 3))
        if k == 1:
            a = cv2.erode(a, np.ones((2, 2), np.uint8))  # encre qui bave
        elif k == 2:
            a = cv2.dilate(a, np.ones((2, 2), np.uint8))  # encre qui manque
        poivre = rng.random(a.shape) < rng.uniform(0, 0.002)
        a[poivre] = rng.uniform(0, 80)
        sel = rng.random(a.shape) < rng.uniform(0, 0.004)
        a[sel] = 255
    if rng.random() < 0.4:
        # traînée de toner verticale
        h, w = a.shape
        x = int(rng.integers(0, w))
        larg = int(rng.integers(1, 6))
        a[:, x:x + larg] *= rng.uniform(0.6, 0.9)
    return a * rng.uniform(0.85, 1.0) + rng.uniform(0, 30)


def crayon(a, rng, sp):
    """Annotations au crayon : traits, respirations en V, ronds, chiffres de doigté griffonnés."""
    h, w = a.shape
    for _ in range(int(rng.poisson(4))):
        gris = float(rng.uniform(60, 170))
        ep = int(rng.integers(1, 3))
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        forme = rng.integers(0, 4)
        if forme == 0:  # trait
            pts = np.array([[x, y], [x + rng.uniform(-8, 8) * sp, y + rng.uniform(-2, 2) * sp]])
        elif forme == 1:  # V de respiration
            pts = np.array([[x, y], [x + 0.4 * sp, y + 0.9 * sp], [x + 0.8 * sp, y]])
        elif forme == 2:  # rond
            t = np.linspace(0, 2 * np.pi, 20)
            r = rng.uniform(0.8, 3) * sp
            pts = np.stack([x + r * np.cos(t), y + 0.7 * r * np.sin(t)], 1)
        else:  # gribouillis
            pts = np.cumsum(rng.normal(0, 0.5 * sp, (8, 2)), 0) + [x, y]
        cv2.polylines(a, [pts.astype(np.int32)], False, gris, ep, cv2.LINE_AA)
    return a


def papier(a, rng):
    """Fond pas tout à fait blanc, grain."""
    h, w = a.shape
    fond = rng.uniform(0, 25)
    return a - fond * (a / 255) * (0.6 + 0.4 * _champ_lisse(rng, h, w, 60)) + rng.normal(0, rng.uniform(0, 4), a.shape)


def page(a, rng, profil, sp):
    """Effets de page (sans déplacement) selon le profil. a : float32 0-255, sp : interligne en pixels."""
    a = a.astype(np.float32)
    if profil != 'propre':
        a = papier(a, rng)
    if profil == 'photocopie':
        a = photocopie(a, rng)
    if profil == 'telephone':
        a = eclairage(a, rng, fort=True)
    elif profil == 'scan' and rng.random() < 0.5:
        a = eclairage(a, rng)
    if profil != 'propre' and rng.random() < 0.3:
        a = crayon(a, rng, sp)
    return a


def geometrie(im, rng, profil, sp):
    """Petits déplacements d'une portée découpée (avec sa marge) : rotation, perspective, courbure."""
    h, w = im.shape
    fort = profil == 'telephone'
    ang = rng.uniform(-1.5, 1.5) if fort else rng.uniform(-0.6, 0.6)
    M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1.0)
    im = cv2.warpAffine(im, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=float(np.median(im)))
    if fort:
        j = 0.012 * np.array([w, h], np.float32)
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = src + rng.uniform(-1, 1, (4, 2)).astype(np.float32) * j
        im = cv2.warpPerspective(im, cv2.getPerspectiveTransform(src, dst), (w, h), flags=cv2.INTER_LINEAR,
                                 borderValue=float(np.median(im)))
        # courbure de la page (livre ouvert) : décalage vertical lent
        amp = rng.uniform(0, 0.4) * sp
        ph = rng.uniform(0, 2 * np.pi)
        xx, yy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        yy = yy + amp * np.sin(2 * np.pi * xx / w * rng.uniform(0.3, 1.0) + ph)
        im = cv2.remap(im, xx, yy, cv2.INTER_LINEAR, borderValue=float(np.median(im)))
    return im


def finition(im, rng, profil):
    """Flou, bruit, perte de résolution, compression JPEG ; renvoie un uint8."""
    if profil != 'propre' or rng.random() < 0.5:
        im = cv2.GaussianBlur(im, (0, 0), rng.uniform(0.3, 1.1 if profil == 'telephone' else 0.8))
    if rng.random() < 0.25:
        f = rng.uniform(0.6, 0.9)
        h, w = im.shape
        im = cv2.resize(cv2.resize(im, (max(8, int(w * f)), max(8, int(h * f))), interpolation=cv2.INTER_AREA),
                        (w, h), interpolation=cv2.INTER_LINEAR)
    if profil != 'propre':
        im = im + rng.normal(0, rng.uniform(1, 9), im.shape)
    im = np.clip(im, 0, 255).astype(np.uint8)
    if profil != 'propre' and rng.random() < 0.75:
        ok, buf = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(25, 92))])
        im = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
    return im
