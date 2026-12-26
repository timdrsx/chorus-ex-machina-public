"""Lettres d'une police sans table de caractères, reconnues par le dessin de leurs glyphes.

Certains PDF écrivent une partie du texte (souvent les lettres accentuées, parfois des paroles entières) dans une
police intégrée sans correspondance vers Unicode : le code lu n'est qu'un numéro de glyphe (« à » lu « 1 »). Le
dessin du glyphe, lui, est dans la police : on le compare aux lettres de polices courantes (`lettres_ref.npz`),
image dans sa boîte (traits ramenés à une même épaisseur), distance de chanfrein, position par rapport à la ligne
de base, morceaux et trous ; les hauteurs sont aussi comparées à celles de la police elle-même (minuscules, hampes,
capitales), deux glyphes d'une police ne prennent pas la même lettre, et la casse est rendue cohérente dans le mot.
Banc (essais/banc_lettres.py, polices lisibles de la base, texte caché) : 98 % des lettres retrouvées sur le jeu de
réglage, 99 % sur le jeu de contrôle.
"""
import io
import os
import re
from pathlib import Path

import numpy as np

from . import cession

REF = Path(__file__).with_name('lettres_ref.npz')
LETTRES = ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
           "àâäáãåçéèêëíìîïñóòôöõúùûüýÿœæÀÂÄÁÇÉÈÊËÍÎÏÑÓÔÖÚÙÛÜŒÆß"
           "0123456789,.;:!?'’«»\"-()ﬁﬂ/&#")
# lettres rares dans les paroles (français, latin, italien, espagnol, allemand) : retenues seulement si nettes
RARES = set("åãõòóìíúÿýñäöÁÍÓÚÑÄÖßæÆ")
# capitale, minuscule et chiffre de même dessin : départagés par le reste du mot (minuscules, capitales, chiffres)
SOSIES = [set(g) for g in ('Il1', 'Oo0', 'Ss5', 'Zz', 'B8', 'Cc', 'Vv', 'Ww', 'Xx', 'Uu', 'Pp', 'Kk', 'Yy')]
BAS, HAUT, CAPS = set("acemnorsuvwxzç"), set("bdfhkl"), set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
N = 20  # côté de l'image comparée
TRAIT = 0.08  # épaisseur de trait commune (em)
SEUIL = 0.5  # au-delà, le glyphe ne ressemble à aucune lettre : laissé illisible


def _pen():
    from fontTools.pens.basePen import BasePen

    class Pen(BasePen):
        """Contours aplatis en polygones (courbes échantillonnées)."""
        def __init__(self, gs):
            super().__init__(gs)
            self.polys, self.cur = [], []

        def _moveTo(self, p):
            self._ferme()
            self.cur = [p]

        def _lineTo(self, p):
            self.cur.append(p)

        def _curveToOne(self, p1, p2, p3):
            p0 = self.cur[-1]
            for t in np.linspace(0, 1, 9)[1:]:
                u = 1 - t
                self.cur.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                                 u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))

        def _closePath(self):
            self._ferme()

        def _endPath(self):
            self._ferme()

        def _ferme(self):
            if len(self.cur) >= 3:
                self.polys.append(self.cur)
            self.cur = []
    return Pen


class Police:
    """Contours d'une police intégrée (CFF nu ou CID, TrueType, OpenType) par numéro de glyphe, en em."""
    def __init__(self, buf):
        self.tt = None
        if buf[:4] in (b'\x00\x01\x00\x00', b'OTTO', b'true'):
            from fontTools.ttLib import TTFont
            self.tt = TTFont(io.BytesIO(buf), lazy=True)
            self.upm = self.tt['head'].unitsPerEm
            self.ordre = self.tt.getGlyphOrder()
            self.gs = self.tt.getGlyphSet()
        else:
            from fontTools.cffLib import CFFFontSet
            c = CFFFontSet()
            c.decompile(io.BytesIO(buf), None)
            top = c[c.fontNames[0]]
            self.gs = top.CharStrings
            self.cid = hasattr(top, 'ROS')
            self.upm = 1 / top.FontMatrix[0] if hasattr(top, 'FontMatrix') else 1000
            self.ordre = list(top.charset)

    def _glyphe(self, gid):
        # police CID : le numéro lu est le CID (« cid00049 ») ; sinon, l'indice du glyphe
        nom = f'cid{gid:05d}' if self.tt is None and self.cid else self.ordre[gid] if gid < len(self.ordre) else None
        return nom if nom in self.gs else None

    def a(self, gid):
        """Le glyphe existe-t-il (même sans dessin, comme une espace) ?"""
        return self._glyphe(gid) is not None

    def avance(self, gid):
        """Avance du glyphe dans la police (millièmes d'em), ou None."""
        nom = self._glyphe(gid)
        if nom is None:
            return None
        try:
            if self.tt is not None:
                return self.tt['hmtx'][nom][0] / self.upm * 1000
            from fontTools.pens.basePen import NullPen
            cs = self.gs[nom]
            cs.draw(NullPen())
            return cs.width / self.upm * 1000 if cs.width is not None else None
        except Exception:  # noqa: BLE001
            return None

    def contours(self, gid):
        p = _pen()(self.gs)
        try:
            nom = self._glyphe(gid)
            if nom is None:
                return None
            self.gs[nom].draw(p)
        except Exception:  # noqa: BLE001  (glyphe absent ou mal formé)
            return None
        return [[(x / self.upm, y / self.upm) for x, y in c] for c in p.polys] or None


