"""Reconnaissance des symboles musicaux par leur forme, quelle que soit la police.

Beaucoup de PDF numériques gardent les symboles comme caractères d'une police que l'on ne sait pas décoder :
police renommée par le pilote d'impression (« TTE2FDBCA8t00 », « N168 », « T6 »), police de Type 3,
police d'un logiciel peu courant (capella, Pizzicato…), encodage perdu. Le dessin de chaque caractère, lui,
est toujours là : on le rend à part, ramené à l'interligne de la portée, et on le compare à une
bibliothèque de formes de référence (`formes_ref.npz`, apprise sur des partitions dont la police est connue :
Bravura, Leland, MScore, Maestro, Petrucci, Opus…). Un caractère qui ne ressemble à aucun symbole connu
(lettre des paroles, titre…) est laissé de côté.
"""
import copy
import functools
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pymupdf

from . import cession

PX_SP = 24       # pixels par interligne pour le rendu des formes
COTE = 20        # côté de la signature (forme ramenée à COTE × COTE)
SVG = '{http://www.w3.org/2000/svg}'
XL = '{http://www.w3.org/1999/xlink}href'
REF = Path(__file__).with_name('formes_ref.npz')
NOLETS = Path(__file__).with_name('formes_nolets.npz')  # chiffres de n-olet en police de texte (essais/apprend_nolets.py)

ET.register_namespace('', 'http://www.w3.org/2000/svg')
ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')


class Forme:
    """Dessin d'un caractère, ramené à l'interligne : taille (l, h), décalage de l'origine du caractère par
    rapport au coin haut-gauche de l'encre (dx, dy), signature (image COTE × COTE)."""
    __slots__ = ('l', 'h', 'dx', 'dy', 'sig')

    def __init__(self, l, h, dx, dy, sig):
        self.l, self.h, self.dx, self.dy, self.sig = l, h, dx, dy, sig


def _matrice(t):
    m = re.fullmatch(r'\s*matrix\(([^)]*)\)\s*', t or '')
    return [float(v) for v in re.split(r'[ ,]+', m.group(1).strip())] if m else None


