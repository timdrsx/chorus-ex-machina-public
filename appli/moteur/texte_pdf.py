"""Paroles exactes d'un PDF numérique (Finale, Sibelius, MuseScore 2/3, Dorico…), posées sur les notes reconnues.

Dans un PDF produit par un logiciel de musique, les paroles sont du vrai texte, avec leur position :
c'est bien plus sûr que la reconnaissance de caractères d'Audiveris (qui en perd, ou les range
comme du texte libre). On repère les portées du PDF (lignes horizontales), on range chaque syllabe
sous sa portée, et on la pose sur la note reconnue la plus proche horizontalement : la position
d'une note dans son système se déduit des largeurs de mesures et des abscisses données par Audiveris.
"""
import copy
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from fractions import Fraction as F

import numpy as np
import pymupdf

from . import lettres

# ligatures typographiques (ﬀ, ﬁ…) : en lettres simples pour la prononciation
LIGATURES = str.maketrans({'ﬀ': 'ff', 'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬃ': 'ffi', 'ﬄ': 'ffl', 'ﬅ': 'st', 'ﬆ': 'st'})

POLICES_MUSIQUE = ('maestro', 'petrucci', 'jazz', 'opus', 'engraver', 'sonata', 'leland', 'bravura', 'emmentaler',
                   'mscore', 'finale', 'helsinki', 'reprise', 'inkpen', 'feta', 'gonville', 'november', 'golden',
                   'broadway', 'kousaku', 'tamburo', 'figurato', 'metronome', 'symbol', 'wingdings', 'musicsym')
ACCORD = re.compile(r"^((Do|Ré|Re|Mi|Fa|Sol|La|Si)|[A-G])(#|b|♯|♭)?(m|M|maj|min|dim|aug|sus|°|ø|\+)?\d*"
                    r"(sus\d|add\d|maj\d|b\d|#\d)*(/((Do|Ré|Re|Mi|Fa|Sol|La|Si)|[A-G])(#|b|♯|♭)?)?$")


# indications qui ne sont pas des paroles (1re/2e fois, nuances écrites, structure) ; « a » n'en est une que
# dans « a tempo », « ad » que dans « ad lib. », « fois » qu'après « 1re », « 2e »… : ce sont aussi des mots (il a,
# Cre-a-tor, « ad te », « trois fois saint »). Passer par indication(), qui regarde les voisins
INDICATION = re.compile(r"^(\d+(re|ère|ème|e)?|1ère|dernière|fois|bis|rit\.?|rall\.?|cresc\.?|dim\.?|decresc\.?|"
                        r"refrain|couplets?|coda|fine|d\.c\.?|d\.s\.?|solo|soli|tutti|ad|lib\.?|libitum|unisson|div\.?|"
                        r"bouche|fermée|b\.?\s?f\.?|mf|mp|pp|ff|p|f|sfz|stacc\.?|staccato|legato|tempo|lento|largo|larghetto|"
                        r"adagio|adagietto|andante|andantino|moderato|allegretto|allegro|vivace|presto|maestoso)$", re.I)

# « b.f. », « BF » (bouche fermée) : pas une parole, mais à la place d'une ligne de couplet, que les suivantes gardent
BOUCHE_FERMEE = re.compile(r"^(b\.?\s?f\.?|bouche|fermée)$", re.I)
# blanc (en corps de la police) qui sépare deux syllabes posées chacune dans son bloc de texte : au moins 0,113 chez
# MuseScore, 0,14 chez Finale ; une espace en fait 0,25, le jeu entre les lettres d'un mot va jusqu'à 0,108
BLANC = 0.11
VOYELLE = re.compile(r'[aeiouyæœàâäéèêëîïôöùûü]', re.I)

# étiquette de pupitre devant une entrée (« B: », « T.{ », « T.B. : », « S&A: », « Hommes : »), pas une parole ; les
# lettres et noms commencent par une majuscule (« a: », « ta: », « là-bas: » sont des syllabes)
LETTRE = re.compile(r'[^\W\d_]')  # une lettre, de n'importe quelle écriture (pas un chiffre, ni un symbole)
_PUPITRE = (r"([SATB](\.?\s?[&/+,-]?\s?[SATB])*|(?=[A-ZÉ])(?i:sop\w*|alt\w*|t[ée]n\w*|bas\w*|hommes|femmes|tous|"
            r"sol[oi]|soliste|ch(œ|oe)urs?))\.?")