def remplit(polys, W):
    """Image W×W des polygones (en pixels), remplissage par enroulement non nul : des contours qui se chevauchent
    restent pleins. (Tous les côtés d'un coup : mêmes calculs, côté par côté, que la version en boucle.)"""
    D = np.zeros((W, W + 1))
    ys = np.arange(W) + 0.5
    a = [np.asarray(c, float) for c in polys]
    if not a:
        return np.zeros((W, W), bool)
    p = np.concatenate(a)
    q = np.concatenate([np.roll(c, -1, axis=0) for c in a])
    xa, ya, xb, yb = p[:, 0], p[:, 1], q[:, 0], q[:, 1]
    garde = ya != yb
    xa, ya, xb, yb = xa[garde], ya[garde], xb[garde], yb[garde]
    lo, hi = np.minimum(ya, yb), np.maximum(ya, yb)
    # lignes candidates de chaque côté (un peu large), puis le même test que côté par côté
    r0 = np.clip(np.floor(lo - 0.5).astype(np.int64) - 1, 0, W)
    r1 = np.clip(np.ceil(hi - 0.5).astype(np.int64) + 1, 0, W)
    # np.intp : sous WASM 32 bits (navigateur, Pyodide), np.repeat refuse des répétitions en int64
    n = np.maximum(r1 - r0, 0).astype(np.intp)
    cote = np.repeat(np.arange(len(lo)), n)
    rows = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n) + np.repeat(r0, n)
    dans = (ys[rows] >= lo[cote]) & (ys[rows] < hi[cote])
    rows, cote = rows[dans], cote[dans]
    xi = xa[cote] + (ys[rows] - ya[cote]) * (xb[cote] - xa[cote]) / (yb[cote] - ya[cote])
    np.add.at(D, (rows, np.clip(np.ceil(xi - 0.5), 0, W).astype(int)), np.where(yb[cote] > ya[cote], 1, -1))
    return np.cumsum(D, axis=1)[:, :W] != 0


def descripteur(polys):
    """{im : image N×N dans la boîte du glyphe, geo : bas, haut, largeur, hauteur (em, ligne de base à 0) et
    rapport largeur/hauteur, topo : morceaux séparés et trous}."""
    from scipy import ndimage
    if not polys:
        return None
    pts = np.array([q for c in polys for q in c])
    (x0, y0), (x1, y1) = pts.min(0), pts.max(0)
    w, h = max(x1 - x0, 1e-3), max(y1 - y0, 1e-3)
    W = 4 * N
    k = W / max(w, h)
    img = remplit([[((x - x0) * k + (W - w * k) / 2, (y1 - y) * k + (W - h * k) / 2) for x, y in c] for c in polys], W)
    gros = np.pad(img, 1)
    if h > 0.25 and img.any():
        # même épaisseur de trait pour toutes les graisses (le trait d'un « e » maigre disparaîtrait sinon)
        bord = gros & ~ndimage.binary_erosion(gros)
        trait = 2 * gros.sum() / max(1, bord.sum())  # épaisseur moyenne, en pixels
        n = int(round((TRAIT * k - trait) / 2))
        if n > 0:
            img = ndimage.binary_dilation(img, iterations=n)
        elif n < 0:
            fin = ndimage.binary_erosion(img, iterations=-n)
            img = fin if fin.sum() > 0.3 * img.sum() else img
    mini = max(4, 0.01 * gros.sum())
    lab, _ = ndimage.label(gros)
    morceaux = int((np.bincount(lab.ravel())[1:] >= mini).sum())
    fond, _ = ndimage.label(~gros)
    tf = np.bincount(fond.ravel())
    trous = sum(1 for i in range(1, len(tf)) if i != fond[0, 0] and tf[i] >= mini)
    return {'im': img.reshape(N, 4, N, 4).mean((1, 3)), 'geo': np.array([y0, y1, w, h, w / h]),
            'topo': np.array([morceaux, trous])}


class Bibliotheque:
    def __init__(self, ch, im, geo, topo):
        self.ch, self.im, self.geo, self.topo = list(ch), im, geo, topo
        self.encre = im > 0.5
        self.dist = np.stack([_distances(e.reshape(N, N)).ravel() for e in self.encre])
        # mêmes calculs en produits de matrices (bien plus rapides que les masques) : texte en contours, page entière
        self._encre = self.encre.astype(np.float64)
        self._n_encre = np.maximum(1, self.encre.sum(1))
        self._images = {}

    def _image(self, im):
        """Partie des scores qui ne dépend que de l'image (le gros du calcul), gardée : le même dessin revient d'une
        page à l'autre (texte en contours), souvent à une autre taille ou sur une autre base mais avec la même image."""
        cle = im.tobytes()
        if cle not in self._images:
            if len(self._images) > 20000:
                self._images.clear()  # le serveur tourne longtemps : la mémoire reste bornée
            # chanfrein : distance moyenne (en côtés d'image) de l'encre de l'un à l'encre de l'autre, dans les deux sens
            e = im.ravel() > 0.5
            ch = ((self.dist @ e.astype(np.float64) / e.sum() if e.any() else 1.0)  # (en réels : même produit, plus vite)
                  + self._encre @ _distances(e.reshape(N, N)).ravel() / self._n_encre) / N
            # écart des images par paquets de lignes (un grand tableau temporaire coûte plus cher que le calcul) ;
            # valeurs multiples de 1/16, exactes en float32
            q = im.ravel().astype(np.float32)
            dim, tampon, uns = np.empty(len(self.im), np.float32), np.empty((256, N * N), np.float32), np.ones(N * N, np.float32)
            for i in range(0, len(self.im), 256):
                x = self.im[i:i + 256]
                b = np.subtract(x, q, out=tampon[:len(x)])
                dim[i:i + 256] = np.abs(b, out=b) @ uns
            dim = dim / np.float64(N * N)
            self._images[cle] = dim + CHANFREIN * ch
        return self._images[cle]

    @classmethod
    def construit(cls):
        """Lettres de polices courantes : celles de MuPDF (Helvetica, Times, Courier) et, si présentes, quelques
        polices de Windows ; chacune aussi penchée, pour l'italique."""
        import pymupdf
        bufs = [pymupdf.Font(n).buffer for n in ('helv', 'tiro', 'cour', 'hebo', 'tibo', 'hebi', 'tiit')]
        for f in ('arial', 'times', 'georgia', 'calibri', 'verdana', 'segoeui', 'cambria', 'tahoma', 'garamond',
                  'arialbd', 'timesbd', 'timesi', 'ariali'):
            p = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / f'{f}.ttf'
            if p.exists():
                bufs.append(p.read_bytes())
        ref = []
        for buf in bufs:
            try:
                P = Police(buf)
            except Exception:  # noqa: BLE001
                continue
            f = pymupdf.Font(fontbuffer=buf)
            for ch in LETTRES:
                g = f.has_glyph(ord(ch))
                cc = P.contours(g) if g else None
                for pente in (0, 0.2):
                    d = descripteur([[(x + pente * y, y) for x, y in c] for c in cc] if cc else None)
                    if d is not None:
                        ref.append((ch, d))
        return cls([c for c, _ in ref], np.stack([d['im'].ravel() for _, d in ref]),
                   np.stack([d['geo'] for _, d in ref]), np.stack([d['topo'] for _, d in ref]))

    @classmethod
    def charge(cls, chemin=REF):
        z = np.load(chemin)
        return cls(z['ch'], z['im'].astype(np.float32) / 16, z['geo'], z['topo'])

    def enregistre(self, chemin=REF):
        np.savez_compressed(chemin, ch=np.array(self.ch), im=np.round(self.im * 16).astype(np.uint8), geo=self.geo,
                            topo=self.topo.astype(np.uint8))

    def scores(self, d):
        """Meilleur score (distance) de chaque lettre proche."""
        g = self.geo
        dg = np.abs(g[:, 0] - d['geo'][0]) + np.abs(g[:, 1] - d['geo'][1]) + 0.2 * np.abs(np.log(g[:, 4] / d['geo'][4]))
        s = (self._image(d['im']) + 0.5 * dg
             + 0.1 * np.abs(self.topo - d['topo']).sum(1))
        out = {}
        for i in np.argsort(s)[:150]:
            out.setdefault(self.ch[i], float(s[i]) + (0.04 if self.ch[i] in RARES else 0))
        return out