class Page:
    """Dessins des caractères d'une page (rendu SVG de MuPDF, texte en contours) : chaque caractère est un
    <use> qui pointe vers le dessin d'un glyphe, défini une seule fois."""

    def __init__(self, page):
        # le texte d'origine (data-text) peut contenir des caractères interdits en XML : inutile ici
        svg = re.sub(r' data-text="[^"]*"', '', page.get_svg_image(text_as_path=True))
        self.racine = ET.fromstring(svg)
        self.ids = {e.get('id'): e for e in self.racine.iter() if e.get('id')}
        self.uses = {}  # origine arrondie -> [(id du glyphe, matrice)]
        for u in self.racine.iter(SVG + 'use'):
            m = _matrice(u.get('transform'))
            ref = (u.get(XL) or '').lstrip('#')
            if m and ref in self.ids:
                self.uses.setdefault((round(m[4]), round(m[5])), []).append((ref, m, m[4], m[5]))
        self._cache = {}

    def glyphe_en(self, x, y, gid=None):
        """(id, matrice) du caractère dessiné à l'origine (x, y), ou None. Deux caractères peuvent partager une
        origine (tête et morceau de hampe d'une police de pilote d'impression) : le numéro de glyphe `gid`, quand il est
        donné, choisit le bon (MuPDF nomme les dessins « font_<police>_<glyphe> »)."""
        best = None
        for k in ((round(x) + i, round(y) + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
            for ref, m, ux, uy in self.uses.get(k, ()):
                d = abs(ux - x) + abs(uy - y)
                autre = gid is not None and not ref.endswith(f'_{gid}')
                if d < 0.6 and (best is None or (autre, d) < best[0]):
                    best = ((autre, d), ref, m)
        return best[1:] if best else None

    def _mini_svg(self, ref, m, k, cote):
        """Document SVG qui ne contient que ce glyphe, à l'échelle k px / pt, origine au centre."""
        defs = ET.Element(SVG + 'defs')
        vus, pile = set(), [ref]
        while pile:
            i = pile.pop()
            if i in vus or i not in self.ids:
                continue
            vus.add(i)
            e = self.ids[i]
            defs.append(copy.deepcopy(e))
            for s in e.iter():
                for v in s.attrib.values():
                    pile += re.findall(r'#([\w.:-]+)', v)
        racine = ET.Element(SVG + 'svg', {'width': str(cote), 'height': str(cote),
                                          'viewBox': f'0 0 {cote} {cote}', 'version': '1.1'})
        racine.append(defs)
        a, b, c, d = (v * k for v in m[:4])
        ET.SubElement(racine, SVG + 'use', {XL: '#' + ref, 'transform':
                                            f'matrix({a},{b},{c},{d},{cote / 2},{cote / 2})'})
        return ET.tostring(racine)

    def forme(self, ref, m, sp):
        """Forme du glyphe `ref` dessiné avec la matrice m sur une portée d'interligne sp (pt)."""
        cle = (ref, round(m[0], 3), round(m[3], 3), round(sp, 2))
        if cle in self._cache:
            return self._cache[cle]
        k = PX_SP / sp
        taille = max(abs(m[0]), abs(m[3]), abs(m[1]), abs(m[2]))
        cote = int(min(600, max(40, 3 * taille * k)))
        f = None
        try:
            doc = pymupdf.open(stream=self._mini_svg(ref, m, k, cote), filetype='svg')
            pix = doc[0].get_pixmap(colorspace=pymupdf.csGRAY, alpha=False)
            img = 255 - np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).astype(np.float32)
            f = forme_image(img / 255, cote / 2, cote / 2)
        except Exception:  # noqa: BLE001
            f = None
        self._cache[cle] = f
        return f


def forme_image(encre, ox, oy):
    """Forme d'une image d'encre (0..1, PX_SP px par interligne) dont l'origine est en (ox, oy) px."""
    lignes, cols = np.nonzero(encre > 0.35)
    if len(lignes) < 3:
        return None
    y0, y1, x0, x1 = lignes.min(), lignes.max() + 1, cols.min(), cols.max() + 1
    return Forme(float(x1 - x0) / PX_SP, float(y1 - y0) / PX_SP, float(ox - x0) / PX_SP, float(oy - y0) / PX_SP,
                 signature(encre[y0:y1, x0:x1]))


def signature(encre):
    """Image ramenée à COTE × COTE (moyenne par case), indépendante de la taille."""
    from PIL import Image
    im = Image.fromarray((np.clip(encre, 0, 1) * 255).astype(np.uint8))
    return np.asarray(im.resize((COTE, COTE), Image.BOX), np.float32) / 255


# --- bibliothèque de référence ---------------------------------------------------------------------------

class Bibliotheque:
    def __init__(self, codes, tailles, origines, sigs):
        self.codes, self.tailles, self.origines, self.sigs = codes, tailles, origines, sigs
        self._vus = {}

    # (calculées au premier besoin : la bibliothèque brute, dont _avec_nolets fait la vraie, ne sert jamais telle quelle)
    @functools.cached_property
    def flous(self):
        """Signatures adoucies : tolèrent les petites différences de dessin d'une police à l'autre."""
        return _flous(self.sigs) if len(self.sigs) else self.sigs

    @functools.cached_property
    def moyennes(self):
        # encre moyenne par case d'une grille 4 × 4 : la moyenne des |écarts de ces moyennes| ne dépasse pas la distance
        # moyenne |a - b|, de quoi écarter d'avance les formes qui ne peuvent pas être la plus proche
        return _cases(self.flous) if len(self.sigs) else np.zeros((0, 16))

    @classmethod
    def charge(cls, chemin=REF):
        if not Path(chemin).exists():
            return None
        z = np.load(chemin)
        return cls(z['codes'], z['tailles'], z['origines'], z['sigs'])

    def enregistre(self, chemin=REF):
        np.savez_compressed(chemin, codes=self.codes, tailles=self.tailles, origines=self.origines, sigs=self.sigs)

    def sans_conflits(self, d_max=0.05):
        """Retire les formes « autre » presque identiques à un symbole musical (point final d'une police de texte
        et point de prolongation) : le symbole l'emporte, sa taille en interlignes suffit à trancher ensuite."""
        pos = np.nonzero(self.codes > 0)[0]
        garde = np.ones(len(self.codes), bool)
        for i in np.nonzero(self.codes == 0)[0]:
            dt = np.abs(np.log((self.tailles[i] + 0.1) / (self.tailles[pos] + 0.1))).max(axis=1)
            ok = pos[dt < 0.25]
            if len(ok) and (np.abs(self.flous[ok] - self.flous[i]).mean(axis=(1, 2)) < d_max).any():
                garde[i] = False
        return Bibliotheque(self.codes[garde], self.tailles[garde], self.origines[garde], self.sigs[garde]), garde

    def reconnait(self, f):
        """(code SMuFL, distance, origine (dx, dy) de la référence la plus proche) ou None."""
        if f is None or not len(self.codes):
            return None
        # le même dessin revient des centaines de fois (têtes de notes, silences) : comparé une seule fois
        cle = (f.l, f.h, f.sig.tobytes())
        if cle not in self._vus:
            cession.cede()
            if len(self._vus) > 100000:
                self._vus.clear()  # le serveur tourne longtemps : la mémoire reste bornée
            self._vus[cle] = self._reconnait(f)
        return self._vus[cle]

    def parmi(self, f, codes):
        """Forme la plus proche parmi ces codes seulement : (code, distance, origine, écart avec le code suivant)."""
        t = np.array([f.l, f.h])
        dt = np.abs(np.log((t + 0.1) / (self.tailles + 0.1))).max(axis=1)
        ok = np.nonzero((dt < 0.25) & np.isin(self.codes, list(codes)))[0]
        if not len(ok):
            return None
        ds = np.abs(self.flous[ok] - flou(f.sig)).mean(axis=(1, 2)) + 0.3 * dt[ok]
        i = int(np.argmin(ds))
        autres = ds[self.codes[ok] != self.codes[ok[i]]]
        return int(self.codes[ok[i]]), float(ds[i]), self.origines[ok[i]], float(autres.min() - ds[i]) if len(autres) else 1.0

    def _reconnait(self, f):
        t = np.array([f.l, f.h])
        # taille : écart relatif en largeur et hauteur (un symbole musical a une taille fixe en interlignes)
        dt = np.abs(np.log((t + 0.1) / (self.tailles + 0.1))).max(axis=1)
        ok = np.nonzero(dt < 0.25)[0]
        if not len(ok):
            return None
        g = flou(f.sig)
        # les formes sont comparées par ordre de minorant croissant, jusqu'à ce qu'aucune autre ne puisse faire mieux :
        # même résultat que de toutes les comparer, pour une petite partie du calcul
        mino = np.abs(self.moyennes[ok] - _cases(g[None])[0]).mean(axis=1) + 0.3 * dt[ok]
        ordre = np.argsort(mino, kind='stable')
        faits, meilleur, n = [], np.inf, 0
        while n < len(ordre) and mino[ordre[n]] <= meilleur + 1e-5:  # marge : ds est calculé en float32
            lot = np.sort(ordre[n:n + 64])
            ds = np.abs(self.flous[ok[lot]] - g).mean(axis=(1, 2)) + 0.3 * dt[ok[lot]]
            faits.append((lot, ds))
            meilleur = min(meilleur, float(ds.min()))
            n += 64
        lot = np.concatenate([x for x, _ in faits])
        ds = np.concatenate([x for _, x in faits])
        egaux = np.flatnonzero(ds == ds.min())
        j = egaux[np.argmin(lot[egaux])]  # à égalité, la première, comme argmin
        i = ok[lot[j]]
        return int(self.codes[i]), float(ds[j]), self.origines[i]


def _cases(sigs, n=4):
    """Encre moyenne de chaque case d'une grille n × n (COTE est un multiple de n)."""
    k = COTE // n
    return sigs.astype(np.float64).reshape(len(sigs), n, k, n, k).mean(axis=(2, 4)).reshape(len(sigs), n * n)


def flou(sig):
    from scipy.ndimage import gaussian_filter
    return gaussian_filter(sig, 1.0)


def _flous(sigs, paquet=256):
    """flou() de chaque signature, par paquets : mêmes valeurs au bit près (le filtre passe ligne par ligne, puis colonne
    par colonne, sans mêler les signatures), sept fois plus vite qu'un appel par signature."""
    from scipy.ndimage import gaussian_filter
    out = np.empty(sigs.shape, np.float32)
    for i in range(0, len(sigs), paquet):
        cession.cede()  # site : moteur.cession
        out[i:i + paquet] = gaussian_filter(sigs[i:i + paquet], (0, 1.0, 1.0))
    return out


# symboles de la police de capella (capella3) que la bibliothèque ne reconnaît pas toujours : la brève carrée, barres de
# côté comprises (« U »), le dièse et le bécarre en petit corps (musica ficta au-dessus de la portée) ; leur milieu est
# sur la ligne de la note. Et ceux qu'elle ne connaît pas : les chiffres de chiffrage, la clé d'ut, le silence de brève
# le petit 3 des triolets et la note carrée du plain-chant, lue comme une noire sans hampe (ces trois derniers :
# caractère que donne l'octet de la police en MacRoman)
CAPELLA = {0x55: 0xE0A0, 0x53: 0xE262, 0x52: 0xE261, 0x43: 0xE05C, 0x221E: 0xE4E2, 0x2D8: 0xE883, 0x131: 0xE0A4,
           **{0x30 + i: 0xE080 + i for i in range(10)}}
SEUIL = 0.12  # distance au-delà de laquelle un dessin n'est pas reconnu
CHIFFRAGE = range(0xE080, 0xE08A)  # chiffres de chiffrage (timeSig0 à timeSig9)
CROCHETS = range(0xE240, 0xE248)
PART_MUSIQUE = 0.3  # part des caractères reconnus pour qu'une police inconnue soit tenue pour musicale

_BIB = []


def bibliotheque():
    if not _BIB:
        _BIB.append(_avec_nolets(Bibliotheque.charge()))
    return _BIB[0]


def _avec_nolets(bib):
    """Ajoute à la bibliothèque les chiffres de n-olet, et en retire les formes « autre » du même dessin."""
    if bib is None or not NOLETS.exists():
        return bib
    z = np.load(NOLETS)
    garde = np.ones(len(bib.codes), bool)
    if int(z['taille_base']) == len(bib.codes):  # (liste faite pour cette bibliothèque-là)
        garde[z['retirees']] = False
    return Bibliotheque(*(np.concatenate([a[garde], z[k]]) for a, k in ((bib.codes, 'codes'), (bib.tailles, 'tailles'),
                                                                      (bib.origines, 'origines'), (bib.sigs, 'sigs'))))


def reconnait_caracteres(page, cars, portees):
    """Caractères de polices inconnues [(police, car de get_texttrace)] -> ([(code, x, y, l, sp, police)],
    polices tenues pour musicales). x, y : origine du symbole à la manière SMuFL (bord gauche, ligne de base),
    déduite de la forme de référence ; l : largeur de l'encre."""
    bib = bibliotheque()
    if bib is None or not cars or not portees:
        return [], set()
    P = Page(page)
    milieux = [(st.top + st.bottom) / 2 for st in portees]
    par_police = {}
    fins = {}  # police -> [(x, y0, y1)] : caractères très fins et hauts (hampes, barres dessinées en police)
    deja = {}  # une seule reconnaissance par dessin
    rates = []  # caractères non reconnus : (police, rang dans par_police, car, forme, portée)
    for police, c in cars:
        st = portees[min(range(len(portees)), key=lambda i: abs(c[2][1] - milieux[i]))]
        r = P.glyphe_en(*c[2], c[1])
        res = None
        if r:
            fo = P.forme(r[0], r[1], st.sp)
            if id(fo) not in deja:
                deja[id(fo)] = bib.reconnait(fo)
            rec = deja[id(fo)]
            if fo is not None and fo.l < 0.35 and fo.h > 0.8:
                y0 = c[2][1] - fo.dy * st.sp
                fins.setdefault(police, []).append((c[2][0] - (fo.dx - fo.l / 2) * st.sp, y0, y0 + fo.h * st.sp, st.sp))
            if rec and rec[1] < SEUIL:
                code, _, (dx, dy) = rec
                x0, y0 = c[2][0] - fo.dx * st.sp, c[2][1] - fo.dy * st.sp  # coin de l'encre
                if code:
                    code = _pause_ou_demi(code, y0, fo.h * st.sp, st)
                res = (code, float(x0 + dx * st.sp), float(y0 + dy * st.sp), float(fo.l * st.sp), st.sp, police)
            if fo is not None and (res is None or not res[0]) and 'capella' in police.lower() and c[0] in CAPELLA:
                # symbole propre à la police de capella, sans équivalent dans la bibliothèque : origine SMuFL d'une
                # tête de note, bord gauche et milieu de la hauteur
                x0, y0 = c[2][0] - fo.dx * st.sp, c[2][1] - fo.dy * st.sp
                res = (CAPELLA[c[0]], float(x0), float(y0 + fo.h * st.sp / 2), float(fo.l * st.sp), st.sp, police)
            # (un caractère pris pour un dessin « autre », chiffre d'une police de texte, compte aussi comme raté :
            # le « 3 » d'un chiffrage de capella)
            if fo is not None and (res is None or not res[0]):
                rates.append((police, len(par_police.get(police, [])), c, fo, st))
        par_police.setdefault(police, []).append((res, c))
    _chiffres_empiles(bib, par_police, rates)
    _cle_octaviee(par_police, rates)
    par_police = {k: [r for r, _ in v] for k, v in par_police.items()}
    out, musicales, verts = [], set(), []
    for police, rs in par_police.items():
        n = sum(1 for r in rs if r and r[0])
        # une clé suffit : une police peut aussi contenir portées et hampes, qui font baisser la part reconnue
        cle = any(r and 0xE050 <= r[0] <= 0xE07F for r in rs)
        if n >= 5 and (cle or n >= PART_MUSIQUE * len(rs)):
            musicales.add(police.split('+')[-1])
            out += [r for r in rs if r and r[0]]
            verts += fins.get(police, [])
    page._verts_glyphes = _enchaine(verts)
    return out, musicales


def _chiffres_empiles(bib, par_police, rates):
    """Chiffre de chiffrage d'une police inconnue que la bibliothèque prend pour un autre dessin (le « 2 » d'une police
    de pilote d'impression, le « 3 » de capella, plus proches d'un chiffre de texte) : posé sur ou sous un chiffre de
    chiffrage reconnu, à deux interlignes et à la même abscisse, il est reconnu parmi les seuls chiffres de chiffrage,
    s'il s'en distingue."""
    chiffres = [c for rs in par_police.values() for r, c in rs if r and r[0] in CHIFFRAGE]
    for police, i, c, fo, st in rates:
        sp = st.sp
        if not any(abs(d[2][0] - c[2][0]) < 0.3 * sp and abs(abs(d[2][1] - c[2][1]) - 2 * sp) < 0.4 * sp
                   for d in chiffres):
            continue
        rec = bib.parmi(fo, CHIFFRAGE)
        if rec and rec[1] < 1.5 * SEUIL and rec[3] > 0.05:
            code, _, (dx, dy), _ = rec
            x0, y0 = c[2][0] - fo.dx * sp, c[2][1] - fo.dy * sp
            par_police[police][i] = ((code, float(x0 + dx * sp), float(y0 + dy * sp), float(fo.l * sp), sp, police), c)


def _cle_octaviee(par_police, rates):
    """Petit 8 de la clé de sol octaviée dessiné comme un caractère à part par capella (dans la police de la clé) et
    que la bibliothèque ne reconnaît pas : petit, centré sous une clé de sol reconnue, juste sous son encre (2 à 3
    interlignes sous son origine)."""
    for police, i, c, fo, st in rates:
        sp = st.sp
        if not (fo.l < 1.5 and fo.h < 1.5) or 'capella' not in police.lower():
            continue
        x0, y0 = c[2][0] - fo.dx * sp, c[2][1] - fo.dy * sp
        xm = x0 + fo.l * sp / 2
        for rs in par_police.get(police, []), :
            for j, (r, cr) in enumerate(rs):
                if r and r[0] == 0xE050 and r[1] <= xm <= r[1] + r[3] and 1.8 * sp <= y0 - r[2] <= 3.2 * sp:
                    rs[j] = ((0xE052,) + r[1:], cr)


def _enchaine(verts):
    """Réunit les tronçons de hampe ou de barre posés bout à bout à la même abscisse."""
    out = []
    for x, y0, y1, sp in sorted(verts, key=lambda v: (round(v[0] / (0.2 * v[3])), v[1])):
        # (le tronçon précédent peut venir de la colonne voisine et être plus bas sur la page : il ne prolonge rien)
        if out and abs(out[-1][0] - x) < 0.2 * sp and out[-1][1] <= y0 <= out[-1][2] + 0.3 * sp:
            out[-1] = (out[-1][0], out[-1][1], max(out[-1][2], y1))
        else:
            out.append((x, y0, y1))
    return out


POINT = 0xE1E7


def _aire(c):
    """Aire d'un contour (formule du lacet)."""
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(c, c[1:] + c[:1]))) / 2