ETIQUETTE = re.compile(rf"^{_PUPITRE}(&{_PUPITRE})*\s?[:{{]$")
# mots d'avant la fin d'une étiquette : « S, A & B : », « Sopranos et Alti : » (le « & » seul n'est pas une syllabe)
DEBUT_ETIQUETTE = re.compile(rf"^({_PUPITRE}),?$")
# crédits en tête de page : « T: P. Martin » (texte) à côté de « M: J. Dupont » (musique), pas des ténors
CREDIT = re.compile(r"^(?i:m|mus\w*|p|par\w*|text\w*|h|harm\w*|arr\w*)\.?\s?:$")



def indication(s, syl):
    """La syllabe « s » est-elle une indication (nuance, « 2e fois », « ad lib. »), et non une parole ? Les mots qui sont
    aussi des paroles se jugent à leur voisin sur la même ligne de « syl »."""
    mot = s['t'].lower()
    if mot not in ('a', 'ad', 'fois', 'non'):
        return bool(INDICATION.match(s['t']))
    ligne = [o for o in syl if o is not s and abs(o['y'] - s['y']) < 1]
    if mot == 'fois':
        # (« 3 fois » : le chiffre seul n'est pas une syllabe, « fois » n'a alors rien à sa gauche)
        gauche = max((o for o in ligne if o['x'] < s['x']), key=lambda o: o['x'], default=None)
        return gauche is None or bool(INDICATION.match(gauche['t']))
    suite = {'a': r'tempo', 'ad': r'lib\.?|libitum\.?', 'non': r'stacc\.?|staccato|legato'}[mot]
    return any(re.fullmatch(suite, o['t'], re.I) and not o['lie'] and 0 < o['x0'] - s['x'] < 4 * s['taille'] for o in ligne)


PEU_DE_TEXTE = 5  # syllabes en texte sous lesquelles une page est aussi lue en contours


class Portee:
    def __init__(self, lignes, x0, x1):
        self.top, self.bottom = lignes[0], lignes[-1]
        self.sp = (self.bottom - self.top) / 4
        self.x0, self.x1 = x0, x1


def famille(police):
    """Famille d'une police, sans le style (« Times-Italic » -> « times ») : les couplets en italique
    sont des paroles comme les autres."""
    f = police.split('+')[-1].lower()
    return re.sub(r'([-,]?(bold|italic|oblique|roman|regular|semibold|medium|light|it|bd|mt|ps))+$', '', f)


def style(x):
    return famille(x['police']), round(x['taille'])


def style_paroles(syl):
    """(famille, taille) la plus fréquente des syllabes de la page : celle des paroles."""
    from collections import Counter
    c = Counter(style(x) for x in syl)
    return c.most_common(1)[0][0] if c else None


def dessins(page):
    """page.get_drawings(extended=True), lu une seule fois par page : la lecture le demande une dizaine de fois, et
    PyMuPDF reconstruit à chaque appel des millions de points (la moitié du temps sur les pages chargées)."""
    if getattr(page, '_dessins', None) is None:
        page._dessins = page.get_drawings(extended=True)
    return page._dessins


def trace_texte(page):
    """page.get_texttrace(), lu une seule fois par page (six demandes par page). À ne pas modifier."""
    if getattr(page, '_trace_texte', None) is None:
        page._trace_texte = page.get_texttrace()
    return page._trace_texte


def texte_brut(page):
    """page.get_text('rawdict'), lu une seule fois par page. À ne pas modifier."""
    if getattr(page, '_texte_brut', None) is None:
        page._texte_brut = page.get_text('rawdict')
    return page._texte_brut


def traces(page):
    """Tracés réellement imprimés (get_drawings) : sans ceux qui tombent hors de leur découpe, comme une page
    de partition placée deux fois dans une mise en page, chaque copie découpée à sa zone."""
    if getattr(page, '_traces', None) is not None:
        return list(page._traces)
    out, pile = [], []
    for d in dessins(page):
        while pile and pile[-1][0] >= d['level']:
            pile.pop()
        if d['type'] == 'clip':
            pile.append((d['level'], d['scissor']))
            continue
        if d['type'] == 'group':
            continue
        r = d['rect']
        if pile:
            c = pile[-1][1]
            if r.x1 < c.x0 - 1 or r.x0 > c.x1 + 1 or r.y1 < c.y0 - 1 or r.y0 > c.y1 + 1:
                continue
        out.append(d)
    page._traces = out
    return list(out)