def _distances(encre):
    """Distance de chaque case à la case d'encre la plus proche."""
    from scipy import ndimage
    return ndimage.distance_transform_edt(~encre) if encre.any() else np.full(encre.shape, float(N))


CHANFREIN = 3.0

_BIB = []


def bibliotheque():
    if not _BIB:
        _BIB.append(Bibliotheque.charge() if REF.exists() else Bibliotheque.construit())
    return _BIB[0]


LANGUE = Path(__file__).with_name('lettres_langue.json')


def _forme(t):
    """Texte ramené à ce que juge le modèle de langue : minuscules, lettres et apostrophe."""
    import unicodedata
    t = unicodedata.normalize('NFC', t.lower().replace('’', "'").replace('ﬁ', 'fi').replace('ﬂ', 'fl'))
    return ''.join(c for c in t if c.isalpha() or c == "'")


class Langue:
    """Trigrammes de lettres des paroles (syllabes), appris sur des PDF lisibles (essais/banc_lettres.py langue) :
    « le » est plus vraisemblable que « fe », « ky » que « kç »."""
    def __init__(self, comptes):
        self.c = comptes
        self.n = max(1, sum(v for k, v in comptes.items() if len(k) == 1))
        self._couts = {}

    @classmethod
    def apprend(cls, syllabes):
        from collections import Counter
        c = Counter()
        for s in syllabes:
            s = '^' + _forme(s) + '$'
            if len(s) < 3:
                continue
            for i in range(len(s)):
                for k in (1, 2, 3):
                    if i + k <= len(s):
                        c[s[i:i + k]] += 1
        return cls({k: v for k, v in c.items() if v >= 2})

    def enregistre(self, chemin=LANGUE):
        import json
        chemin.write_text(json.dumps(self.c, ensure_ascii=False, sort_keys=True), encoding='utf-8')

    @classmethod
    def charge(cls, chemin=LANGUE):
        import json
        return cls(json.loads(chemin.read_text(encoding='utf-8')))

    def cout(self, t):
        """-log P du texte (lettres seules), lettre par lettre : trigramme, bigramme, unigramme mêlés. Gardé : le
        départage des glyphes hésitants redemande les mêmes mots à chaque essai."""
        if t not in self._couts:
            if len(self._couts) > 50000:
                self._couts.clear()  # le serveur tourne longtemps : la mémoire reste bornée
            self._couts[t] = self._cout(t)
        return self._couts[t]

    def _cout(self, t):
        s = '^' + _forme(t) + '$'
        if len(s) < 3:
            return 0.0
        out = 0.0
        for i in range(1, len(s)):
            c = s[i]
            p = 0.1 * (self.c.get(c, 0) + 0.5) / self.n
            p += 0.3 * self.c.get(s[i - 1] + c, 0) / max(1, self.c.get(s[i - 1], 0))
            if i >= 2:
                p += 0.6 * self.c.get(s[i - 2:i + 1], 0) / max(1, self.c.get(s[i - 2:i], 0))
            out -= np.log(p)
        return float(out)


_LANGUE = []


def langue():
    if not _LANGUE:
        _LANGUE.append(Langue.charge() if LANGUE.exists() else None)
    return _LANGUE[0]


MOTS = Path(__file__).with_name('lettres_mots.json')
VOYELLES = '[aeiouyàâäáãåéèêëíìîïóòôöõúùûüýÿœæ]'


def morceaux_de_mot(t):
    """Mot ramené à ce que juge la liste de mots, coupé après les apostrophes (« l'amour » -> « l' », « amour »)."""
    return [m for m in re.split(r"(?<=')", _forme(t)) if m.strip("'")]


