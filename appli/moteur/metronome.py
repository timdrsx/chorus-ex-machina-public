"""Indications de tempo écrites : « ♩ = 62 », « 𝅗𝅥 = 62 » (blanche), « ♩. = 90 », « q = 80 env. », « Andante ».

La figure de note d'une indication métronomique est écrite dans des polices très diverses (SMuFL, polices de
Finale ou de Sibelius où « q » est une noire, polices renommées sans table de caractères, figure dessinée en traits,
scan). On la reconnaît donc par sa forme, sur une image : tête pleine ou creuse, hampe, crochets, point. Le nombre
est lu dans le texte (PDF numérique) ou par le lecteur de texte (scan). La valeur est ramenée en noires par minute :
blanche = 2 noires, noire pointée = 1,5, croche = 0,5.

En dernier recours, un mot de tempo écrit (Andante, Lent, Allant…) donne un tempo par défaut (`tempo_mots`).
"""
import re

import numpy as np

from . import cession

# « = 62 », « = c. 62 », « ≈ 90 », « = env. 69 », « = ca 80 » ; le nombre suit le signe
NOMBRE = re.compile(r'[=≈]\s*(?:c\.|ca\.?|env\.?|circa|~)?\s*(\d{2,3})(?:[.,]\d+)?(?!\d)')
DEFAUT = 90.0  # tempo de l'appli quand rien n'est écrit


def depart(tempos, defaut=DEFAUT):
    """Tempo de départ (noires par minute) : celui écrit au temps 0, sinon le premier tempo écrit (indication
    au-dessus de la mesure qui suit une levée ; chœur qui entre après une introduction sans indication), sinon le
    tempo par défaut. tempos : [{t, qpm[, deduit, progressif]}] ; les tempos déduits (agogique) ne comptent pas."""
    ecrits = sorted((t for t in tempos if not t.get('deduit')), key=lambda t: t['t'])
    return float(ecrits[0]['qpm']) if ecrits else defaut


def nombre(texte):
    """Nombre d'une indication « = 62 » au début du texte (après la figure), ou None."""
    m = NOMBRE.match(texte.replace('\xa0', ' ').strip())
    if not m:
        return None
    v = float(m.group(1))
    return v if 10 <= v <= 300 else None


def _composantes(ink):
    from scipy import ndimage
    lab, n = ndimage.label(ink, structure=np.ones((3, 3), bool))
    boites = ndimage.find_objects(lab)
    return lab, [(i + 1, b) for i, b in enumerate(boites) if b is not None]