def _decoupe(page):
    """Fonction (n° d'ordre de dessin, x, y) -> visible ?, selon la découpe en vigueur à cet instant. Le texte ne
    porte pas sa découpe : on la déduit de la position du texte entre les tracés, qui la portent (approché : un texte
    dessiné juste après la fin d'une découpe peut en hériter à tort)."""
    import bisect
    etats, pile, dernier = [], [], -1
    for d in dessins(page):
        pos = d['seqno'] if d.get('seqno') is not None and d['type'] not in ('clip', 'group') else dernier + 0.5
        while pile and pile[-1][0] >= d['level']:
            pile.pop()
        if d['type'] == 'clip':
            pile.append((d['level'], d['scissor']))
        elif d['type'] != 'group':
            dernier = d['seqno']
        etats.append((pos, pile[-1][1] if pile else None))
    if not any(r is not None for _, r in etats):
        return lambda n, x, y: True
    cles = [e[0] for e in etats]

    def visible(n, x, y):
        i = bisect.bisect_left(cles, n) - 1
        r = etats[i][1] if i >= 0 else None
        return r is None or (r.x0 - 1 <= x <= r.x1 + 1 and r.y0 - 1 <= y <= r.y1 + 1)
    return visible


def caches(page):
    """Caractères (n° d'ordre, x, y, code) d'une copie masquée de la page : hors de leur découpe ET doublés, tout près,
    par le même caractère visible (page placée deux fois, chaque copie découpée à sa zone)."""
    vis = _decoupe(page)
    tous = [(t['seqno'], c[2][0], c[2][1], c[0]) for t in trace_texte(page) for c in t['chars'] if chr(c[0]).strip()]
    hors = [c for c in tous if not vis(*c[:3])]
    if not hors:
        return set()
    from collections import defaultdict
    par_code = defaultdict(list)
    for c in tous:
        if vis(*c[:3]):
            par_code[c[3]].append(c)
    # la copie masquée est décalée partout du même vecteur (à l'échelle près) : des dizaines de caractères hors découpe
    # ont leur jumeau visible à ce décalage (2 au plus sur une page ordinaire, où la découpe déduite peut se tromper)
    from collections import Counter
    proches = {c: [(v[1] - c[1], v[2] - c[2]) for v in par_code[c[3]] if abs(v[1] - c[1]) < 8 and abs(v[2] - c[2]) < 8]
               for c in hors}
    candidats = Counter((round(dx), round(dy)) for e in proches.values() for dx, dy in e).most_common(5)

    def jumeaux(dx, dy):
        return {c for c, e in proches.items() if any(abs(ex - dx) <= 1.2 and abs(ey - dy) <= 1.2 for ex, ey in e)}
    meilleur = max((jumeaux(dx, dy) for (dx, dy), _ in candidats), key=len, default=set())
    return meilleur if len(meilleur) >= 20 else set()


def portees_page(page):
    """Portées d'une page : tracés vectoriels, sinon lignes vues sur l'image de la page."""
    p = portees_traits(page)
    # lignes dessinées autrement qu'en traits (caractères de police, contours), pour tout ou partie des portées :
    # l'image complète ce que les tracés n'ont pas donné ; on ne la refait pas à chaque appel
    if not hasattr(page, '_portees_image'):
        page._portees_image = portees_image(page)
    en_plus = [q for q in page._portees_image if not any(q.top < r.bottom + r.sp and r.top < q.bottom + q.sp for r in p)]
    return sorted(p + en_plus, key=lambda st: st.top)


def portees_image(page, z=4.0):
    """Portées vues sur l'image : 5 rangées d'encre longues et équidistantes, quelle que soit la façon de les dessiner."""
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width) < 128
    # rangées dont l'encre couvre au moins un quart de la largeur
    rangs = np.nonzero(img.sum(axis=1) > 0.25 * pix.width)[0]
    lignes = []  # (y, x0, x1) en points
    i = 0
    while i < len(rangs):
        j = i
        while j + 1 < len(rangs) and rangs[j + 1] == rangs[j] + 1:
            j += 1
        if rangs[j] - rangs[i] + 1 <= 2.5 * z:  # une ligne, pas une bande pleine
            cols = np.nonzero(img[rangs[i]:rangs[j] + 1].any(axis=0))[0]
            # une ligne de portée est continue ; une ligne de texte dense (cinq couplets superposés, aussi
            # équidistants qu'une portée) a de l'encre entre ses lettres, pas d'un bout à l'autre
            if len(cols) >= 0.75 * (cols.max() + 1 - cols.min()):
                lignes.append((float(rangs[i] + rangs[j] + 1) / 2 / z, float(cols.min()) / z, float(cols.max() + 1) / z))
        i = j + 1
    out, k = [], 0
    while k + 4 < len(lignes):
        g = lignes[k:k + 5]
        pas = [b[0] - a[0] for a, b in zip(g, g[1:])]
        if 2.5 < min(pas) and max(pas) < 14 and max(pas) - min(pas) < max(0.6, 0.25 * min(pas)):
            # bords : l'étendue commune aux 5 lignes écarte ce qui dépasse (accolade, texte)
            out.append(Portee([x[0] for x in g], max(x[1] for x in g), min(x[2] for x in g)))
            k += 5
        else:
            k += 1
    return out