class Mots:
    """Mots des paroles (syllabes réunies par les traits d'union) et leur fréquence, appris sur des PDF lisibles
    (essais/banc_lettres.py langue), sans ordre ni texte suivi : « la » est un mot, « ta » aussi mais plus rare,
    « reccueittement » n'en est pas un."""
    def __init__(self, comptes):
        self.c = comptes
        self.n = max(1, sum(comptes.values()))

    @classmethod
    def apprend(cls, mots):
        from collections import Counter
        c = Counter(m for t in mots for m in morceaux_de_mot(t))
        # (un morceau sans voyelle n'est pas un mot chanté, sauf élidé : « b », « n » restes de « b.f. », « n'a »)
        return cls({k: v for k, v in c.items() if v >= 2 and (k.endswith("'") or re.search(VOYELLES, k))})

    def enregistre(self, chemin=MOTS):
        import json
        chemin.write_text(json.dumps(self.c, ensure_ascii=False, sort_keys=True), encoding='utf-8')

    @classmethod
    def charge(cls, chemin=MOTS):
        import json
        return cls(json.loads(chemin.read_text(encoding='utf-8')))

    def cout(self, t, lg):
        """Gain d'un mot connu sur les trigrammes, en nats (négatif ; 0 pour un mot inconnu) : chaque morceau vaut
        -log(1 + P(mot) / P(trigrammes)). Un mot long et fréquent (« gloire ») gagne beaucoup ; un mot court que les
        trigrammes jugent déjà vraisemblable (« la », un bout de mot « lé ») presque rien. Une seule lettre n'est pas
        jugée : souvent une syllabe seule (« â-me » quand le trait d'union est dessiné), pas le mot « à »."""
        out = 0.0
        for m in morceaux_de_mot(t):
            if len(m.strip("'")) > 1 and m in self.c:
                out -= float(np.logaddexp(0.0, np.log(self.c[m] / self.n) + lg.cout(m)))
        return out


_MOTS = []


def liste_de_mots():
    if not _MOTS:
        _MOTS.append(Mots.charge() if MOTS.exists() else None)
    return _MOTS[0]


def mots_lies(lignes, tiret):
    """Lignes de jetons (suites de glyphes ou lettres sans blanc), de gauche à droite -> mots, chacun une liste de
    syllabes : syllabes réunies par les traits d'union, dans un jeton (« glo-ri-a ») ou d'un jeton à l'autre
    (« glo - ri - a »). tiret(x) : le glyphe ou la lettre x est-il un trait d'union ?"""
    out = []
    for ligne in lignes:
        mot_, syl, lie = [], [], False
        for jeton in ligne:
            for x in [None] + list(jeton):  # None : le blanc avant le jeton
                if x is None or tiret(x):
                    if syl:
                        mot_.append(syl)
                        syl = []
                    lie = lie or x is not None
                    continue
                if not syl:
                    # début de syllabe : le mot continue seulement après un trait d'union
                    if mot_ and not lie:
                        out.append(mot_)
                        mot_ = []
                    lie = False
                syl.append(x)
        if syl:
            mot_.append(syl)
        if mot_:
            out.append(mot_)
    return out


def _lignes_de_lettres(page, garder, illisible, police_de, tables, tol=1.0, colle=0.15):
    """Lignes de jetons de la page, pour réunir les syllabes en mots : chaque caractère des polices que garder
    accepte, rangé par ligne de base puis de gauche à droite ; un jeton s'arrête à un blanc ou à un écart (deux
    polices côte à côte font un seul mot : « â » sans table de caractères et « me » lisible). -> {police : lignes},
    un caractère de la police étant son numéro de glyphe, un autre sa lettre (la plus ressemblante s'il est
    illisible), None si inconnue. police_de : {origine arrondie d'un caractère illisible : (police, glyphe)}. Un trait d'union dessiné (MuseScore, Finale : un petit trait, pas un caractère) y est
    un « - » : sans lui, « e - lei - son » fait trois mots, et rien ne dit que « fei » est faux."""
    from . import texte_pdf
    cars = []
    for t in texte_pdf.trace_texte(page):
        if not garder(t['font']):
            continue
        for c in t['chars']:
            g = police_de.get((round(c[2][0], 1), round(c[2][1], 1)))
            if not illisible(c[0]):
                x = chr(c[0])
            else:
                x = g if g is None or tables[g[0]].get(g[1]) else ' '
            cars.append((c[2][1], c[3][0], c[3][2], t['size'], x))
    lignes = []
    for y, x0, x1, taille, x in sorted(cars, key=lambda v: (v[0], v[1])):
        if lignes and y - lignes[-1][0] <= tol:
            lignes[-1][1].append((x0, x1, taille, x))
        else:
            lignes.append((y, [(x0, x1, taille, x)]))
    for tx, ty in texte_pdf.petits_traits(page):
        # à mi-hauteur des minuscules, entre deux caractères de la ligne (plus bas : trait de mélisme)
        for y, ligne in lignes:
            if (any(v[1] <= tx + 1 and 0.12 * v[2] <= y - ty <= 0.5 * v[2] for v in ligne)
                    and any(v[0] >= tx - 1 for v in ligne)):
                ligne.append((tx, tx, ligne[0][2], '-'))
                break
    out = {}
    for xref in tables:
        def lettre(x):
            if isinstance(x, tuple):
                if x[0] == xref:
                    return x[1]
                s = tables[x[0]].get(x[1])
                return min(s, key=s.get) if s else None
            return x
        lx = []
        for _, ligne in lignes:
            jetons, prec = [], None
            for x0, x1, taille, x in sorted(ligne, key=lambda v: v[0]):
                v = lettre(x)
                if v is not None and isinstance(v, str) and v.isspace():
                    prec = None
                    continue
                if prec is None or x0 - prec > colle * taille:
                    jetons.append([])
                jetons[-1].append(v)
                prec = x1
            lx.append(jetons)
        out[xref] = lx
    return out