def _rond(fo, cs, b):
    """Petit disque plein (un seul contour, aussi large que haut, rempli comme un cercle : π/4 de sa boîte). Le
    remplissage se mesure sur le contour lui-même : à cette taille, l'image d'un point (9 pixels de côté) remplit
    presque toute sa boîte, comme un carré."""
    if fo is None or len(cs) != 1 or not (0.2 <= fo.l <= 0.65 and 0.2 <= fo.h <= 0.65 and 0.75 < fo.l / fo.h < 1.33):
        return False
    boite = (b[2] - b[0]) * (b[3] - b[1])
    return boite > 0 and 0.7 < _aire(cs[0]) / boite < 0.88


def _sur_une_ligne(b, st):
    """Pause et demi-pause pendent sous une ligne ou sont posées dessus : ligne de la portée, ou ligne
    supplémentaire (voix écartée de la portée, jusqu'à trois interlignes)."""
    lignes = [st.top + i * st.sp for i in range(-3, 8)]
    return min(abs(y - v) for y in lignes for v in (b[1], b[3])) < 0.25 * st.sp


def _pause_ou_demi(code, y0, h, st):
    """Pause et demi-pause ont le même dessin : la pause pend sous une ligne, la demi-pause est posée dessus."""
    if code not in (0xE4E3, 0xE4E4):
        return code
    lignes = [st.top + i * st.sp for i in range(5)]
    haut = min(abs(y0 - y) for y in lignes)
    bas = min(abs(y0 + h - y) for y in lignes)
    return 0xE4E3 if haut < bas else 0xE4E4