def portees_traits(page):
    """Portées d'une page vectorielle : groupes de 5 lignes horizontales équidistantes (cherchées une fois par page ;
    chaque appel reçoit ses propres objets)."""
    if getattr(page, '_portees_traits', None) is None:
        page._portees_traits = _portees_traits(page)
    return [copy.copy(st) for st in page._portees_traits]


def _portees_traits(page):
    segs, courts = [], []  # courts : morceaux de ligne d'une portée coupée mesure par mesure
    for d in traces(page):
        for it in d['items']:
            if it[0] == 'l':
                a, b = it[1], it[2]
                if abs(a.y - b.y) < 0.3 and abs(a.x - b.x) > 5:
                    (segs if abs(a.x - b.x) > 40 else courts).append(((a.y + b.y) / 2, min(a.x, b.x), max(a.x, b.x)))
            elif it[0] == 're':
                r = it[1]
                if r.height < 1.5 and r.width > 5:
                    (segs if r.width > 40 else courts).append(((r.y0 + r.y1) / 2, r.x0, r.x1))
    segs.sort()
    # traits à la même hauteur (superposés pour l'épaisseur, ou coupés mesure par mesure) : une seule ligne
    # (comparé au premier trait du groupe : une pile de traits fins, ligature, ne doit pas s'enchaîner à la ligne)
    lignes, debut = [], []  # (y, x0, x1, n) ; y du premier trait
    for y, x0, x1 in segs:
        if lignes and y - debut[-1] < 0.8 and x0 < lignes[-1][2] + 20:
            ly, lx0, lx1, n = lignes[-1]
            lignes[-1] = ((ly * n + y) / (n + 1), min(lx0, x0), max(lx1, x1), n + 1)
        else:
            lignes.append((y, x0, x1, 1))
            debut.append(y)
    # une seule ligne longue par hauteur : on écarte les petits traits (lignes supplémentaires, tirets)
    lignes = [x for x in lignes if x[2] - x[1] > 60]
    # 5 lignes équidistantes de même début ; d'autres traits (soufflet, ligature) peuvent s'intercaler
    out, pris = [], set()
    for i, a in enumerate(lignes):
        if i in pris:
            continue
        for j in range(i + 1, len(lignes)):
            d = lignes[j][0] - a[0]
            if d >= 14:
                break
            if d <= 2.5 or j in pris or abs(lignes[j][1] - a[1]) >= 6:
                continue
            g = [i, j]
            while len(g) < 5:
                # ligne suivante à un interligne (moyen jusqu'ici) de la précédente
                pas = (lignes[g[-1]][0] - a[0]) / (len(g) - 1)
                c = [m for m in range(g[-1] + 1, len(lignes)) if m not in pris
                     and abs(lignes[m][0] - (lignes[g[-1]][0] + pas)) < max(0.6, 0.25 * pas) and abs(lignes[m][1] - a[1]) < 6]
                if not c:
                    break
                g.append(c[0])
            if len(g) == 5:
                ls = [lignes[m] for m in g]
                out.append(Portee([x[0] for x in ls], min(x[1] for x in ls), max(x[2] for x in ls)))
                pris.update(g)
                break
    out = _reunis(sorted(out, key=lambda st: st.top))
    for st in out:
        # la portée va jusqu'au dernier morceau de sa ligne du haut et de sa ligne du bas
        m = [v for v in segs + courts if abs(v[0] - st.top) < 0.5 or abs(v[0] - st.bottom) < 0.5]
        st.x0, st.x1 = min([st.x0] + [v[1] for v in m]), max([st.x1] + [v[2] for v in m])
    return out


def _reunis(portees):
    """Une portée coupée en morceaux (mesure par mesure, ou trouée) à la même hauteur reste une seule portée."""
    out = []
    for st in sorted(portees, key=lambda s: (round(s.top), s.x0)):
        if out and abs(out[-1].top - st.top) < 0.5 and abs(out[-1].sp - st.sp) < 0.3:
            out[-1].x0, out[-1].x1 = min(out[-1].x0, st.x0), max(out[-1].x1, st.x1)
        else:
            out.append(st)
    return sorted(out, key=lambda st: st.top)