def ajuste_police(bib, descs, deplace=True):
    """{gid: descripteur} d'une même police -> {gid: {lettre: score}}, les hauteurs comparées aussi à celles de la
    police (minuscules, hampes, capitales), mesurées sur ses lettres reconnues sans hésitation. deplace : deux glyphes
    ne prennent jamais la même lettre (vrai d'une police ; pas des dessins refaits à partir de contours, où une même
    lettre peut avoir deux dessins voisins)."""
    sc = {g: bib.scores(d) for g, d in descs.items()}

    def hauteur(classe):
        v = []
        for g, s in sc.items():
            o = sorted(s.items(), key=lambda kv: kv[1])
            if o and o[0][0] in classe and (len(o) < 2 or o[1][1] - o[0][1] > 0.02):
                v.append(descs[g]['geo'][1])
        return float(np.median(v)) if len(v) >= 2 else None
    h = {'bas': hauteur(BAS), 'haut': hauteur(HAUT), 'caps': hauteur(CAPS)}
    out = {}
    for g, s in sc.items():
        y1 = descs[g]['geo'][1]
        t = {}
        for ch, v in s.items():
            cl = 'bas' if ch in BAS else 'haut' if ch in HAUT else 'caps' if ch in CAPS else None
            t[ch] = v + (abs(y1 - h[cl]) if cl and h[cl] is not None else 0)
        out[g] = t
    return _une_lettre_par_glyphe(out, deplace=deplace)


def _une_lettre_par_glyphe(sc, marge=0.15, marge_deplace=0.25, deplace=True):
    """Dans une police, deux glyphes ne dessinent pas la même lettre : affectation de coût total minimal (un « D »
    rond ne devient pas « O » si le vrai « O » est là). Une lettre n'est imposée que proche du meilleur score."""
    from scipy.optimize import linear_sum_assignment
    gids = [g for g, s in sc.items() if s]
    if len(gids) < 2:
        return sc
    chars = sorted({ch for g in gids for ch in sc[g]})
    cout = np.full((len(gids), len(chars)), 9.0)
    for i, g in enumerate(gids):
        for j, ch in enumerate(chars):
            if ch in sc[g]:
                cout[i, j] = sc[g][ch]
    lignes, cols = linear_sum_assignment(cout)
    meilleurs = {g: min(sc[g], key=sc[g].get) for g in gids}
    attribue = {chars[j]: gids[i] for i, j in zip(lignes, cols)}
    for i, j in zip(lignes, cols):
        g, ch = gids[i], chars[j]
        s, m, mch = sc[g], min(sc[g].values()), meilleurs[g]
        # sa meilleure lettre (minuscule) revient à un autre glyphe qui lui ressemble nettement mieux (un « a » à un
        # étage, pris pour un « o », quand le vrai « o » est là) : elle lui est retirée (pas pour « l », « I », « 1 »,
        # que la casse et le reste du mot départagent), et la lettre attribuée est imposée si elle reste assez proche
        # (le modèle de langue départage ensuite les lettres hésitantes)
        autre = attribue.get(mch)
        retire = (deplace and mch.islower() and mch != 'l' and autre is not None and autre != g
                  and meilleurs[autre] == mch and sc[autre][mch] < s[mch] - JUMEAUX
                  and not _sosie_possible(sc[autre], mch))
        if retire:
            # (il reste une lettre : les signes s'éloignent aussi)
            for c in s:
                if c == mch or not c.isalnum():
                    s[c] += DEPLACE
        if ch in s and ch.isalnum() and s[ch] > m and s[ch] - m < (marge_deplace if retire else marge):
            s[ch] = m - 1e-3
    return sc


def _sosie_possible(s, ch, ecart=0.1):
    """Le glyphe aux scores s peut-il être un sosie de ch (« 0 » pour « O », « I » pour « l ») ? Alors deux glyphes
    peuvent légitimement être lus ch par la forme : la casse et le reste du mot les départagent (mot)."""
    g = next((g for g in SOSIES if ch in g), ())
    return any(c != ch and c in s and s[c] - s[ch] < ecart for c in g)


JUMEAUX = 0.03  # deux glyphes aussi ressemblants à une lettre : doublon possible, aucun n'en est privé
DEPLACE = 0.5  # pénalité de la lettre retirée à un glyphe


HESITE = 0.25  # écart de forme sous lequel le modèle de langue peut départager deux lettres
POIDS_LANGUE = 0.01  # poids du coût de langue (-log P moyen des mots du glyphe) face au score de forme


def _selon_la_langue(tab, mots, lg, tours=2, lies=None, deplace=True):
    """Glyphes hésitants d'une police ({gid: {lettre: score}}) : la lettre qui, ajoutée à son score de forme,
    rend le plus vraisemblables les mots où le glyphe paraît (« e-fe-i-son » -> « e-le-i-son »). lies : mots
    entiers (syllabes réunies par les traits d'union, mots_lies), jugés aussi sur la liste de mots (« la » plutôt que
    « ta », « tel » plutôt que « tet »). deplace : deux glyphes d'une police ne finissent pas sur la même minuscule
    (_doublons)."""
    choix = {g: min(s, key=s.get) for g, s in tab.items() if s}
    # seulement entre lettres : un chiffre ou un signe reste ce que dit le dessin
    hesitants = {g: [c for c, v in tab[g].items() if v - tab[g][choix[g]] < HESITE and c.isalpha()]
                 for g in choix if choix[g].isalpha()}
    hesitants = {g: cs for g, cs in hesitants.items() if len(cs) > 1}
    if not hesitants:
        return
    from collections import Counter
    uniques = Counter(tuple(m) for m in mots)
    ou = {g: [(m, n) for m, n in uniques.items() if g in m] for g in hesitants}

    lex = liste_de_mots() if lies else None
    ou_mots = {}
    if lex is not None:
        entiers = Counter(tuple(x for s in m for x in s) for m in lies)
        ou_mots = {g: [(m, n) for m, n in entiers.items() if g in m] for g in hesitants}

    def texte(m):
        return ''.join(x if isinstance(x, str) else choix.get(x, '') for x in m)

    def cout_mots(g):
        if not ou_mots.get(g):
            return 0.0
        return sum(n * lex.cout(texte(m), lg) for m, n in ou_mots[g]) / sum(n for _, n in ou_mots[g])
    def cout(g, c):
        choix[g] = c
        return tab[g][c] + POIDS_LANGUE * (sum(n * lg.cout(texte(m)) for m, n in ou[g]) / sum(n for _, n in ou[g])
                                           + cout_mots(g))
    for _ in range(tours):
        for g, cs in hesitants.items():
            choix[g] = min(cs, key=lambda c: cout(g, c))
    if deplace:
        _doublons(tab, choix, hesitants, cout)
    for g in hesitants:
        s = tab[g]
        m = min(s.values())
        if s[choix[g]] > m:
            s[choix[g]] = m - 1e-3