def _tete(masque):
    """Tête de note d'une figure à hampe montante (masque de la seule figure, sans le point) : (bas, haut, gauche,
    droite) de la tête, colonne de la hampe, largeur de la hampe."""
    h, w = masque.shape
    cols = masque.sum(0)
    xh = int(cols.argmax())  # hampe : la colonne la plus encrée
    ep = int(((cols >= 0.6 * cols[xh])).sum())  # épaisseur de la hampe (colonnes presque aussi pleines)
    lignes = masque.sum(1)
    # la tête est en bas : les lignes larges (plus que la hampe) de la moitié basse
    larges = [y for y in range(h // 2, h) if lignes[y] > max(2 * ep, 0.35 * w)]
    if not larges:
        return None
    y0, y1 = min(larges), max(larges) + 1
    xs = np.nonzero(masque[y0:y1].any(0))[0]
    return y0, y1, int(xs.min()), int(xs.max()) + 1, xh, ep


def _creuse(m):
    """Vrai si le dessin m (tête seule) entoure un trou : blanche ou ronde."""
    from scipy import ndimage
    plein = ndimage.binary_fill_holes(m)
    trou = plein & ~m
    return trou.sum() > 0.06 * plein.sum()


def figure(ink, ligne=None, taille=None):
    """Durée en noires de la figure de note dessinée juste à gauche du bord droit de l'image ink (booléens, vrai =
    encre) : 4 (ronde), 2 (blanche), 1 (noire), 0,5 (croche), 0,25 (double croche), fois 1,5 si pointée. None si
    rien ne ressemble à une figure de note.

    On prend, de droite à gauche, les dessins séparés : un petit dessin rond est le point (s'il est à la hauteur de
    la tête), une parenthèse ou un trait sans tête est sauté, le premier dessin qui a une tête est la figure."""
    ink = np.asarray(ink, bool)
    if not ink.any():
        return None
    lab, comps = _composantes(ink)
    if ligne is not None and taille:
        # dessins qui touchent la ligne du signe égal (la tête de la figure y est), pas plus hauts que 3 fois le texte
        # (trait de portée, accolade) : le reste est un autre texte ou la musique voisine
        # ; un dessin qui commence sous la ligne (nuance « p » de la portée) n'est pas la figure, sauf un petit point
        def petit(b):
            return b[0].stop - b[0].start <= 0.35 * taille and b[1].stop - b[1].start <= 0.35 * taille
        comps = [(i, b) for i, b in comps if b[0].start <= ligne + (0.6 if petit(b) else 0.1) * taille
                 and b[0].stop >= ligne - 0.15 * taille
                 and b[0].stop - b[0].start <= 3 * taille and b[1].stop - b[1].start <= 2 * taille]
    if not comps:
        return None
    hmax = max(b[0].stop - b[0].start for _, b in comps)
    if hmax < 4:
        return None
    # dessins par ordre de bord droit décroissant
    comps.sort(key=lambda c: -c[1][1].stop)
    points, fig = [], None
    for k, (i, b) in enumerate(comps):
        hb, wb = b[0].stop - b[0].start, b[1].stop - b[1].start
        m = lab[b] == i
        if hb <= 0.3 * hmax and wb <= 0.4 * hmax and hb >= 0.4 * wb and wb >= 0.4 * hb:
            points.append(b)  # petit dessin rond : point (ou bruit)
            continue
        if hb < 0.25 * hmax:
            continue  # trait bas (souligné, signe égal coupé)
        if wb < 0.3 * hb and m.sum() > 0.6 * hb * wb:
            # trait vertical seul : hampe détachée de sa tête (scan) -> la réunir au dessin voisin à gauche
            voisin = next(((j, c) for j, c in comps[k + 1:] if c[1].stop >= b[1].start - max(2, wb)
                           and c[0].stop > b[0].start + 0.6 * hb), None)
            if voisin is None:
                continue
            j, c = voisin
            b = (slice(min(b[0].start, c[0].start), max(b[0].stop, c[0].stop)),
                 slice(min(b[1].start, c[1].start), max(b[1].stop, c[1].stop)))
            m = np.isin(lab[b], (i, j))
            hb, wb = b[0].stop - b[0].start, b[1].stop - b[1].start
        fig = (b, m, hb, wb)
        break
    if fig is None:
        return None
    b, m, hb, wb = fig
    if hb <= 1.3 * wb:
        # sans hampe : ronde (creuse) ; une tête pleine seule n'est pas une figure de métronome
        if not _creuse(m):
            return None
        u = 4.0
    else:
        t = _tete(m)
        if t is None:
            return None
        y0, y1, x0, x1, xh, ep = t
        if y1 - y0 < 0.12 * hb or x1 - x0 < 1.5 * ep:
            return None  # pas de tête : parenthèse, lettre « l »…
        tete = m[y0:y1, x0:x1].copy()
        if xh - x0 > 0 and x1 - xh > 2 * ep:
            pass
        u = 2.0 if _creuse(tete) else 1.0
        if u == 1.0:
            # crochets : encre à droite de la hampe, dans le haut de la figure
            haut = m[:max(1, int(0.55 * hb)), min(wb, xh + ep + 1):]
            if haut.size and haut.any():
                larg = np.nonzero(haut.any(0))[0].max() + 1
                if larg >= 0.35 * (x1 - x0):
                    col = haut[:, min(haut.shape[1] - 1, max(0, larg // 2))]
                    runs = int(np.sum(col[1:] & ~col[:-1]) + col[0])
                    u = 0.25 if runs >= 2 else 0.5
        # point : petit dessin à droite de la tête, à sa hauteur (entre la figure et le signe égal)
        th0, th1 = b[0].start + y0, b[0].start + y1
        for p in points:
            cy = (p[0].start + p[0].stop) / 2
            if p[1].start >= b[1].start + x1 - 1 and th0 - 0.5 * (th1 - th0) <= cy <= th1 + 0.2 * (th1 - th0) \
                    and p[1].start - (b[1].start + x1) < 2.5 * (x1 - x0):
                u *= 1.5
                break
        return u
    # ronde pointée
    for p in points:
        cy = (p[0].start + p[0].stop) / 2
        if p[1].start >= b[1].stop - 1 and b[0].start <= cy <= b[0].stop and p[1].start - b[1].stop < 1.5 * wb:
            return u * 1.5
    return u


def encre(gris, seuil=150):
    return np.asarray(gris) < seuil


# --- PDF numérique ----------------------------------------------------------------------------------------------

def egalites_pdf(page, haut=None, bas=None):
    """Signes « = nombre » du texte d'une page : [(x0 du signe, y milieu, taille, qpm brut sans figure,
    caractères avant le signe sur la ligne : [(code, x, police)])]. haut / bas : bande verticale retenue."""
    out = []
    for b in page.get_text('rawdict')['blocks']:
        for ln in b.get('lines', []):
            chs = [(c, sp) for sp in ln['spans'] for c in sp['chars']]
            s = ''.join(c['c'] for c, _ in chs)
            for m in NOMBRE.finditer(s.replace('\xa0', ' ')):
                c, sp = chs[m.start()]
                y0, y1 = c['bbox'][1], c['bbox'][3]
                ym = (y0 + y1) / 2
                if haut is not None and not (haut <= ym <= bas):
                    continue
                v = float(m.group(1))  # (diapason « la = 440 » : hors des tempos possibles)
                if not 10 <= v <= 300:
                    continue
                out.append({'x': c['bbox'][0], 'y': ym, 'taille': sp['size'], 'nombre': v,
                            'avant': [(ord(a['c']), a['bbox'][0], s_['font']) for a, s_ in chs[:m.start()]]})
    return out


def figure_pdf(page, eg, dpi_par_point=None):
    """Durée de la figure (en noires) écrite juste à gauche du signe égal eg (egalites_pdf), lue sur un rendu de la
    page (caractère de n'importe quelle police, ou dessin en traits)."""
    import pymupdf
    s = eg['taille']
    rect = pymupdf.Rect(eg['x'] - 2.6 * s, eg['y'] - 1.7 * s, eg['x'] - 0.04 * s, eg['y'] + 0.75 * s)
    zoom = (dpi_par_point or 48 / s)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=rect, colorspace=pymupdf.csGRAY, alpha=False)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
    return figure(encre(a), ligne=1.7 * s * zoom, taille=s * zoom)


# --- scan --------------------------------------------------------------------------------------------------------

def premiere_portee(ink):
    """(y de la ligne du haut, interligne) de la première portée de la page (5 lignes à peu près équidistantes,
    chacune noire sur plus d'un quart de la largeur), ou None."""
    prof = ink.sum(1)
    rangs = np.nonzero(prof > 0.25 * ink.shape[1])[0]
    if not len(rangs):
        return None
    lignes, debut = [], rangs[0]
    for a, b in zip(rangs, list(rangs[1:]) + [None]):
        if b is None or b > a + 1:
            lignes.append((debut + a) / 2)
            debut = b
    for i in range(len(lignes) - 4):
        ecarts = np.diff(lignes[i:i + 5])
        e = float(np.median(ecarts))
        if e >= 4 and all(abs(x - e) <= 0.25 * e for x in ecarts):
            return lignes[i], e
    return None


def egalites_image(ink, haut, bas, sp):
    """Signes « = » dessinés dans la bande [haut, bas) : deux traits courts horizontaux superposés, de même longueur.
    [(x0, x1, y milieu, longueur)]."""
    from scipy import ndimage
    bande = ink[max(0, int(haut)):int(bas)]
    lab, n = ndimage.label(bande, structure=np.ones((3, 3), bool))
    traits = []
    for b in ndimage.find_objects(lab):
        if b is None:
            continue
        h, w = b[0].stop - b[0].start, b[1].stop - b[1].start
        if 0.35 * sp <= w <= 2.5 * sp and h <= max(3, 0.3 * w):
            traits.append((b[1].start, b[1].stop, (b[0].start + b[0].stop) / 2 + max(0, int(haut)), w))
    out = []
    for i, a in enumerate(traits):
        for c in traits[i + 1:]:
            w = max(a[3], c[3])
            if abs(a[0] - c[0]) <= 0.25 * w and abs(a[1] - c[1]) <= 0.25 * w and 0.2 * w <= abs(a[2] - c[2]) <= 0.8 * w:
                out.append((min(a[0], c[0]), max(a[1], c[1]), (a[2] + c[2]) / 2, w))
    return out


def lit_image(gris, lecteur=None):
    """Indications « figure = nombre » écrites au-dessus de la première portée d'une page scannée (gris : image en
    niveaux de gris, papier blanc) : [{'qpm', 'x', 'y', 'nombre', 'unite'}], de haut en bas. lecteur : lecteur de
    lignes de texte (PIL -> [(lettre, x0, x1, confiance)]), PP-OCR par défaut."""
    from PIL import Image
    gris = np.asarray(gris)
    ink = encre(gris, 128)
    cession.cede()  # site : moteur.cession
    p = premiere_portee(ink)
    cession.cede()
    if p is None:
        return []
    top, sp = p
    if lecteur is None:
        from . import ocr_paroles
        if ocr_paroles.PPOCR is None:
            return []
        lecteur = ocr_paroles.ppocr_lignes
    out = []

    def ajoute(x0, ym, T, v):
        fy0 = int(max(0, ym - 1.7 * T))
        crop = ink[fy0:int(ym + 0.75 * T), int(max(0, x0 - 2.6 * T)):int(max(0, x0 - 0.04 * T))]
        u = figure(crop, ligne=ym - fy0, taille=T)
        if u is not None and not any(abs(o['x'] - x0) < T and abs(o['y'] - ym) < T for o in out):
            out.append({'qpm': v * u, 'x': x0, 'y': ym, 'nombre': v, 'unite': u})

    # 1. signe « = » dessiné (deux traits), nombre lu à sa droite
    for x0, x1, ym, w in egalites_image(ink, top - 9 * sp, top - 0.3 * sp, sp):
        T = w / 0.55  # corps du texte : un « = » fait à peu près une demi-largeur de corps
        y0, y1 = int(max(0, ym - 0.75 * T)), int(ym + 0.7 * T)
        xa, xb = int(max(0, x0 - 0.15 * T)), int(min(gris.shape[1], x1 + 2.8 * T))
        lettres = lecteur([Image.fromarray(gris[y0:y1, xa:xb]).convert('RGB')])[0]
        texte = ''.join(c for c, *_ in lettres).replace('—', '=').replace('-', '=', 1) if lettres else ''
        i = texte.find('=')
        v = nombre(texte[i:]) if i >= 0 else nombre('=' + texte)
        if v is not None:
            ajoute(x0, ym, T, v)
    if out:
        return sorted(out, key=lambda d: d['y'])
    # 2. petit corps (les deux traits du signe fondus en un au scan) : chaque ligne de texte au-dessus de la portée
    # est lue entière ; le « = » suivi d'un nombre y est repéré par sa position dans la ligne lue
    for l0, l1 in lignes_texte(ink, top - 9 * sp, top - 0.3 * sp, sp):
        H = l1 - l0
        lettres = lecteur([Image.fromarray(gris[max(0, l0 - 2):l1 + 2]).convert('RGB')])[0]
        texte = ''.join(c for c, *_ in lettres)
        for m in NOMBRE.finditer(texte):
            v = nombre(texte[m.start():])
            if v is None:
                continue
            xa, xb = lettres[m.start()][1], lettres[m.start()][2]
            T = H / 1.3  # la ligne va du haut de la hampe de la figure au bas des lettres
            # bord gauche du signe : première encre à la hauteur du milieu de la ligne, près de la position lue
            cols = np.nonzero(ink[l0:l1, int(max(0, xa - 0.4 * T)):int(xb + 0.2 * T)].any(0))[0]
            if not len(cols):
                continue
            x0 = int(max(0, xa - 0.4 * T)) + int(cols[0])
            rangs = np.nonzero(ink[l0:l1, x0:x0 + max(2, int(0.3 * T))].any(1))[0]
            ym = l0 + float(np.mean(rangs)) if len(rangs) else (l0 + l1) / 2
            ajoute(x0, ym, T, v)
    return sorted(out, key=lambda d: d['y'])


def lignes_texte(ink, haut, bas, sp):
    """Lignes de texte de la bande [haut, bas) : suites de rangées encrées, hautes de 0,5 à 3 interlignes.
    [(y0, y1)]."""
    a, b = int(max(0, haut)), int(bas)
    rangs = ink[a:b].sum(1) > 0
    out, debut = [], None
    for i, r in enumerate(list(rangs) + [False]):
        if r and debut is None:
            debut = i
        elif not r and debut is not None:
            if 0.5 * sp <= i - debut <= 3 * sp:
                out.append((a + debut, a + i))
            debut = None
    return out


# --- mots de tempo ----------------------------------------------------------------------------------------------

# tempo par défaut d'un mot écrit (noires par minute). Les mots italiens au milieu de leur plage usuelle ; les mots
# français des cantiques calés sur les partitions du réglage qui portent un mot et un métronome (« Calme et
# recueilli ♩ = 60 », « Grave et paisible ♩ = 80 », « Joyeux ♩ = 110 ») : plus lents, ou plus vifs, que la tradition.
# Le mot le plus long l'emporte (« allegro moderato » plutôt que « allegro »). Seulement en dernier recours : aucun
# métronome écrit.
MOTS = [
    (r'grave', 66), (r'largo', 52), (r'larghetto', 60), (r'lento|lentement|tr[eè]s lent', 54), (r'lent', 60),
    (r'adagio', 66), (r'adagietto', 72), (r'andante', 80), (r'andantino', 88),
    (r'allegro moderato|allegro ma non troppo', 108), (r'moderato|mod[ée]r[ée]|mod[ée]r[ée]ment', 100),
    (r'allegretto', 112), (r'allegro', 126), (r'vivace|vif|anim[ée]', 140), (r'presto', 168),
    (r'calme|paisible|recueilli|tranquill?e|tranquillo|doucement|sans lenteur', 63), (r'allant', 96),
    (r'joyeux|joyeusement|all[eè]gre', 110), (r'maestoso|solennel|majestueux', 100),
]
_MOTS = [(re.compile(rf'(?<![\w])(?:{m})(?![\w])', re.I), q) for m, q in MOTS]


def tempo_mots(texte):
    """Tempo par défaut (noires par minute, en battue de noire) d'un mot de tempo écrit, ou None. Le mot le plus
    long trouvé l'emporte (« allegro moderato » plutôt que « allegro »)."""
    best = None
    for rx, q in _MOTS:
        for m in rx.finditer(texte or ''):
            if best is None or len(m.group(0)) > best[0]:
                best = (len(m.group(0)), q)
    return float(best[1]) if best else None


def par_les_mots(indications):
    """Dernier recours, quand aucun métronome n'est écrit : le tempo par défaut du premier mot de tempo des textes
    écrits (indications [{t, texte}]), posé au début. [{t: 0, qpm, mot: True}] ou []."""
    from fractions import Fraction
    for x in sorted((x for x in indications if x.get('texte')), key=lambda x: x['t']):
        q = tempo_mots(x['texte'])
        if q:
            return [{'t': Fraction(0), 'qpm': q, 'mot': True}]
    return []


# --- scan : correction des tempos de la reconnaissance optique ---------------------------------------------------

PLAUSIBLE = (30, 250)  # Audiveris perd parfois un chiffre (« 7 » pour 70) : un tel tempo n'est pas gardé


def corrige_scan(part, gris=None, lus=None):
    """Tempos d'un scan lu par la reconnaissance optique (part de lecture.lire_musicxml), corrigés sur place :
    les tempos écrits invraisemblables (chiffre perdu) sont écartés ; l'indication « figure = nombre » lue sur
    l'image de la page 1 (lit_image : figure reconnue par sa forme, nombre par le lecteur de texte) fixe le tempo de
    départ, car Audiveris lit mal la figure (blanche, point) et les chiffres. Les rampes de l'agogique sont
    refaites. Renvoie le tempo lu sur l'image, ou None."""
    from fractions import Fraction
    from . import agogique
    if lus is None:
        lus = lit_image(gris) if gris is not None else []
    ecrits = [dict(t) for t in part['tempos'] if not t.get('deduit')
              and PLAUSIBLE[0] <= float(t['qpm']) <= PLAUSIBLE[1]]
    q = lus[0]['qpm'] if lus else None
    if q is not None:
        ecrits = [t for t in ecrits if t['t'] != 0]
        ecrits.insert(0, {'t': Fraction(0), 'qpm': float(q)})
    part['tempos'] = sorted(ecrits, key=lambda t: t['t'])
    agogique.applique(part)
    return q