def petits_traits(page, contours=False):
    """Petits traits horizontaux dessinés, à la taille d'un trait d'union : [(x du milieu, y)]. contours : le texte de la
    page est lui-même dessiné, les formes pleines sont alors ses lettres."""
    out = []
    for d in traces(page):
        if contours and d.get('fill') is not None:
            continue
        for it in d['items']:
            if it[0] == 'l' and abs(it[1].y - it[2].y) < 0.3 and 1.5 < abs(it[1].x - it[2].x) < 9:
                out.append(((it[1].x + it[2].x) / 2, it[1].y))
            elif it[0] == 're' and it[1].height < 1.2 and 1.5 < it[1].width < 9:
                out.append(((it[1].x0 + it[1].x1) / 2, (it[1].y0 + it[1].y1) / 2))
    return out


def syllabes_page(page, exclues=(), invisibles=True):
    """Syllabes de texte (hors polices musicales) : [{t, x (centre), y (ligne de base), lie}]. Sans « invisibles »,
    le texte invisible (mode de rendu 3, couche de reconnaissance de caractères d'un scanner) est écarté."""
    out, tirets = [], []
    masques = {(round(x, 1), round(y, 1), u) for _, x, y, u in caches(page)}
    if not invisibles:
        masques |= {(round(c[2][0], 1), round(c[2][1], 1), c[0]) for t in trace_texte(page) if t['type'] == 3
                    for c in t['chars']}

    def texte(police):
        # (« FinaleLyrics » est une police de paroles, malgré son nom)
        n = police.lower()
        return not (any(m in n for m in POLICES_MUSIQUE) and 'lyric' not in n) and police.split('+')[-1] not in exclues
    # caractères sans correspondance Unicode (« à » lu « 1 ») : reconnus par le dessin de leur glyphe
    lus = lettres.dechiffre(page, texte)
    # bloc de texte de chaque caractère : « son, » et « Chri » posés sans espace, mais dans deux blocs, sont deux syllabes
    blocs = {(round(c[2][0], 1), round(c[2][1], 1)): t['seqno'] for t in trace_texte(page) for c in t['chars']}
    longs = {t['seqno'] for t in trace_texte(page) if len(t['chars']) > 1}  # blocs d'au moins deux caractères
    cur = []

    def ferme(lie):
        if cur:
            s = cur[0]['_s']
            t = ''.join(c['c'] for c in cur).translate(LIGATURES)
            if any(ord(x) < 32 or x == '�' for x in t):
                cur.clear()  # police sans table de caractères : codes illisibles, jamais chantés
                return
            out.append({'t': t, 'x': (cur[0]['bbox'][0] + cur[-1]['bbox'][2]) / 2, 'x0': cur[0]['bbox'][0],
                        'y': s['origin'][1], 'lie': lie, 'taille': s['size'], 'police': s['font']})
        cur.clear()

    def bloc(c):
        return blocs.get((round(c['origin'][0], 1), round(c['origin'][1], 1)))
    for b in texte_brut(page)['blocks']:
        for ln in b.get('lines', []):
            for s in ln['spans']:
                if not texte(s['font']):
                    ferme(False)
                    continue
                chars = [dict(c, _s=s) for c in s['chars']
                         if (round(c['origin'][0], 1), round(c['origin'][1], 1), ord(c['c'])) not in masques]
                # MuPDF coupe parfois une ligne au milieu d'un mot (« m » | « ay », « Do-m » | « i-nus ») : le mot
                # continue si le caractère suivant est sur la même ligne de base, juste après le précédent (lettres
                # serrées : son origine peut tomber dans la boîte du précédent)
                if cur and chars and not (abs(chars[0]['origin'][1] - cur[-1]['origin'][1]) < 0.3 * s['size']
                                          and cur[-1]['origin'][0] < chars[0]['origin'][0]
                                          <= cur[-1]['bbox'][2] + 0.15 * s['size']):
                    ferme(False)
                for c in chars:
                    ch = c['c'] = lus.get((round(c['origin'][0], 1), round(c['origin'][1], 1)), c['c'])
                    if ch in '-–':
                        if not cur:
                            tirets.append(((c['bbox'][0] + c['bbox'][2]) / 2, s['origin'][1], False))
                        ferme(True)
                    elif ch.isspace() or ch == '_':
                        ferme(False)
                    else:
                        # deux blocs de texte collés : après une ponctuation (« son,Ky »), ou une minuscule suivie
                        # d'une capitale (« San-ctusDo-mi-nus », syllabes serrées qui se chevauchent) ; pas entre
                        # des initiales (« b.f. » pour bouche fermée, « T.B. »), écrites lettre par lettre ; ou un blanc
                        # entre les deux (« Que ma » sous deux croches, sans la place d'une espace), sauf lettres posées une par une, au jeu
                        # irrégulier (« dr-e-z »)
                        initiales = re.fullmatch(r'([^\W\d_]\.)+', ''.join(x['c'] for x in cur))
                        if cur and bloc(cur[-1]) != bloc(c) and (cur[-1]['c'] in ',;:.!?' and ch.isalpha()
                                                                 and not initiales
                                                                 or cur[-1]['c'].islower() and ch.isupper()
                                                                 or cur[-1]['c'].isalpha() and ch.isalpha()
                                                                 and re.search(VOYELLE, ''.join(x['c'] for x in cur))
                                                                 and longs & {bloc(cur[-1]), bloc(c)}
                                                                 and c['bbox'][0] - cur[-1]['bbox'][2] > BLANC * s['size']):
                            ferme(False)
                        cur.append(c)
        ferme(False)
    # syllabe imprimée plusieurs fois au même endroit (MuseScore : la même parole dans chaque voix de la portée) :
    # une seule, sinon le trait d'union qui suit n'en lie qu'une copie et la note peut recevoir une autre
    uniques = {}
    for x in out:
        k = (x['t'], round(x['x0'], 1), round(x['y'], 1))
        if k in uniques:
            uniques[k]['lie'] = uniques[k]['lie'] or x['lie']
        else:
            uniques[k] = x
    out = list(uniques.values())
    # (presque) aucune parole en texte : texte dessiné en contours, lettres refaites à partir des tracés (un numéro de
    # page en texte n'y change rien ; les traits des lettres ne sont alors pas des traits d'union, texte_contours les
    # donne)
    # (une lettre de n'importe quelle écriture : paroles en cyrillique, en grec, en chinois…)
    contours = sum(1 for x in out if re.search(LETTRE, x['t'])) < PEU_DE_TEXTE
    if contours:
        from . import texte_contours
        syl_c, tirets_c = texte_contours.syllabes(page, portees_page(page))
        out += [dict(x, t=x['t'].translate(LIGATURES)) for x in syl_c]
        tirets += [(x, y, False) for x, y in tirets_c]
    # traits d'union isolés : caractère à part, ou petit trait dessiné sur la ligne de paroles
    tirets += [(x, y, True) for x, y in petits_traits(page, contours)]
    # deux-points ou accolade détachés (« B : », « T. { ») : rattaché au mot qui le précède, pour reconnaître les étiquettes
    for x in out:
        if x['t'] in (':', '{'):
            g = [o for o in out if o is not x and abs(o['y'] - x['y']) < 1 and 0 < x['x0'] - o['x'] < 1.5 * x['taille']]
            if g:
                o = max(g, key=lambda o: o['x'])
                o['t'] += x['t']
    # « B: ne méprisez pas ... » : les points, sans lettre, ne restent pas ; le mot d'avant s'en souvient (voix_paroles)
    for x in out:
        if re.fullmatch(r'\.{2,}|…', x['t']):
            g = [o for o in out if o is not x and abs(o['y'] - x['y']) < 1 and 0 < x['x0'] - o['x'] < 4 * x['taille']]
            if g:
                max(g, key=lambda o: o['x'])['points'] = True
    # étiquette en plusieurs mots : réunie en un seul, « S&A&B: »
    for x in out:
        while ETIQUETTE.match(x['t']):
            g = max((o for o in out if o is not x and abs(o['y'] - x['y']) < 1 and o['x'] < x['x']), key=lambda o: o['x'],
                    default=None)
            if g is not None and g['t'] in ('et', '&') and x['x0'] - (2 * g['x'] - g['x0']) < x['taille']:
                g['t'] = ''
                g['x'] = g['x0'] = -1e6
                continue
            if g is None or g['lie'] or not DEBUT_ETIQUETTE.match(g['t']) \
                    or x['x0'] - (2 * g['x'] - g['x0']) > 2.2 * x['taille']:
                break
            fin = 2 * x['x'] - x['x0']
            x.update(t=g['t'].rstrip(',. ') + '&' + x['t'], x0=g['x0'], x=(g['x0'] + fin) / 2)
            g['t'] = ''
            g['x'] = g['x0'] = -1e6
    out = [x for x in out if x['t']]
    # ligne de droits d'auteur (« © Festival Saint Jean, … St Quentin ») : pas des paroles, toute la ligne
    droits = {round(x['y']) for x in out if '©' in x['t'] or re.fullmatch(r'(?i)copyright|\(c\)', x['t'])}
    out = [x for x in out if not any(abs(x['y'] - y) <= 1 for y in droits)]
    # « B .F. » (bouche fermée écrite avec une espace) : un seul mot, pour être reconnu
    for x in out:
        if re.fullmatch(r'\.?[fF]\.', x['t']):
            g = [o for o in out if o is not x and abs(o['y'] - x['y']) < 1 and re.fullmatch(r'[bB]\.?', o['t'])
                 and 0 <= x['x0'] - o['x'] < 1.5 * x['taille']]
            if g:
                o = max(g, key=lambda o: o['x'])
                o['t'] = o['t'].rstrip('.') + '.' + x['t'].lstrip('.')
                x['t'] = ''
    out = [x for x in out if re.search(LETTRE, x['t'])]
    for tx, ty, trait in tirets:
        # la syllabe juste à gauche du tiret, sur la même ligne, est liée à la suivante (sur une note longue,
        # le graveur répète les tirets sur toute la distance)
        meme = [x for x in out if -4 <= ty - x['y'] <= 4 or -2 <= x['y'] - ty <= 6]
        g = [x for x in meme if x['x0'] < tx and tx - x['x'] < 250]
        d_ = [x for x in meme if x['x0'] > tx and x['x0'] - tx < 250]
        # après la dernière syllabe de la ligne, le mot continue au système suivant (« u-ni- » | « ca ») ; un trait
        # dessiné sur la ligne de base peut y être un trait de mélisme (« Ter-re___ »), seul un trait d'union à
        # mi-hauteur des minuscules compte
        g_ = max(g, key=lambda x: x['x']) if g else None
        fin = g_ is not None and not any(x['x0'] > tx for x in meme) and (
            not trait or 0.15 * g_['taille'] <= g_['y'] - ty <= 0.6 * g_['taille'])
        if g and (d_ or fin):
            max(g, key=lambda x: x['x'])['lie'] = True
    return out