def _doublons(tab, choix, hesitants, cout):
    """Deux glyphes d'une police lus la même minuscule, l'un nettement plus ressemblant (JUMEAUX) : l'autre prend sa
    meilleure lettre hésitante restante, forme et langue réunies (« l » à pied de Proxima Nova lu « t » quand le vrai
    « t » est là). Pas pour les sosies (l, I, 1 ; o, O, 0…), que la casse et le reste du mot départagent."""
    for c in sorted({c for c in choix.values() if c.islower() and c != 'l'}):
        gs = [g for g in choix if choix[g] == c]
        if len(gs) < 2:
            continue
        meilleur = min(gs, key=lambda g: tab[g][c])
        if _sosie_possible(tab[meilleur], c):
            continue
        for g in gs:
            if g == meilleur or g not in hesitants or tab[g][c] - tab[meilleur][c] < JUMEAUX:
                continue
            # (une lettre déjà prise par un glyphe qui lui ressemble nettement mieux n'est pas une solution)
            prises = {choix[o] for o in choix if o != g and tab[o].get(choix[o], 9) < tab[g].get(choix[o], 9) - JUMEAUX}
            alts = [x for x in hesitants[g] if x != c and x not in prises]
            if alts:
                choix[g] = min(alts, key=lambda x: cout(g, x))


GENRES = ('maj', 'min', 'chiffre')  # départage des genres à égalité dans un mot (le meilleur ordre au réglage)


def _genre(ch):
    return 'chiffre' if ch.isdigit() else 'maj' if ch.isupper() else 'min' if ch.islower() else None


def _sosies_selon_la_langue(t, cands, groupe):
    """Mot fait seulement de sosies (« ll », « Il », « lI ») : les lettres de même dessin que le modèle de langue
    rend le plus vraisemblables (« Il »)."""
    lg = langue()
    if lg is None or len(t) < 2 or any(g is None for g in groupe) or len(t) > 6:
        return t
    import itertools
    alts = [[t[i]] + [ch for ch in g if ch != t[i] and ch.isalpha() and ch in cands[i]
                      and cands[i][ch] - cands[i][t[i]] < 0.1] for i, g in enumerate(groupe)]
    if all(len(a) == 1 for a in alts):
        return t
    def casse(m):
        # tout en capitales, tout en minuscules, ou une capitale en tête
        return all(c.isupper() for c in m) or all(c.islower() for c in m[1:])
    combis = [m for m in itertools.product(*alts) if casse(m)]
    if not combis:
        return t
    meilleur = min(combis, key=lambda m: lg.cout(''.join(m)))
    return list(meilleur) if lg.cout(''.join(meilleur)) < lg.cout(''.join(t)) else t


def _sans_signe_impossible(t, cands, marge=0.3):
    """Un signe à une place où il ne peut pas être, dans un mot (« )e » pour « Je », « g/oire » pour « gloire ») : la
    lettre la plus ressemblante, si elle est assez proche."""
    for i, ch in enumerate(t):
        apres = t[i + 1] if i + 1 < len(t) else ''
        avant = t[i - 1] if i > 0 else ''
        if (ch == ')' and i == 0 and apres.isalpha()) or (ch == '/' and avant.islower() and apres.islower()):
            alt = [c for c in cands[i] if c.isalpha() and cands[i][c] - cands[i][ch] < marge]
            if alt:
                t[i] = min(alt, key=cands[i].get)
    return t


def mot(cands):
    """[{lettre: score}] d'un mot -> lettres ; un sosie (l, I, 1 ; o, O, 0…) prend le genre des lettres sûres du
    mot (« Ie » -> « le », « COMPOSlTEUR » -> « COMPOSITEUR », « IO » -> « 10 »)."""
    t = _sans_signe_impossible([min(c, key=c.get) if c else ' ' for c in cands], cands)
    groupe = [next((g for g in SOSIES if ch in g), None) for ch in t]
    # genre des lettres sûres, hors la première (capitale d'un mot en minuscules : « Al-le-lu-ia »)
    genres = [_genre(ch) for i, (ch, g) in enumerate(zip(t, groupe)) if i > 0 and g is None and _genre(ch)]
    if len(t) > 1 and t[1] in "'’" and groupe[0] is SOSIES[0]:
        genres = ['min']  # élision : « l'Esprit »
    if not genres:
        # « 1. », « 2) » : numéro de couplet
        if len(t) > 1 and t[-1] in '.)' and all(g is not None for g in groupe[:-1]):
            genres = ['chiffre']
        else:
            return _sosies_selon_la_langue(t, cands, groupe)
    # (à égalité, dans l'ordre de GENRES : l'ordre d'un ensemble changeait d'un lancement à l'autre)
    voulu = max(GENRES, key=lambda g: (genres.count(g), -GENRES.index(g)))
    if groupe[0] is SOSIES[0] and voulu == 'min' and len(t) > 1 and t[1] not in 'lI1':
        t[0] = 'l'  # « le », « la », « l'A » ; mais « Il », « Ils »
    for i, g in enumerate(groupe):
        # en tête de mot, une capitale reste possible (« Il », « Ouvre ») : on garde ce que dit le dessin
        if g is None or _genre(t[i]) == voulu or (i == 0 and voulu == 'min' and _genre(t[i]) == 'maj'):
            continue
        alt = [ch for ch in g if _genre(ch) == voulu and ch in cands[i] and cands[i][ch] - cands[i][t[i]] < 0.1]
        if alt:
            t[i] = alt[0]
    return t