# --- musique toute en contours (aucune police) ------------------------------------------------------------

def _contours(d):
    """Contours d'un tracé plein : listes de points (courbes aplaties), séparés quand le tracé ne se suit plus."""
    out, cur, fin = [], [], None
    for it in d['items']:
        if it[0] == 're':
            r = it[1]
            out.append([(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)])
            continue
        if it[0] == 'qu':
            q = it[1]
            out.append([(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)])
            continue
        a = it[1]
        if fin is None or abs(a.x - fin.x) + abs(a.y - fin.y) > 0.01:
            if cur:
                out.append(cur)
            cur = [(a.x, a.y)]
        if it[0] == 'l':
            cur.append((it[2].x, it[2].y))
            fin = it[2]
        elif it[0] == 'c':
            p0, p1, p2, p3 = it[1:5]
            for t in (0.25, 0.5, 0.75, 1):
                u = 1 - t
                cur.append((u ** 3 * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t ** 3 * p3.x,
                            u ** 3 * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t ** 3 * p3.y))
            fin = p3
    if cur:
        out.append(cur)
    return out


def _boite(c):
    xs, ys = [p[0] for p in c], [p[1] for p in c]
    return min(xs), min(ys), max(xs), max(ys)


def _dedans(x, y, c):
    """Point dans un polygone (règle pair-impair)."""
    n = False
    for (x0, y0), (x1, y1) in zip(c, c[1:] + c[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            n = not n
    return n


def _symboles(d, sp):
    """Regroupe les contours d'un tracé en symboles : un contour et les trous qu'il contient."""
    cs = sorted(((_boite(c), c) for c in _contours(d) if len(c) >= 3),
                key=lambda v: -(v[0][2] - v[0][0]) * (v[0][3] - v[0][1]))
    groupes = []
    for b, c in cs:
        for g in groupes:
            h = g[0]
            # vrai trou : au centre de sa boîte, à l'intérieur du contour lui-même (une ligature ne contient rien)
            if h[2] - h[0] < 5 * sp and h[3] - h[1] < 9 * sp and len(g[1][0]) > 6 and b[0] >= h[0] and b[1] >= h[1]                     and b[2] <= h[2] and b[3] <= h[3] and _dedans((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, g[1][0]):
                g[1].append(c)
                break
        else:
            groupes.append((b, [c]))
    return groupes


def _image_contours(b, cs, sp):
    """Encre des contours cs (boîte b), PX_SP pixels par interligne, 2 pixels de marge ; None si trop grand."""
    from PIL import Image, ImageDraw
    k = PX_SP / sp
    w, h = int((b[2] - b[0]) * k) + 5, int((b[3] - b[1]) * k) + 5
    if w > 400 or h > 400:
        return None
    img = np.zeros((h, w), bool)
    for c in cs:  # les trous s'annulent (règle pair-impair)
        m = Image.new('1', (w, h))
        ImageDraw.Draw(m).polygon([((x - b[0]) * k + 2, (y - b[1]) * k + 2) for x, y in c], fill=1)
        img ^= np.asarray(m)
    return img


def _forme_contours(b, cs, sp):
    img = _image_contours(b, cs, sp)
    return None if img is None else forme_image(img.astype(np.float32), 2, 2)


def _cle_ut(b, cs, sp):
    """Clé d'ut, que la bibliothèque n'a pas : une barre épaisse et une barre fine de toute la hauteur, puis deux
    boucles symétriques qui vont jusqu'en haut et en bas (les points d'une barre de reprise n'y vont pas)."""
    l, h = (b[2] - b[0]) / sp, (b[3] - b[1]) / sp
    if not (2.6 < h < 4.4 and 1.8 < l < 3.6):
        return False
    img = _image_contours(b, cs, sp)
    lignes, cols = np.nonzero(img)
    if not len(lignes):
        return False
    img = img[lignes.min():lignes.max() + 1, cols.min():cols.max() + 1]
    n, large = img.shape
    pleines = np.concatenate([[False], img.mean(axis=0) > 0.9, [False]])
    bords = np.flatnonzero(pleines[1:] != pleines[:-1]).reshape(-1, 2)  # colonnes d'encre de toute la hauteur
    if len(bords) < 2 or bords[0][0] > 2 or bords[1][0] > 0.45 * large or \
            bords[0][1] - bords[0][0] <= bords[1][1] - bords[1][0]:
        return False
    droite = img[:, large // 2:]
    return bool(droite[:n // 6].any() and droite[-(n // 6):].any() and (img != img[::-1]).mean() < 0.12)


def reconnait_contours(page, tracés, portees):
    """Symboles dessinés en contours pleins -> même sortie que reconnait_caracteres. Pose aussi sur la page les
    traits trouvés (hampes, barres, ligatures) et les boîtes des symboles reconnus, qui ne sont pas des liaisons."""
    bib = bibliotheque()
    if bib is None or not portees:
        return []
    milieux = [(st.top + st.bottom) / 2 for st in portees]
    out, verts, polys, boites, blocs, pts, petits, sans_points = [], [], [], [], [], {}, [], []
    toutes, nolets = [], {}  # boîtes de tous les symboles ; chiffres de n-olet -> (boîte, portée)
    traits = []  # hampes tracées comme des traits (pas des contours) : un bout de ligature qui en touche une n'est pas un silence
    for d in tracés:
        if d.get('fill') is None:
            traits += [((x[1].x + x[2].x) / 2, min(x[1].y, x[2].y), max(x[1].y, x[2].y)) for x in d['items']
                       if x[0] == 'l' and abs(x[1].x - x[2].x) < 0.25 and abs(x[1].y - x[2].y) > 2]
            continue
        if len(d['items']) < 1:
            continue
        ym = (d['rect'].y0 + d['rect'].y1) / 2
        st = portees[min(range(len(portees)), key=lambda i: abs(ym - milieux[i]))]
        sp = st.sp
        groupes = _symboles(d, sp)
        if len(groupes) > 1:
            # un tracé est souvent un caractère de police mis en contours : reconnu d'un bloc, un symbole fait de
            # morceaux séparés (carrée de récitation entre ses barres, clé de fa et ses points) l'est comme dans sa police
            b = tuple(f(g[0][i] for g in groupes) for i, f in enumerate((min, min, max, max)))
            if (b[2] - b[0]) < 4 * sp and (b[3] - b[1]) < 9 * sp:
                tout = [c for _, cs in groupes for c in cs]
                rec = bib.reconnait(_forme_contours(b, tout, sp))
                toutes += [g[0] for g in groupes]
                if not (rec and rec[0] and rec[1] < SEUIL) and _cle_ut(b, tout, sp):
                    out.append((0xE05C, float(b[0]), float((b[1] + b[3]) / 2), float(b[2] - b[0]), sp, '(contours)'))
                    boites.append(b)
                    continue
                if rec and rec[0] and rec[1] < SEUIL:
                    code, _, (dx, dy) = rec
                    code = _pause_ou_demi(code, b[1], b[3] - b[1], st)
                    out.append((code, float(b[0] + dx * sp), float(b[1] + dy * sp), float(b[2] - b[0]), sp, '(contours)'))
                    boites.append(b)
                    continue
        for b, cs in groupes:
            l, h = (b[2] - b[0]) / sp, (b[3] - b[1]) / sp
            if l < 0.35 and h > 0.8:
                verts.append(((b[0] + b[2]) / 2, b[1], b[3], sp))
                continue
            if len(cs) == 1 and len(cs[0]) <= 6 and l > 0.8 and h < 4:
                # pause et demi-pause sont aussi des rectangles : à trancher quand toutes les hampes sont connues
                if l < 2 and 0.35 < h < 0.9:
                    blocs.append((b, st))
                    pts[id(b)] = cs[0]
                else:
                    polys.append([pymupdf.Point(x, y) for x, y in cs[0]])
                continue
            if h < 0.15 or l > 12:
                continue
            toutes.append(b)
            fo = _forme_contours(b, cs, sp)
            rec = bib.reconnait(fo)
            if rec and rec[0] in CROCHETS and SEUIL <= rec[1] < 1.25 * SEUIL:
                # crochet d'un dessin un peu différent de ceux de la bibliothèque (elle n'a que quelques doubles
                # crochets) : aucune autre forme n'en est plus proche
                rec = (rec[0], 0.99 * SEUIL, rec[2])
            if _rond(fo, cs, b) and not (rec and rec[0] and rec[1] < SEUIL):
                # petit disque plein : point de prolongation (le point final d'une police de texte a le même dessin,
                # la bibliothèque tranche au hasard ; sa place à droite d'une tête décide ensuite de son rôle)
                rec = (POINT, 0.0, (0.0, fo.h / 2))
            if l < 1.5 and h < 1.5:
                petits.append((b, cs))
            elif 1.5 < h < 9 and l < 4 and (not (rec and rec[0] and rec[1] < SEUIL) or rec[0] in (0xE050, 0xE062)):
                # (clé de sol lue sans son 8, clé de fa sans ses points)
                sans_points.append((b, cs, st, rec[0] if rec and rec[1] < SEUIL else None))
            if rec and rec[0] and rec[1] < SEUIL:
                code, _, (dx, dy) = rec
                code = _pause_ou_demi(code, b[1], b[3] - b[1], st)
                out.append((code, float(b[0] + dx * sp), float(b[1] + dy * sp), float(b[2] - b[0]), sp, '(contours)'))
                boites.append(b)
                if 0xE880 <= code <= 0xE889:
                    nolets[id(out[-1])] = (b, st)
    # clé en plusieurs morceaux (la clé de fa et ses deux points) : on la recompose avant de la reconnaître
    retires = []
    for b, cs, st, code in sans_points:
        sp = st.sp
        # petit chiffre juste sous une clé de sol : clé de sol octaviée
        huit = [p for p in petits if b[1] + 0.75 * (b[3] - b[1]) <= p[0][1] <= b[3] + 0.5 * sp
                and b[0] <= (p[0][0] + p[0][2]) / 2 <= b[2]]
        if huit:
            for i, r in enumerate(out):
                if r[0] == 0xE050 and abs(r[1] - b[0]) < sp and b[1] <= r[2] <= b[3]:
                    out[i] = (0xE052,) + r[1:]
                    retires += [p[0] for p in huit]
            continue
        if code == 0xE050:
            # clé de sol reconnue entière : rien à recomposer (un numéro de mesure posé au-dessus n'en est pas un
            # morceau, la clé recomposée avec lui ressemblerait à la clé octaviée en haut), sauf un 8 juste au-dessus
            dessus = [p for p in petits if b[1] - 1.5 * sp <= p[0][3] <= b[1] + 0.25 * (b[3] - b[1])
                      and b[0] <= (p[0][0] + p[0][2]) / 2 <= b[2]]
            r8 = bib.reconnait(_forme_contours(dessus[0][0], dessus[0][1], sp)) if len(dessus) == 1 else None
            if r8 and r8[0] == 0xE088 and r8[1] < SEUIL:
                for i, r in enumerate(out):
                    if r[0] == 0xE050 and abs(r[1] - b[0]) < sp and b[1] <= r[2] <= b[3]:
                        out[i] = (0xE053,) + r[1:]
                        retires.append(dessus[0][0])
            continue
        pts_ = [p for p in petits if b[0] - 0.2 * sp <= p[0][0] <= b[2] + 1.2 * sp and b[1] - 1.8 * sp <= p[0][1]
                and p[0][3] <= b[3] + 1.8 * sp and not (p[0][3] > b[1] and p[0][1] < b[3] and p[0][2] < b[2])]
        if not pts_:
            continue
        tous = [b] + [p[0] for p in pts_]
        bt = (min(v[0] for v in tous), min(v[1] for v in tous), max(v[2] for v in tous), max(v[3] for v in tous))
        rec = bib.reconnait(_forme_contours(bt, cs + [c for p in pts_ for c in p[1]], sp))
        if rec and 0xE050 <= rec[0] <= 0xE07F and rec[1] < SEUIL:
            dx, dy = rec[2]
            out = [r for r in out if not (0xE050 <= r[0] <= 0xE07F and abs(r[1] - bt[0]) < 3 * sp
                                          and bt[1] - sp <= r[2] <= bt[3] + sp)]  # la clé lue sans ses morceaux
            out.append((rec[0], float(bt[0] + dx * sp), float(bt[1] + dy * sp), float(bt[2] - bt[0]), sp, '(contours)'))
            retires += [p[0] for p in pts_]
    out = [r for r in out if not (r[0] == 0xE1E7 and any(v[0] <= r[1] + 1 and r[1] <= v[2] + 1 and v[1] <= r[2] + 3
                                                         and r[2] <= v[3] + 3 for v in retires))]
    for b, st in blocs:
        sp = st.sp
        if any(b[0] - 0.3 * sp <= v[0] <= b[2] + 0.3 * sp and v[1] - 0.3 * sp <= b[3] and b[1] <= v[2] + 0.3 * sp
               and v[2] - v[1] > 0.8 * sp for v in verts + traits):
            polys.append([pymupdf.Point(x, y) for x, y in pts[id(b)]])  # une hampe la touche : ligature
        elif _sur_une_ligne(b, st):
            # (un rectangle loin de toute ligne, barre d'une lettre du titre ou trait de texte, n'est pas un silence)
            code = _pause_ou_demi(0xE4E3, b[1], b[3] - b[1], st)
            ligne = (b[1] + b[3]) / 2  # à la manière SMuFL, l'origine est sur la ligne touchée
            ys = [st.top + i * sp for i in range(5)]
            y = min(ys, key=lambda v: abs(v - ligne))
            out.append((code, float(b[0]), float(y), float(b[2] - b[0]), sp, '(contours)'))
    def seul(b, st):
        """Chiffre de n-olet en contours : seul sur sa ligne de base (« 3. » d'un couplet, numéro de mesure à deux
        chiffres ont des voisins), et pas au début de la portée (numéro de mesure au-dessus de la clé)."""
        return b[0] > st.x0 + 5 * st.sp and not any(
            c is not b and abs(c[3] - b[3]) < 0.3 * st.sp and c[0] - st.sp < b[2] and b[0] < c[2] + st.sp for c in toutes)
    out = [r for r in out if id(r) not in nolets or seul(*nolets[id(r)])]
    page._verts_glyphes = _enchaine(verts)
    page._polys_glyphes = polys
    page._boites_glyphes = boites
    return out