def _attaques(root):
    """Par système (selon les sauts de la partition lue) : les « couloirs » (partie, portée) et leurs
    attaques avec leur abscisse relative dans le système (0 à 1)."""
    parts = root.findall('part')
    if not parts:
        return []
    ms0 = parts[0].findall('measure')
    debuts = [i for i, m in enumerate(ms0) if i == 0 or m.find('print[@new-system="yes"]') is not None
              or m.find('print[@new-page="yes"]') is not None]
    pages = [i for i, m in enumerate(ms0) if i == 0 or m.find('print[@new-page="yes"]') is not None]
    systemes = []
    for a, b in zip(debuts, debuts[1:] + [len(ms0)]):
        # largeur de chaque mesure : celle d'une partie où elle est vraiment dessinée
        largeurs = [max(float(p.findall('measure')[j].get('width') or 0) for p in parts) for j in range(a, b)]
        total = sum(largeurs) or 1
        couloirs = []
        for part in parts:
            ms = part.findall('measure')[a:b]
            nst = int(part.findtext('measure/attributes/staves') or 1)
            for st in range(1, nst + 1):
                att = []
                cumul = 0.0
                for m, w in zip(ms, largeurs):
                    for n in m.findall('note'):
                        if (n.findtext('staff') or '1') != str(st) or n.find('rest') is not None \
                                or n.find('chord') is not None or n.get('default-x') is None:
                            continue
                        if any(t.get('type') == 'stop' for t in n.findall('tie')):
                            continue
                        att.append(((cumul + float(n.get('default-x')) + 6) / total, n))
                    cumul += w
                reelle = any(m.get('width') is not None for m in ms) and (att or any(
                    n.get('default-x') for m in ms for n in m.findall('note')))
                if reelle:
                    couloirs.append(att)
        systemes.append({'page': sum(1 for p in pages if p <= a) - 1, 'couloirs': couloirs})
    return systemes