def _largeurs(doc, xref):
    """Largeurs déclarées dans le PDF (millièmes d'em) par numéro de glyphe (police composite), et largeur par
    défaut."""
    o = doc.xref_object(xref)
    m = re.search(r'/DescendantFonts\s*\[\s*(\d+) 0 R', o)
    if m:
        d = doc.xref_object(int(m.group(1)))
        dw = re.search(r'/DW\s+([\d.]+)', d)
        out = {}
        w = re.search(r'/W\s*\[(.*?)\]\s*(/|>>)', d, re.S)
        toks = re.findall(r'\[|\]|[\d.]+', w.group(1)) if w else []
        i = 0
        try:
            while i < len(toks):
                a = int(float(toks[i]))
                if toks[i + 1] == '[':
                    j = i + 2
                    while toks[j] != ']':
                        out[a] = float(toks[j])
                        a, j = a + 1, j + 1
                    i = j + 1
                else:
                    for c in range(a, int(float(toks[i + 1])) + 1):
                        out[c] = float(toks[i + 2])
                    i += 3
        except (IndexError, ValueError):
            pass
        return out, float(dw.group(1)) if dw else 1000.0
    return None, None  # police simple : /Widths est rangé par code, pas par glyphe ; la police elle-même le dira


def _avance(P, W, dw, gid):
    """Avance d'un glyphe : celle de la police elle-même (le numéro lu est celui du glyphe), sinon celle déclarée
    dans le PDF (rangée par CID, égal au numéro de glyphe dans une police CFF composite)."""
    a = P.avance(gid)
    if a is not None:
        return a
    return W.get(gid, dw) if W is not None else None


def _nom(doc, xref, nom):
    """Nom de police tel que MuPDF le donne aux caractères (police descendante d'une police composite)."""
    m = re.search(r'/DescendantFonts\s*\[\s*(\d+) 0 R', doc.xref_object(xref))
    if m:
        nom = doc.xref_get_key(int(m.group(1)), 'BaseFont')[1].lstrip('/')
    return nom.split('+')[-1]


def _illisible(u):
    return u == 0xFFFD or u < 32


def _reunit_lettres(spans, colle=0.15):
    """Lettres d'un mot posées une par une (PDF imprimé par macOS, Quartz : un bloc de texte par lettre) remises dans
    un seul bloc : jugée seule, une lettre n'a ni langue ni voisines (« l » à pied lu « f », « D » lu « 9 »). Deux
    blocs de plusieurs lettres restent deux blocs (« son, » et « Chri » posés sans espace)."""
    out, seul = [], False
    for t, xref in spans:
        c, avant, seul = t['chars'][0], seul, len(t['chars']) == 1
        if out and out[-1][1] == xref and avant and seul:
            a = out[-1][0]['chars'][-1]
            if (abs(a[2][1] - c[2][1]) < 0.1 * t['size'] and a[2][0] < c[2][0]
                    and c[3][0] - a[3][2] <= colle * t['size']):
                out[-1] = (dict(out[-1][0], chars=[*out[-1][0]['chars'], c]), xref)
                continue
        out.append((t, xref))
    return out


def _spans(page, garder, illisible, ouvertes):
    """Blocs de texte de la page qui ont des caractères illisibles, dans une police intégrée qui leur correspond ->
    [(bloc, numéro de la police)]. ouvertes : {numéro : police ouverte}, complété."""
    from . import texte_pdf
    spans = [t for t in texte_pdf.trace_texte(page) if garder(t['font']) and any(illisible(c[0]) for c in t['chars'])]
    if not spans:
        return []
    doc = page.parent
    polices = []
    for fx in page.get_fonts():
        if fx[0] not in ouvertes:
            try:
                P = Police(doc.extract_font(fx[0])[3])
                ouvertes[fx[0]] = (_nom(doc, fx[0], fx[3]), fx[0], P, *_largeurs(doc, fx[0]))
            except Exception:  # noqa: BLE001  (police non intégrée, Type 3…)
                ouvertes[fx[0]] = None
        if ouvertes[fx[0]] is not None:
            polices.append(ouvertes[fx[0]])

    def ecart(pol, t):
        """Plusieurs polices peuvent porter le même nom : celle dont les glyphes existent et dont les largeurs
        déclarées sont celles des caractères posés -> (glyphes absents, écart relatif moyen des largeurs)."""
        nom, _, P, W, dw = pol
        ch = [c for c in t['chars'] if illisible(c[0])]
        absents = sum(1 for c in ch if not P.a(c[1]))
        ecarts = [abs((c[3][2] - c[3][0]) / t['size'] * 1000 - w) / max(w, 50)
                  for c in ch if (w := _avance(P, W, dw, c[1])) is not None]
        return absents, float(np.mean(ecarts)) if ecarts else 0.0
    out = []
    for t in spans:
        # (MuPDF tronque les noms longs dans le texte de la page : « MontserratUltraLightUltr »)
        meme = [pol for pol in polices if pol[0] == t['font']] or [pol for pol in polices if pol[0].startswith(t['font'])]
        e, pol = min(((ecart(pol, t), pol) for pol in meme), key=lambda v: v[0], default=((1, 0), None))
        # la police des caractères n'est pas intégrée, ou aucune ne colle : rien à reconnaître
        if pol and e[0] == 0 and e[1] < 0.15:
            out.append((t, pol[1]))
    return _reunit_lettres(out)