def page_scannee(page, part=0.5):
    """La page est-elle l'image d'un scan : une image en couvre au moins « part » de la surface."""
    aire = abs(page.rect)
    for im in page.get_images(full=True):
        try:
            rects = page.get_image_rects(im[0])
        except Exception:  # noqa: BLE001 - image illisible : on ne la compte pas
            continue
        if any(abs(r & page.rect) >= part * aire for r in rects):
            return True
    return False


def syllabes_exactes(page):
    """Syllabes du texte d'une page qu'on peut prendre pour des paroles exactes. Sur une page scannée, le texte
    invisible est la reconnaissance de caractères du scanner (« K y - r i - e »), bien moins sûre que la nôtre : il
    est écarté."""
    return syllabes_page(page, invisibles=not page_scannee(page))


def pose_paroles(pdf, xml_path):
    """Remplace les paroles reconnues par celles du texte du PDF quand c'est possible. Renvoie le nombre posé."""
    doc = pymupdf.open(str(pdf))
    tree = ET.parse(xml_path)
    root = tree.getroot()
    systemes = _attaques(root)
    # systèmes du PDF : portées de chaque page, découpées selon le nombre de couloirs de chaque système lu
    par_page = defaultdict(list)
    for s in systemes:
        par_page[s['page']].append(s)
    poses = 0
    couloirs_touches = set()
    for pno, sys_lus in par_page.items():
        if pno >= len(doc):
            continue
        page = doc[pno]
        st = portees_page(page)
        if sum(len(s['couloirs']) for s in sys_lus) != len(st):
            continue  # la reconnaissance n'a pas vu les mêmes portées : on ne risque pas d'attribution fausse
        syl = syllabes_exactes(page)
        if not syl:
            continue
        style_p = style_paroles(syl)
        k = 0
        for s in sys_lus:
            portees = st[k:k + len(s['couloirs'])]
            k += len(s['couloirs'])
            bas_sys = portees[-1].bottom
            haut_suiv = st[k].top if k < len(st) else 1e9
            # syllabes de ce système, rangées sous leur portée
            par_couloir = defaultdict(list)
            for x in syl:
                if not (portees[0].top < x['y'] < min(haut_suiv - 2 * portees[-1].sp, bas_sys + 9 * portees[-1].sp)):
                    continue
                dessus = [i for i, p in enumerate(portees) if p.bottom < x['y']]
                if not dessus:
                    continue
                i = dessus[-1]
                p = portees[i]
                if x['y'] - p.bottom > 8 * p.sp or (i + 1 < len(portees) and portees[i + 1].top - x['y'] < 1.2 * p.sp):
                    continue
                # plus près de la portée du dessous que de celle du dessus : accord ou indication de la suivante
                dessous = portees[i + 1].top if i + 1 < len(portees) else haut_suiv
                if dessous - x['y'] < min(x['y'] - p.bottom, 3 * p.sp) and style(x) != style_p:
                    continue
                accord = ACCORD.match(x['t']) and re.search(r'[m7#b♯♭/°+]|sus|maj|dim|add|^[A-G]$', x['t'][1:] or x['t'])
                if accord or indication(x, syl) or not (p.x0 - 5 < x['x'] < p.x1 + 5):
                    continue
                par_couloir[i].append(x)
            for i, xs in par_couloir.items():
                att = s['couloirs'][i]
                if not att:
                    continue
                p = portees[i]
                # lignes de couplets : regroupées par hauteur
                lignes_y = []
                for x in sorted(xs, key=lambda x: x['y']):
                    if lignes_y and x['y'] - lignes_y[-1][0] < p.sp:
                        lignes_y[-1][1].append(x)
                    else:
                        lignes_y.append([x['y'], [x]])
                for v, (_, ligne) in enumerate(lignes_y):
                    pris = set()
                    for x in sorted(ligne, key=lambda x: x['x']):
                        fx = (x['x'] - p.x0) / max(1.0, p.x1 - p.x0)
                        j = min(range(len(att)), key=lambda j: abs(att[j][0] - fx))
                        if abs(att[j][0] - fx) > 0.04 or j in pris:
                            continue
                        pris.add(j)
                        x['note'] = att[j][1]
                        x['couplet'] = v + 1
                    # syllabes de la ligne, dans l'ordre : traits d'union -> syllabique
                    prec = False
                    for x in sorted(ligne, key=lambda x: x['x']):
                        if 'note' not in x:
                            prec = x['lie']
                            continue
                        n = x['note']
                        if id(n) not in couloirs_touches:
                            for ly in n.findall('lyric'):
                                n.remove(ly)
                            couloirs_touches.add(id(n))
                        syl_ = ('middle' if prec else 'begin') if x['lie'] else ('end' if prec else 'single')
                        ly = ET.SubElement(n, 'lyric', number=str(x['couplet']))
                        ET.SubElement(ly, 'syllabic').text = syl_
                        ET.SubElement(ly, 'text').text = x['t']
                        prec = x['lie']
                        poses += 1
    if poses:
        # les notes du même couloir qui n'ont rien reçu gardent ce qu'Audiveris avait lu ; les textes
        # libres déjà transformés en paroles sont remplacés
        tree.write(xml_path, encoding='utf-8', xml_declaration=True)
    return poses