def _mots_de(t, tab, illisible):
    """(candidats de chaque caractère du bloc, bornes de ses mots) ; un glyphe sans dessin est une espace."""
    cands = [tab.get(c[1], {}) if illisible(c[0]) else {chr(c[0]): 0.0} for c in t['chars']]
    bornes, i = [], 0
    while i < len(cands):
        j = i
        while j < len(cands) and cands[j] and not all(k.isspace() for k in cands[j]):
            j += 1
        if j > i:
            bornes.append((i, j))
        i = j + 1
    return cands, bornes


def _memes_polices(gids, ouvertes):
    """gids : {police : ses glyphes}. Quartz (macOS) met dans chaque page une copie de la police, numérotée autrement :
    deux polices de même nom qui ont des dessins identiques n'en font qu'une -> ({(police, glyphe) : (groupe, dessin)},
    {groupe : {dessin : contours}})."""
    groupes, ou = [], {}  # groupes : (nom, {contours : numéro du dessin})
    for xref, gs in gids.items():
        nom, _, P = ouvertes[xref][:3]
        formes = {g: c and tuple(tuple((round(x, 3), round(y, 3)) for x, y in p) for p in c)
                  for g in sorted(gs) for c in [P.contours(g)]}
        traces = {c for c in formes.values() if c}
        n = next((n for n, (m, d) in enumerate(groupes)
                  if m == nom and len(traces & d.keys()) >= max(2, min(len(traces), len(d)) / 3)), None)
        if n is None:
            n = len(groupes)
            groupes.append((nom, {}))
        for g, c in formes.items():
            # (un glyphe sans dessin, espace, n'a pas de numéro)
            ou[xref, g] = (n, groupes[n][1].setdefault(c, len(groupes[n][1])) if c else None)
    return ou, {n: {k: c for c, k in d.items()} for n, (_, d) in enumerate(groupes)}


def _tables(doc, garder, illisible):
    """{police : {glyphe : {lettre : score}}}, jugées sur toutes les pages du document : une police a les mêmes lettres
    d'une page à l'autre, et une page qui a peu de mots (« tof-lis ») profite des autres (« e-lei-son »)."""
    ouvertes, pages, gids = {}, [], {}
    for page in doc:
        cession.cede()
        spans = _spans(page, garder, illisible, ouvertes)
        if spans:
            pages.append((page, spans))
        for t, xref in spans:
            gids.setdefault(xref, set()).update(c[1] for c in t['chars'] if illisible(c[0]))
    ou, dessins = _memes_polices(gids, ouvertes)
    bib = bibliotheque()
    tables = {}
    for n, ds in dessins.items():
        cession.cede()
        tables[n] = ajuste_police(bib, {k: d for k, c in ds.items() if (d := descripteur(c)) is not None})
    par_police = {xref: {g: tables[ou[xref, g][0]].get(ou[xref, g][1], {}) for g in gs} for xref, gs in gids.items()}
    lg = langue()
    if lg is None:
        return par_police
    # mots de chaque police, en (dessin ou lettre lisible) pour le modèle de langue ; lignes, pour les mots entiers
    mots, lignes = {}, {}
    for page, spans in pages:
        cession.cede()
        police_de = {}
        for t, xref in spans:
            m = [ou[xref, c[1]][1] if illisible(c[0]) else chr(c[0]) for c in t['chars']]
            groupe = next(ou[xref, c[1]][0] for c in t['chars'] if illisible(c[0]))
            for i, j in _mots_de(t, par_police[xref], illisible)[1]:
                mots.setdefault(groupe, []).append(m[i:j])
            police_de.update({(round(c[2][0], 1), round(c[2][1], 1)): ou[xref, c[1]] for c in t['chars']
                              if illisible(c[0])})
        ici = {n for n, _ in police_de.values()}
        for n, ls in _lignes_de_lettres(page, garder, illisible, police_de, {n: tables[n] for n in ici}).items():
            lignes.setdefault(n, []).extend(ls)
    for n, ms in mots.items():
        cession.cede()
        tab = tables[n]
        def tiret(x, tab=tab):
            return x in '-–' if isinstance(x, str) else bool(tab.get(x)) and min(tab[x], key=tab[x].get) in '-–'
        # (un mot dont une lettre est inconnue n'est pas jugé sur la liste de mots)
        lies = [m for m in mots_lies(lignes[n], lambda x: x is not None and tiret(x))
                if all(x is not None for s in m for x in s)]
        _selon_la_langue(tab, ms, lg, lies=lies)
    return par_police


def dechiffre(page, garder, tous=False):
    """Caractères illisibles de la page (code sans correspondance Unicode), dans les polices que garder(nom)
    accepte -> {(x, y) de l'origine, arrondis : lettre reconnue}. Vide (et rapide) sans caractère illisible.
    tous : chaque caractère tenu pour illisible (banc d'essai, essais/banc_lettres.py)."""
    illisible = (lambda u: True) if tous else _illisible
    spans = _spans(page, garder, illisible, {})
    if not spans:
        return {}
    # les polices du document, jugées une seule fois (par choix de polices : une page peut en écarter d'autres)
    doc = page.parent
    faites = getattr(doc, '_lettres', None)
    if faites is None:
        faites = doc._lettres = {}
    noms = {_nom(doc, fx[0], fx[3]) for n in range(len(doc)) for fx in doc.get_page_fonts(n)}
    cle = (tous, frozenset(n for n in noms if garder(n)))
    if cle not in faites:
        faites[cle] = _tables(doc, garder, illisible)
    tables = faites[cle]
    out = {}
    for t, xref in spans:
        cands, bornes = _mots_de(t, tables[xref], illisible)
        lu = [' '] * len(cands)
        for i, j in bornes:
            lu[i:j] = mot(cands[i:j])
        for c, cd, ch in zip(t['chars'], cands, lu):
            if illisible(c[0]):
                if not cd:
                    out[(round(c[2][0], 1), round(c[2][1], 1))] = ' '
                elif cd[ch] <= SEUIL:
                    out[(round(c[2][0], 1), round(c[2][1], 1))] = ch
    return out
