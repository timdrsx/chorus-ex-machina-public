"""Mesures douteuses de la partition lue (chantier T) : chaque mesure de chaque portée reçoit un indice de doute, de 0
(rien à redire) à 1 (presque sûrement fausse), pour conduire l'utilisateur de mesure douteuse en mesure douteuse dans
l'éditeur de notes, au lieu de tout relire.

L'indice combine des signaux connus sans la bonne réponse (régression logistique, poids appris sur le banc de faux
scans du réglage, essais/banc_doute.py) :
- durée : une voix ne remplit pas le chiffrage, ou le dépasse ;
- désaccord : l'autre lecteur (Audiveris ou homr) lit autre chose dans la même mesure de la même portée ;
- greffe : la mesure, ou la portée, vient d'un autre lecteur que le reste de la page (journal de l'arbitre) ;
- paroles : notes sans syllabe dans une portée qui en a, mots coupés (une syllabe en trop ou en manque) ;
- tessiture : note à plus d'une octave de la hauteur médiane de la portée, grand saut ;
- silences : silence alors que les autres portées chantent ; portée vide entre deux mesures chantées ;
- rythme : attaques que n'a aucune autre portée (les chœurs chantent souvent ensemble) ;
- rareté : durée, n-olet, altération, accord ou nombre de voix inhabituels dans la portée ;
- page : part des mesures de la page qui ne tombent pas juste, désaccord moyen de la page (une page mal lue l'est
  souvent partout).

Une mesure corrigée par l'utilisateur (une opération sur ses notes) perd ses signaux « doux » : seul le compte des
temps reste. Une mesure marquée juste n'a plus de doute du tout. Les deux listes sont gardées dans le fichier
d'édition (attributs « vues » et « justes » de la racine), donc annulables comme toute correction.

Indépendant de music21 : lit le MusicXML (ElementTree) directement, pour rester rapide à chaque correction.
"""
import json
import math
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path
import xml.etree.ElementTree as ET

from . import arbitre

DEMI = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}

# appris sur le réglage (essais/banc_doute.py mesure --regle) ; recopiés ici à la main. Signaux gardés : ceux qui
# font mieux en validation croisée par chant sur le réglage (les autres, journal de l'arbitre, syllabes manquantes,
# confiance des têtes d'Audiveris, rareté des durées, n'apportaient rien ou faisaient moins bien)
POIDS = {'biais': -2.476, 'signaux': {
    'desaccord_oui': 1.629, 'duree': 0.957, 'page_duree': 2.029, 'desaccord': -0.478, 'desaccord_min': 0.865,
    'perdues': 1.308, 'colonne': 0.692, 'mince': 1.162, 'silences': 1.061, 'tessiture': 0.845, 'mot_coupe': 0.55,
    'nolet': 0.558, 'alteration': 0.428, 'voix': 0.147, 'rythme': 0.273, 'vide': 0.253, 'saut': 0.026}}
# scan lu par homr seul (site dans le navigateur, sans Audiveris : lecture._homr_seul, homr_seul.musicxml) : les
# signaux n'ont pas le même sens (pas de second lecteur indépendant, « desaccord » compare homr à lui-même) ; poids
# appris de même sur le réglage, variante « homr seul » (essais/banc_doute.py mesure --homr --regle), réappris le
# 2026-12-10 pour le homr du site (code principal, 617) : les poids appris avec homr 0.7.0 montraient 14,6 % des mesures
# pour 15 % de vraies fautes (« mince » allumé sur des pages lues sans faute)
POIDS_HOMR = {'biais': -2.708, 'signaux': {
    'desaccord_oui': 1.58, 'duree': 0.908, 'page_duree': 0.874, 'desaccord': 0.769, 'desaccord_min': 0.546,
    'perdues': -0.328, 'colonne': 0.632, 'mince': -0.289, 'silences': 0.073, 'tessiture': 1.008, 'mot_coupe': 0.0,
    'nolet': 0.25, 'alteration': 0.485, 'voix': 0.297, 'rythme': 1.133, 'vide': 0.247, 'saut': 0.211}}
SEUIL = 0.3  # indice à partir duquel une mesure est montrée comme douteuse
# homr seul : les indices sont plus bas (une mesure sur 13 seulement est fausse) ; seuil choisi sur le réglage pour garder
# le rappel des anciens poids (28,5 % contre 29 %) en montrant 8,9 % des mesures au lieu de 14,6 %
SEUIL_HOMR = 0.09
# niveaux proposés dans l'éditeur (« les plus douteuses », « les douteuses », « toutes les suspectes »)
NIVEAUX = (0.5, SEUIL, 0.15)
NIVEAUX_HOMR = (0.15, SEUIL_HOMR, 0.07)
DURS = ('duree',)  # signaux « durs » : gardés après une correction de la mesure


# --- lecture du MusicXML ------------------------------------------------------------------------------------------

def _midi(p):
    try:
        return 12 * (int(p.findtext('octave')) + 1) + DEMI[p.findtext('step')] + round(float(p.findtext('alter') or 0))
    except (TypeError, ValueError, KeyError):
        return None


def lit(racine):
    """Partition (racine ElementTree d'un MusicXML partwise) -> {'mesures': [...], 'portees': [...], 'pages': [...]}.

    mesures : par rang (celles de la première partie) : id, num, ts, attendu (noires), page (rang de page).
    portees : une par portée de chaque partie (part, staff, cle, armure) avec, par mesure, ses notes (hauteur MIDI ou
    None pour un silence, place et durée en noires dans la mesure, voix, accord, liaisons, syllabes, n-olet, figure,
    altération écrite) et la fin de chaque voix."""
    parts = racine.findall('part')
    mesures, pages = [], []
    portees = []
    for pi, part in enumerate(parts):
        ms = part.findall('measure')
        nst = max([int(x.text) for x in part.iter('staves') if (x.text or '').strip().isdigit()] or [1])
        ps = [{'part': pi, 'staff': s + 1, 'cle': 'G', 'armure': 0, 'mesures': []} for s in range(nst)]
        div, ts = 1, (4, 4)
        for mi, m in enumerate(ms):
            for a in m.findall('attributes'):
                if a.find('divisions') is not None:
                    div = int(float(a.findtext('divisions')))
                t = a.find('time')
                if t is not None and t.find('beats') is not None:
                    try:
                        ts = (sum(int(x) for x in t.findtext('beats').split('+')), int(t.findtext('beat-type')))
                    except ValueError:
                        pass
                for k in a.findall('key'):
                    try:
                        for p in ps if k.get('number') is None else [ps[int(k.get('number')) - 1]]:
                            p['armure'] = int(k.findtext('fifths') or 0)
                    except (ValueError, IndexError):
                        pass
                for c in a.findall('clef'):
                    try:
                        p = ps[int(c.get('number') or 1) - 1]
                    except (ValueError, IndexError):
                        continue
                    p['cle'] = (c.findtext('sign') or 'G') + ('8b' if c.findtext('clef-octave-change') == '-1' else '')
            attendu = F(4 * ts[0], ts[1])
            if pi == 0:
                if mi == 0 or m.find('print[@new-page="yes"]') is not None:
                    pages.append(mi)
                mesures.append({'id': m.get('id'), 'num': m.get('number') or str(mi + 1), 'ts': ts, 'attendu': attendu,
                                'page': len(pages) - 1})
            contenu = [{'notes': [], 'fins': {}, 'attendu': attendu} for _ in ps]
            pos, last = F(0), F(0)
            for el in m:
                if el.tag == 'backup':
                    pos -= F(int(float(el.findtext('duration') or 0)), div)
                elif el.tag == 'forward':
                    pos += F(int(float(el.findtext('duration') or 0)), div)
                elif el.tag == 'note':
                    if el.find('grace') is not None or el.find('cue') is not None:
                        continue
                    d = F(int(float(el.findtext('duration') or 0)), div)
                    accord = el.find('chord') is not None
                    if accord:
                        pos = last
                    last = pos
                    try:
                        s = min(max(int(el.findtext('staff') or 1), 1), nst) - 1
                    except ValueError:
                        s = 0
                    v = (el.findtext('voice') or '1').strip()
                    p = el.find('pitch')
                    r = el.find('rest')
                    n = {'id': el.get('id'), 'pitch': _midi(p) if p is not None else None, 't': pos, 'dur': d, 'voix': v,
                         'accord': accord, 'cache': el.get('print-object') == 'no',
                         'pleine': r is not None and r.get('measure') == 'yes',
                         'lie_stop': any(x.get('type') == 'stop' for x in el.findall('tie')),
                         'nolet': el.find('time-modification') is not None, 'type': el.findtext('type'),
                         'points': len(el.findall('dot')), 'ecrite': el.find('accidental') is not None,
                         'syl': {ly.get('number', '1'): (ly.findtext('syllabic') or 'single')
                                 for ly in el.findall('lyric') if (ly.findtext('text') or '').strip()}}
                    c = contenu[s]
                    c['notes'].append(n)
                    pos += d
                    c['fins'][v] = max(c['fins'].get(v, F(0)), pos)
            for p, c in zip(ps, contenu):
                p['mesures'].append(c)
        portees.extend(ps)
    return {'mesures': mesures, 'portees': portees, 'pages': pages}


def _attaques(c):
    """Notes chantées d'une mesure qui portent une attaque : ni silence, ni note d'accord, ni suite de liaison."""
    return [n for n in c['notes'] if n['pitch'] is not None and not n['accord'] and not n['lie_stop']]


def _hauteurs(c):
    return [n['pitch'] for n in sorted(c['notes'], key=lambda n: (n['t'], n['pitch'] or 0)) if n['pitch'] is not None]


# --- livre d'Audiveris : place des mesures sur la page ------------------------------------------------------------

def livre(chemin):
    """Pages du livre .omr d'Audiveris, dans l'ordre : {'largeur', 'hauteur', 'systemes': [{'mesures': [(gauche,
    droite)], 'portees': [(id, haut, bas)]}]}.
    Coordonnées en pixels de l'image lue par Audiveris (page nettoyée à 300 dpi)."""
    import re
    import zipfile
    pages = []
    try:
        z = zipfile.ZipFile(chemin)
    except (OSError, zipfile.BadZipFile):
        return []
    for nom in z.namelist():
        m = re.fullmatch(r'sheet#(\d+)/sheet#\d+\.xml', nom)
        if not m:
            continue
        try:
            r = ET.fromstring(z.read(nom))
        except ET.ParseError:
            continue
        pic = r.find('picture')
        page = {'n': int(m.group(1)), 'largeur': int(pic.get('width')) if pic is not None else 0,
                'hauteur': int(pic.get('height')) if pic is not None else 0, 'systemes': []}
        for sy in r.iter('system'):
            portees = []
            for st in sy.iter('staff'):
                ys = [float(p.get('y')) for li in st.iter('line') for p in li.iter('point')]
                if ys and st.get('id'):
                    portees.append((st.get('id'), min(ys), max(ys)))
            page['systemes'].append({'mesures': [(int(s.get('left')), int(s.get('right'))) for s in sy.findall('stack')],
                                     'portees': portees})
        pages.append(page)
    return sorted(pages, key=lambda p: p['n'])


# --- contexte : autres lecteurs, journal de l'arbitre, mesures vues ou marquées justes ----------------------------

_CACHE = {}  # lectures d'un dossier omr déjà lues (elles ne changent pas pendant qu'on corrige)


def _ensemble(attr):
    return {tuple(int(x) for x in s.split('-')) for s in (attr or '').split() if s.count('-') == 1}


def rangs_corriges(racine):
    """{rang dans la partition lue: rang dans la partition corrigée}, d'après l'attribut « lu » que l'éditeur pose sur
    chaque mesure (première partie) ; None si la partition n'a pas eu de mesure ajoutée ni retirée (mêmes rangs)."""
    if racine is None or racine.get('rangs') != '1':
        return None
    part = racine.find('part')
    if part is None:
        return None
    out = {}
    for mi, m in enumerate(part.findall('measure')):
        try:
            out[int(m.get('lu'))] = mi
        except (TypeError, ValueError):
            continue
    return out


class Contexte:
    """Ce que l'on sait autour de la partition corrigée : sa racine, les lectures de chaque lecteur (page par page),
    le journal de l'arbitre, le décalage des mesures (une partie d'une messe commence à la mesure « decalage » de la
    partition lue entière)."""

    def __init__(self, racine, lecteurs=None, journal=None, decalage=0, livre=None, grille=None, positions=None,
                 seul=False):
        self.racine = racine
        # la partition retenue par l'arbitre, telle que lue (lit()) : ses pages relient les mesures de la partition
        # corrigée (décalées de « decalage ») à celles de chaque lecteur
        self.grille = grille
        self.lecteurs = lecteurs or {}  # nom -> [lit(page)] (une entrée par page) ; 'audiveris' -> [lit(lu)] entier
        self.journal = journal or []
        self.decalage = decalage
        self.livre = livre or []  # pages du livre .omr d'Audiveris (livre())
        # scan lu par homr seul : place des notes et des portées sur chaque page (homr/pageNNN.positions.json)
        self.positions = positions or {}
        self.seul = seul  # lu par homr seul (sans Audiveris) : poids POIDS_HOMR
        self.origine = None  # fichier d'avant la séparation des portées, si la partition corrigée est séparée
        self.vues = _ensemble(racine.get('vues'))
        self.justes = _ensemble(racine.get('justes'))
        self._rangs = rangs_corriges(racine)

    def rang(self, g):
        """Rang dans la partition corrigée de la mesure g de la partition lue entière (celle des lecteurs) ; None si
        elle a été retirée. Une mesure ajoutée dans l'éditeur n'a pas de mesure lue (edition._pose_rangs)."""
        mi = g - self.decalage
        if self._rangs is None:
            return mi
        return self._rangs.get(mi)

    @classmethod
    def depuis_omr(cls, omr, racine=None, decalage=0):
        """Contexte d'un dossier « omr » de projet (lu.musicxml, homr*/page*.musicxml, arbitre.json, fusion.musicxml).
        racine : la partition corrigée (sinon celle retenue par l'arbitre)."""
        omr = Path(omr)
        f = omr / 'fusion.musicxml'
        f = f if f.exists() else omr / 'lu.musicxml'
        fichiers = [f, omr / 'lu.musicxml', omr / 'arbitre.json'] + sorted(omr.glob('homr*/page*.musicxml')) \
            + sorted(omr.glob('essai*/*.omr')) + sorted(omr.glob('homr/page*.positions.json'))             + [omr / 'homr_seul.musicxml']
        cle = (str(omr.resolve()), tuple((str(x), x.stat().st_mtime) for x in fichiers if x.exists()))
        if cle not in _CACHE:
            _CACHE.clear()  # un projet à la fois : la partition qu'on corrige
            _CACHE[cle] = cls._charge(omr, f)
        retenue, lecteurs, journal, pages_livre, grille, positions = _CACHE[cle]
        return cls(retenue if racine is None else racine, lecteurs, journal, decalage, pages_livre, grille, positions,
                   seul=(omr / 'homr_seul.musicxml').exists())

    @staticmethod
    def _charge(omr, f):
        retenue = ET.parse(f).getroot() if f.exists() else None
        lecteurs = {}
        if (omr / 'lu.musicxml').exists():
            lecteurs['audiveris'] = [lit(ET.parse(omr / 'lu.musicxml').getroot())]
        for d in sorted(omr.glob('homr*')):
            if d.is_dir():
                pages = {}
                for f in sorted(d.glob('page*.musicxml')):
                    try:
                        pages[int(f.stem[4:])] = lit(ET.parse(f).getroot())
                    except (ET.ParseError, ValueError):
                        continue
                if pages:
                    lecteurs[d.name] = pages
        journal = []
        if (omr / 'arbitre.json').exists():
            try:
                journal = json.loads((omr / 'arbitre.json').read_text(encoding='utf-8'))
            except ValueError:
                journal = []
        livres = sorted(omr.glob('essai*/*.omr'))
        positions = {}
        for p in sorted(omr.glob('homr/page*.positions.json')):
            try:
                positions[int(p.name[4:7])] = json.loads(p.read_text(encoding='utf-8'))
            except (ValueError, OSError):
                continue
        return (retenue, lecteurs, journal, livre(livres[-1]) if livres else [],
                lit(retenue) if retenue is not None else None, positions)


def _page_modele(lu, de, a):
    """Mesures de..a-1 d'une lecture, au format de l'arbitre (portées, notes à temps absolus), pour apparier."""
    debut, t = {}, F(0)
    for mi in range(de, a):
        debut[mi] = t
        t += lu['mesures'][mi]['attendu']
    return {'portees': [{'notes': [{'pitch': n['pitch'], 't': debut[mi] + n['t'], 'dur': n['dur']}
                                   for mi in range(de, a) if mi < len(p['mesures'])
                                   for n in p['mesures'][mi]['notes'] if n['pitch'] is not None]}
                        for p in lu['portees']]}


def _bornes(lu):
    return list(zip(lu['pages'], lu['pages'][1:] + [len(lu['mesures'])]))


def _correspond(nf, nr, attendus_f, attendus_r):
    """Mesure de la page lue retenue (rang 0..nf-1) de chaque mesure (0..nr-1) de l'autre lecteur : dans l'ordre si
    les deux en ont autant, sinon par la place du milieu de la mesure dans la page."""
    if nf == nr:
        return list(range(nr))
    tf, tr = sum(attendus_f) or 1, sum(attendus_r) or 1
    cum, bornes = F(0), []
    for x in attendus_f:
        cum += x
        bornes.append(cum / tf)
    out, cum = [], F(0)
    for x in attendus_r:
        mid = (cum + x / 2) / tr
        cum += x
        out.append(next((k for k, b in enumerate(bornes) if mid <= b), nf - 1))
    return out


def _pages_lecteurs(ctx):
    """Pour chaque page : (premier, fin) des mesures de la partition retenue, (premier, fin) chez Audiveris, numéro de
    la page (celui des fichiers de homr et des feuilles du livre)."""
    A = (ctx.lecteurs.get('audiveris') or [None])[0]
    G = ctx.grille
    if A is None or G is None:
        return []
    bA, bG = _bornes(A), _bornes(G)
    if len(bA) != len(bG):
        return []  # page vide ou perdue : on ne sait plus quelles mesures vont ensemble
    numeros = [j.get('page') for j in ctx.journal] if len(ctx.journal) == len(bA) else list(range(1, len(bA) + 1))
    return list(zip(bG, bA, numeros))


def _autres(lu, ctx):
    """{(portée, mesure): {lecteur: [notes]}} : ce que chaque lecteur lit dans chaque mesure de chaque portée de la
    partition corrigée (portées appariées comme dans l'arbitre ; Audiveris donne la trame, ses portées vont dans
    l'ordre)."""
    out = defaultdict(dict)
    pages = _pages_lecteurs(ctx)
    if not pages:
        return out
    A, G = ctx.lecteurs['audiveris'][0], ctx.grille
    for (f0, f1), (s, e), numero in pages:
        if all(ctx.rang(g) is None or not 0 <= ctx.rang(g) < len(lu['mesures']) for g in range(f0, f1)):
            continue
        att_f = [G['mesures'][g]['attendu'] for g in range(f0, f1)]
        lects = [('audiveris', A, s, e)]
        for nom, pp in ctx.lecteurs.items():
            if nom != 'audiveris' and numero in pp:
                R = pp[numero]
                lects.append((nom, R, 0, len(R['mesures'])))
        ref = _page_modele(A, s, e)
        for nom, R, r0, r1 in lects:
            att_r = [R['mesures'][mi]['attendu'] for mi in range(r0, r1)]
            vers = _correspond(f1 - f0, r1 - r0, att_f, att_r)
            if nom == 'audiveris':
                couples = [(i, i) for i in range(min(len(lu['portees']), len(R['portees'])))]
            else:
                couples = [(i, j) for i, j in arbitre.apparie(ref, _page_modele(R, r0, r1))
                           if i is not None and j is not None]
            for i, j in couples:
                if i >= len(lu['portees']):
                    continue
                for r in range(r0, r1):
                    mi = ctx.rang(f0 + vers[r - r0])
                    if mi is not None and 0 <= mi < len(lu['mesures']) and r < len(R['portees'][j]['mesures']):
                        out[(i, mi)].setdefault(nom, []).extend(
                            n for n in R['portees'][j]['mesures'][r]['notes'] if n['pitch'] is not None)
    return out


def places(ctx, premiere_page=1):
    """Place de chaque mesure de la partition corrigée sur les pages du scan, d'après le livre d'Audiveris :
    {rang: {'page': n° d'image de pages/ (à partir de 1), 'x0', 'x1' (la mesure), 'sx0', 'sx1', 'y0', 'y1' (le
    système, paroles comprises), 'portees': [[haut, bas]]}}, en fractions de la largeur et de la hauteur de la page.
    Vide si l'on ne peut pas relier les mesures au livre (pages ou mesures en nombre différent)."""
    out = {}
    if not ctx.livre and ctx.positions:
        return places_homr(ctx, premiere_page)
    pages = _pages_lecteurs(ctx)
    if not pages or len(ctx.livre) != len(pages):
        return out
    for ((f0, f1), (s, e), _), pg in zip(pages, ctx.livre):
        piles = [(si, k) for si, sy in enumerate(pg['systemes']) for k in range(len(sy['mesures']))]
        if len(piles) != e - s or not pg['largeur'] or not pg['hauteur'] or f1 <= f0:
            continue
        W, H = pg['largeur'], pg['hauteur']
        for g in range(f0, f1):
            mi = ctx.rang(g)
            if mi is None or mi < 0:
                continue
            # mesure d'Audiveris qui va avec : même rang, ou même place dans la page
            r = g - f0 if f1 - f0 == e - s else min(e - s - 1, int((g - f0 + 0.5) * (e - s) / (f1 - f0)))
            si, k = piles[r]
            sy = pg['systemes'][si]
            if not sy['portees']:
                continue
            haut = min(p[1] for p in sy['portees'])
            bas = max(p[2] for p in sy['portees'])
            il = max(8.0, (sy['portees'][0][2] - sy['portees'][0][1]) / 4)
            suivant = pg['systemes'][si + 1]['portees'] if si + 1 < len(pg['systemes']) else None
            y1 = min(bas + 7 * il, min(p[1] for p in suivant) - il) if suivant else min(H, bas + 7 * il)
            out[mi] = {'page': pg['n'] - premiere_page + 1, 'x0': sy['mesures'][k][0] / W,
                       'x1': sy['mesures'][k][1] / W, 'sx0': sy['mesures'][0][0] / W, 'sx1': sy['mesures'][-1][1] / W,
                       'y0': max(0.0, haut - 3 * il) / H, 'y1': max(y1, bas + il) / H,
                       'portees': [[round(p[1] / H, 5), round(p[2] / H, 5)] for p in sy['portees']],
                       'ratio': W / H}
    return out


def mesures_homr(pos):
    """Place des mesures d'une page lue par homr (page.positions.json) : ({rang de la mesure dans la page: (système,
    x0, x1)}, [système : {'haut', 'bas', 'interligne', 'portees': [(haut, bas)]}]), en pixels de la page.

    homr ne donne pas la place des barres : une mesure va du milieu de l'écart avec la dernière attaque (note ou
    silence) de la mesure précédente au milieu de l'écart avec la première de la suivante ; la première mesure d'un
    système commence au bord gauche de ses portées (clé et armure comprises), la dernière finit au bord droit. Une
    mesure va au système où tombent la plupart de ses attaques ; une mesure sans attaque placée n'a pas de place."""
    from statistics import median
    from . import paroles_homr
    systemes = paroles_homr.systemes(pos)
    de = {i: s for s, sy in enumerate(systemes) for _, i, _ in sy}
    xs = defaultdict(lambda: defaultdict(list))  # mesure -> système -> x
    for v in pos.get('parties', []):
        for a in v:
            if a.get('x') is not None and a.get('portee') in de:
                xs[a['mesure']][de[a['portee']]].append(a['x'])
    par_sys = defaultdict(list)
    for m, d in xs.items():
        s = max(d, key=lambda k: (len(d[k]), -k))
        par_sys[s].append((m, min(d[s]), max(d[s])))
    geo = [{'haut': min(b['haut'] for _, _, b in sy), 'bas': max(b['bas'] for _, _, b in sy),
            'gauche': min(b['gauche'] for _, _, b in sy), 'droite': max(b['droite'] for _, _, b in sy),
            'interligne': median(b['interligne'] for _, _, b in sy),
            'portees': sorted((b['haut'], b['bas']) for _, _, b in sy)} for sy in systemes]
    out = {}
    for s, ms in par_sys.items():
        ms.sort()
        for k, (m, a, b) in enumerate(ms):
            x0 = geo[s]['gauche'] if k == 0 else (ms[k - 1][2] + a) / 2
            x1 = geo[s]['droite'] if k == len(ms) - 1 else (b + ms[k + 1][1]) / 2
            out[m] = (s, x0, x1)
    return out, geo


def places_homr(ctx, premiere_page=1):
    """places() d'un scan lu par homr seul, sans livre d'Audiveris : la place des mesures vient des positions de homr
    (mesures_homr). Les mesures de la partition retenue sont reliées à celles de la page de homr dans l'ordre, ou par
    leur place dans la page quand il y en a plus ou moins (_correspond)."""
    out = {}
    G, H = ctx.grille, ctx.lecteurs.get('homr') or {}
    if G is None or not H:
        return out
    bornes, numeros = _bornes(G), sorted(H)
    if len(bornes) != len(numeros):
        return out
    for (f0, f1), numero in zip(bornes, numeros):
        pos, R = ctx.positions.get(numero), H[numero]
        if not pos or pos.get('recadree') or f1 <= f0 or not R['mesures']:
            continue
        W, Hp = pos.get('largeur'), pos.get('hauteur')
        if not W or not Hp:
            continue
        boites, geo = mesures_homr(pos)
        nr = len(R['mesures'])
        vers = _correspond(f1 - f0, nr, [G['mesures'][g]['attendu'] for g in range(f0, f1)],
                           [m['attendu'] for m in R['mesures']])
        de_f = {}
        for r, k in enumerate(vers):
            de_f.setdefault(k, r)
        for g in range(f0, f1):
            mi = ctx.rang(g)
            r = de_f.get(g - f0)
            if mi is None or mi < 0 or r not in boites:
                continue
            s, x0, x1 = boites[r]
            sy = geo[s]
            il = max(4.0, sy['interligne'])
            y1 = min(sy['bas'] + 7 * il, geo[s + 1]['haut'] - il) if s + 1 < len(geo) else min(Hp, sy['bas'] + 7 * il)
            out[mi] = {'page': numero - premiere_page + 1, 'x0': x0 / W, 'x1': x1 / W, 'sx0': sy['gauche'] / W,
                       'sx1': sy['droite'] / W, 'y0': max(0.0, sy['haut'] - 3 * il) / Hp,
                       'y1': max(y1, sy['bas'] + il) / Hp,
                       'portees': [[round(h / Hp, 5), round(b / Hp, 5)] for h, b in sy['portees']], 'ratio': W / Hp}
    return out


def _ecart(a, b, meme_place):
    """Désaccord entre deux contenus de mesure : (hauteurs, hauteurs et durées), de 0 (mêmes notes) à 1."""
    ha = sorted(a, key=lambda n: (n['t'], n['pitch']))
    hb = sorted(b, key=lambda n: (n['t'], n['pitch']))
    if not ha and not hb:
        return 0.0, 0.0
    if not ha or not hb:
        return 1.0, 1.0
    lien = arbitre.aligne([n['pitch'] for n in ha], [n['pitch'] for n in hb])
    communes = [(x, hb[j]) for x, j in zip(ha, lien) if j is not None]
    n = max(len(ha), len(hb))
    justes = sum(1 for x, y in communes if x['dur'] == y['dur'] and (not meme_place or x['t'] == y['t']))
    return 1 - len(communes) / n, 1 - justes / n


# --- signaux --------------------------------------------------------------------------------------------------------

def _gamme(armure):
    """Classes de hauteur de la gamme majeure de l'armure."""
    tonique = (7 * armure) % 12
    return {(tonique + d) % 12 for d in (0, 2, 4, 5, 7, 9, 11)}


def signaux(lu, ctx):
    """Une entrée par mesure de chaque portée : {'portee', 'part', 'staff', 'mesure', 'signaux', 'voix'} ; voix =
    {voix: fin} pour les voix qui ne remplissent pas leur mesure."""
    nm = len(lu['mesures'])
    autres = _autres(lu, ctx)
    # journal de l'arbitre : (portée, rang de mesure dans la partition lue) prises chez un autre lecteur, portées
    # remplacées par page, pages prises chez homr, portées descendues d'une octave
    greffes, remplacees, base_autre, octaves = set(), set(), set(), set()
    pages = _pages_lecteurs(ctx)
    if pages and len(ctx.journal) == len(pages):
        for ((f0, f1), _, _), j in zip(pages, ctx.journal):
            for x in j.get('mesures', []) or []:
                greffes.add((x[0], ctx.rang(f0 + x[1])))
            for mi in (ctx.rang(g) for g in range(f0, f1)):
                if mi is None:
                    continue
                for x in j.get('remplacees', []) or []:
                    remplacees.add((x[0], mi))
                for i in j.get('octaves', []) or []:
                    octaves.add((i, mi))
                if j.get('base') not in (None, 'audiveris'):
                    base_autre.add(mi)
    sorties = []
    portees = lu['portees']
    # attaques et notes de chaque portée par mesure (une fois)
    att = [[_attaques(c) for c in p['mesures']] for p in portees]
    # durées de la mesure de chaque voix ; mesures qui ne tombent pas juste (pour le signal de page)
    pages_mes = defaultdict(list)
    for mi, m in enumerate(lu['mesures']):
        pages_mes[m['page']].append(mi)
    # chiffrage mal lu : sur une page, la plupart des voix de la plupart des mesures font la même durée, qui n'est pas
    # celle du chiffrage (6 noires sous un 4/4) ; les notes sont alors souvent justes, c'est le chiffrage qu'il faut
    # corriger. La durée de chaque mesure est comparée à cette durée dominante.
    dominante = {}
    for pg, mis in pages_mes.items():
        fins = Counter(f for p in portees for mi in mis if 0 < mi < nm - 1 and mi < len(p['mesures'])
                       for f in p['mesures'][mi]['fins'].values())
        if fins:
            f, n = fins.most_common(1)[0]
            if n >= 0.5 * sum(fins.values()) and f != lu['mesures'][mis[len(mis) // 2]]['attendu']:
                dominante[pg] = f
    faux_duree = {}
    for k, p in enumerate(portees):
        for mi, c in enumerate(p['mesures']):
            att_m = dominante.get(lu['mesures'][mi]['page'], c['attendu']) if mi < nm else c['attendu']
            ecarts = {}
            for v, fin in c['fins'].items():
                if fin != att_m and not (mi in (0, nm - 1) and fin < att_m):
                    ecarts[v] = fin
            faux_duree[(k, mi)] = ecarts
    # désaccords
    desacc = {}
    for k, p in enumerate(portees):
        for mi, c in enumerate(p['mesures']):
            lus = autres.get((k, mi))
            if not lus:
                continue
            notes = [n for n in c['notes'] if n['pitch'] is not None]
            ecarts = [_ecart(notes, b, True) for b in lus.values()]
            # l'autre lecteur lit plus de notes : des notes perdues ici
            plus = max((len(b) - len(notes)) / len(b) for b in lus.values() if b) if any(lus.values()) else 0.0
            desacc[(k, mi)] = (max(e[0] for e in ecarts), max(e[1] for e in ecarts), min(e[1] for e in ecarts),
                               max(0.0, plus))
    # clé de sol d'une portée de ténor qui a perdu son 8 : portée en clé de sol simple sous une autre portée et
    # au-dessus d'une portée en clé de fa, qui chante presque aussi haut que celle du dessus
    meds = []
    for p in portees:
        hs = sorted(n['pitch'] for c in p['mesures'] for n in c['notes'] if n['pitch'] is not None)
        meds.append(hs[len(hs) // 2] if hs else None)
    octave_cle = set()
    for k, p in enumerate(portees):
        if 0 < k < len(portees) - 1 and p['cle'] == 'G' and portees[k + 1]['cle'].startswith('F')                 and meds[k] is not None and meds[k - 1] is not None and meds[k - 1] - meds[k] < 5:
            octave_cle.add(k)
    for k, p in enumerate(portees):
        ms = p['mesures']
        tous = [n for a in att[k] for n in a]
        hauteurs = sorted(n['pitch'] for c in ms for n in c['notes'] if n['pitch'] is not None)
        if not hauteurs:
            continue  # portée vide de bout en bout : rien à relire
        med = hauteurs[len(hauteurs) // 2]
        avec_paroles = sum(1 for n in tous if n['syl']) / max(1, len(tous)) >= 0.3
        figures = Counter((n['type'], n['points'], n['nolet']) for c in ms for n in c['notes'] if n['pitch'] is not None)
        nfig = sum(figures.values())
        nvoix = Counter(len({n['voix'] for n in c['notes'] if n['pitch'] is not None}) for c in ms
                        if any(n['pitch'] is not None for n in c['notes']))
        voix_usuelle = nvoix.most_common(1)[0][0] if nvoix else 1
        avec_accords = sum(1 for c in ms if any(n['accord'] for n in c['notes'])) / max(1, len(ms))
        epais = sorted(len(ns) / len({n['t'] for n in ns}) for ns in
                       ([n for n in c['notes'] if n['pitch'] is not None] for c in ms) if ns)
        epais_usuelle = epais[len(epais) // 2] if epais else 1
        gamme = _gamme(p['armure'])
        # rythme : part des attaques sans attaque d'une autre portée au même moment, moyenne de la portée
        def isolees(mi):
            a = {n['t'] for n in att[k][mi]}
            if not a:
                return 0.0
            ailleurs = {n['t'] for kk in range(len(portees)) if kk != k for n in (att[kk][mi] if mi < len(att[kk]) else [])}
            if not ailleurs:
                return 0.0
            return len(a - ailleurs) / len(a)
        iso = [isolees(mi) for mi in range(len(ms))]
        iso_moy = sum(iso) / max(1, len(iso))
        # syllabes du couplet 1 de chaque voix, dans l'ordre : mots coupés
        coupes = Counter()
        prec = {}
        for mi, a in enumerate(att[k]):
            for n in sorted(a, key=lambda n: n['t']):
                s = n['syl'].get('1')
                if s is None:
                    continue
                q = prec.get(n['voix'])
                ouvert = q in ('begin', 'middle')
                if (ouvert and s in ('begin', 'single')) or (not ouvert and q is not None and s in ('middle', 'end')):
                    coupes[mi] += 1
                prec[n['voix']] = s
        dernier = {}
        for mi, c in enumerate(ms):
            a = att[k][mi]
            notes = [n for n in c['notes'] if n['pitch'] is not None]
            sig = {}
            pg = lu['mesures'][mi]['page'] if mi < nm else None
            att_m = dominante.get(pg, c['attendu'])
            ecarts = faux_duree[(k, mi)]
            if ecarts:
                sig['duree'] = min(1.0, float(sum(abs(f - att_m) for f in ecarts.values()) / att_m))
            if pg in dominante:
                sig['chiffrage'] = 1.0
            pm = pages_mes[pg] if mi < nm else [mi]
            sig['page_duree'] = sum(1 for x in pm if faux_duree.get((k, x))) / max(1, len(pm))
            if (k, mi) in desacc:
                dh, dd, dmin, plus = desacc[(k, mi)]
                sig['desaccord'], sig['desaccord_h'], sig['desaccord_min'], sig['perdues'] = dd, dh, dmin, plus
                # un désaccord, même d'une note, compte presque autant qu'un grand (réglage : 13 % de mesures fausses
                # sans désaccord, 40 à 54 % avec)
                sig['desaccord_oui'] = 1.0 if dd > 0 else 0.0
                voisins = [desacc[(k, x)][1] for x in (mi - 1, mi + 1) if (k, x) in desacc]
                sig['voisins'] = sum(voisins) / max(1, len(voisins))
                colonne = [desacc[(x, mi)][1] for x in range(len(portees)) if x != k and (x, mi) in desacc]
                sig['colonne'] = sum(colonne) / max(1, len(colonne))
                dp = [desacc[(k, x)][1] for x in pm if (k, x) in desacc]
                sig['page_desaccord'] = sum(dp) / max(1, len(dp))
            if k in octave_cle:
                sig['cle_octave'] = 1.0
            if (k, mi) in greffes:
                sig['greffe'] = 1.0
            if (k, mi) in remplacees:
                sig['remplacee'] = 1.0
            if mi in base_autre:
                sig['base_autre'] = 1.0
            if (k, mi) in octaves:
                sig['octave'] = 1.0
            if avec_paroles and a:
                sig['sans_syllabe'] = sum(1 for n in a if not n['syl']) / len(a)
            if coupes[mi]:
                sig['mot_coupe'] = min(1.0, coupes[mi] / 2)
            if notes:
                sig['tessiture'] = sum(1 for n in notes if abs(n['pitch'] - med) > 12) / len(notes)
            sauts = 0
            for n in sorted(a, key=lambda n: n['t']):
                q = dernier.get(n['voix'])
                if q is not None and abs(n['pitch'] - q) > 12:
                    sauts += 1
                dernier[n['voix']] = n['pitch']
            if sauts:
                sig['saut'] = min(1.0, sauts / 2)
            # silences visibles pendant que d'autres portées chantent
            if att_m:
                tenu = 0
                for r in c['notes']:
                    if r['pitch'] is not None or r['cache']:
                        continue
                    r0, r1 = r['t'], r['t'] + r['dur']
                    chante = F(0)
                    morceaux = []
                    for kk, q in enumerate(portees):
                        if kk == k or mi >= len(q['mesures']):
                            continue
                        for n in q['mesures'][mi]['notes']:
                            if n['pitch'] is not None:
                                x0, x1 = max(r0, n['t']), min(r1, n['t'] + n['dur'])
                                if x1 > x0:
                                    morceaux.append((x0, x1))
                    fin = r0
                    for x0, x1 in sorted(morceaux):
                        x0 = max(x0, fin)
                        if x1 > x0:
                            chante += x1 - x0
                            fin = x1
                    tenu += chante
                if tenu:
                    sig['silences'] = min(1.0, float(tenu / att_m))
            if not notes and 0 < mi < len(ms) - 1 and att[k][mi - 1] and att[k][mi + 1] and any(
                    att[kk][mi] for kk in range(len(portees)) if kk != k and mi < len(att[kk])):
                sig['vide'] = 1.0
            if iso[mi] > iso_moy:
                sig['rythme'] = iso[mi] - iso_moy
            if notes and nfig:
                rares = [n for n in notes if figures[(n['type'], n['points'], n['nolet'])] < 0.03 * nfig]
                if rares:
                    sig['rare'] = len(rares) / len(notes)
                if any(n['nolet'] for n in notes):
                    sig['nolet'] = 1.0
                hors = [n for n in notes if n['pitch'] % 12 not in gamme]
                if hors:
                    sig['alteration'] = len(hors) / len(notes)
                if len({n['voix'] for n in notes}) != voix_usuelle:
                    sig['voix'] = 1.0
                if avec_accords < 0.1 and any(n['accord'] for n in c['notes']):
                    sig['accords'] = 1.0
                # moins de notes simultanées que d'habitude dans la portée (une voix ou une note d'accord perdue)
                if epais_usuelle > 1:
                    ep = len(notes) / max(1, len({n['t'] for n in notes}))
                    if ep < epais_usuelle:
                        sig['mince'] = min(1.0, (epais_usuelle - ep) / (epais_usuelle - 1))
            sorties.append({'portee': k, 'part': p['part'], 'staff': p['staff'], 'mesure': mi,
                            'signaux': {x: round(float(v), 4) for x, v in sig.items() if v},
                            'voix': {v: f for v, f in ecarts.items()}, 'attendu': att_m})
    return sorties


# --- la note douteuse dans la mesure ---------------------------------------------------------------------------------

# « cette note (ou ce silence) est fausse », dans une mesure montrée ; appris sur le réglage (essais/banc_doute.py notes
# --regle), scan lu par les deux lecteurs puis par homr seul ; recopiés ici à la main
POIDS_NOTES = {'biais': -0.562, 'signaux': {
    'absente': 0.888, 'duree_autre': 0.836, 'decalee': 0.551, 'manque': 1.55, 'compte': -0.801, 'rupture': -0.376,
    'derniere': 0.856, 'tessiture': 0.069, 'saut': 0.467, 'alteration': -0.255, 'nolet': 1.267, 'rare': 0.071,
    'mot_coupe': 0.001, 'seule': 0.62, 'silence': 0.801, 'est_silence': -1.19, 'vide': 2.422}}
POIDS_NOTES_HOMR = {'biais': 0.085, 'signaux': {
    'absente': 1.284, 'duree_autre': 2.048, 'decalee': 0.276, 'manque': 2.093, 'compte': -0.663, 'rupture':
    -0.242, 'derniere': 0.752, 'tessiture': 2.591, 'saut': 0.661, 'alteration': 0.435, 'nolet': 1.264, 'rare':
    0.576, 'mot_coupe': 0.0, 'seule': 1.125, 'silence': 0.688, 'est_silence': -1.197, 'vide': 1.268}}
SIGNAUX_NOTES = ('absente', 'duree_autre', 'decalee', 'manque', 'compte', 'rupture', 'derniere', 'tessiture', 'saut',
                 'alteration', 'nolet', 'rare', 'mot_coupe', 'seule', 'silence', 'est_silence', 'vide')
NOTES_MAX = 3  # notes entourées au plus dans une mesure d'une portée
PART_NOTES = 0.75  # une note de plus est entourée si son doute vaut au moins cette part de celui de la première


def signaux_notes(lu, ctx, voulues=None):
    """{(portée, mesure): [(note, signaux)]} : les signaux de chaque note et de chaque silence visible (lit()), pour
    savoir lequel entourer. voulues : seulement ces (portée, mesure)."""
    autres = _autres(lu, ctx)
    portees = lu['portees']
    nm = len(lu['mesures'])
    out = {}
    for k, p in enumerate(portees):
        toutes = [n for c in p['mesures'] for n in c['notes'] if n['pitch'] is not None]
        if not toutes:
            continue
        hauteurs = sorted(n['pitch'] for n in toutes)
        med = hauteurs[len(hauteurs) // 2]
        figures = Counter((n['type'], n['points'], n['nolet']) for n in toutes)
        gamme = _gamme(p['armure'])
        avant, syllabe = {}, {}  # voix -> dernière hauteur, dernière syllabe (couplet 1)
        for mi, c in enumerate(p['mesures']):
            els = sorted((n for n in c['notes'] if not n['cache']), key=lambda n: (n['t'], n['pitch'] or 0))
            sigs = [{} for _ in els]
            ailleurs = {n['t'] for kk, q in enumerate(portees) if kk != k and mi < len(q['mesures'])
                        for n in _attaques(q['mesures'][mi])}
            chantes = [(n['t'], n['t'] + n['dur']) for kk, q in enumerate(portees) if kk != k and mi < len(q['mesures'])
                       for n in q['mesures'][mi]['notes'] if n['pitch'] is not None]
            for n, s in zip(els, sigs):
                if n['pitch'] is None:
                    s['est_silence'] = 1.0
                    if n['pleine']:
                        s['vide'] = 1.0
                    if any(a < n['t'] + n['dur'] and b > n['t'] for a, b in chantes):
                        s['silence'] = 1.0
                    continue
                if abs(n['pitch'] - med) > 12:
                    s['tessiture'] = 1.0
                if n['pitch'] % 12 not in gamme:
                    s['alteration'] = 1.0
                if n['nolet']:
                    s['nolet'] = 1.0
                if figures[(n['type'], n['points'], n['nolet'])] < 0.03 * len(toutes):
                    s['rare'] = 1.0
                if n['accord'] or n['lie_stop']:
                    continue
                if ailleurs and n['t'] not in ailleurs:
                    s['seule'] = 1.0
                q = avant.get(n['voix'])
                if q is not None and abs(n['pitch'] - q) > 12:
                    s['saut'] = 1.0
                avant[n['voix']] = n['pitch']
                y = n['syl'].get('1')
                if y is not None:
                    q = syllabe.get(n['voix'])
                    ouvert = q in ('begin', 'middle')
                    if (ouvert and y in ('begin', 'single')) or (not ouvert and q is not None and y in ('middle', 'end')):
                        s['mot_coupe'] = 1.0
                    syllabe[n['voix']] = y
            if not els or voulues is not None and (k, mi) not in voulues:
                continue
            # une voix qui ne fait pas le compte : la note d'avant la première attaque que les autres voix n'ont pas
            for v, fin in c['fins'].items():
                if fin == c['attendu'] or (mi in (0, nm - 1) and fin < c['attendu']):
                    continue
                siens = [i for i, n in enumerate(els) if n['voix'] == v]
                for i in siens:
                    sigs[i]['compte'] = 1.0
                if siens:
                    sigs[siens[-1]]['derniere'] = 1.0
                rupture = next((j for j, i in enumerate(siens) if j and ailleurs and els[i]['t'] not in ailleurs), None)
                if rupture is not None:
                    sigs[siens[rupture - 1]]['rupture'] = 1.0
            if any('compte' in s for s in sigs):
                for s in sigs:
                    if 'compte' not in s:
                        s['compte_bon'] = 1.0  # sa voix fait le compte, une autre de la mesure ne le fait pas
            # ce que lit l'autre lecteur : note absente chez lui, autre durée, autre place ; note qu'il est seul à lire
            ici = [i for i, n in enumerate(els) if n['pitch'] is not None]
            for lue in autres.get((k, mi), {}).values():
                hb = sorted(lue, key=lambda n: (n['t'], n['pitch']))
                lien = aligne_places([(els[i]['pitch'], els[i]['t']) for i in ici], [(n['pitch'], n['t']) for n in hb])
                for i, j in zip(ici, lien):
                    if j is None:
                        sigs[i]['absente'] = 1.0
                    elif els[i]['dur'] != hb[j]['dur']:
                        sigs[i]['duree_autre'] = 1.0
                    elif els[i]['t'] != hb[j]['t']:
                        sigs[i]['decalee'] = 1.0
                for j in set(range(len(hb))) - {j for j in lien if j is not None}:
                    i = couvre(els, hb[j]['t'])
                    if i is not None:
                        sigs[i]['manque'] = 1.0
            out[(k, mi)] = list(zip(els, sigs))
    return out


def aligne_places(a, b):
    """Pour chaque (hauteur, place) de a, le rang de sa correspondante dans b, ou None : d'abord celles de même hauteur à la
    même place (dans une suite de notes répétées, la hauteur seule ne dit pas laquelle manque), puis les autres dans
    l'ordre, par leur hauteur."""
    out, libres = [None] * len(a), list(range(len(b)))
    for i, x in enumerate(a):
        j = next((j for j in libres if b[j] == x), None)
        if j is not None:
            out[i] = j
            libres.remove(j)
    reste = [i for i, j in enumerate(out) if j is None]
    if reste and libres:
        for i, j in zip(reste, arbitre.aligne([a[i][0] for i in reste], [b[j][0] for j in libres])):
            out[i] = None if j is None else libres[j]
    return out


def couvre(els, t):
    """Rang de la note ou du silence qui occupe l'instant t de la mesure (là où une note manque), sinon du plus proche."""
    if not els:
        return None
    return min(range(len(els)), key=lambda i: (not els[i]['t'] <= t < els[i]['t'] + els[i]['dur'],
                                               abs(els[i]['t'] - t)))


def choisit_notes(couples, poids):
    """Notes à entourer parmi [(note, signaux)] d'une mesure : la plus douteuse, et celles qui le sont presque autant."""
    notes = []
    for n, s in couples:
        # une voix ne fait pas le compte : une note d'une voix juste n'est désignée que si l'autre lecteur la conteste
        if s.get('compte_bon') and not any(s.get(x) for x in ('absente', 'duree_autre', 'manque')):
            continue
        z = poids['biais'] + sum(poids['signaux'].get(x, 0.0) * v for x, v in s.items())
        notes.append((1 / (1 + math.exp(-z)), n))
    if not notes:
        return []
    notes.sort(key=lambda x: (-x[0], x[1]['t'], -(x[1]['pitch'] or 0)))
    return [n for x, n in notes[:NOTES_MAX] if x >= PART_NOTES * notes[0][0]]


CONTEXTE = ('page_duree', 'page_desaccord', 'colonne', 'voisins')  # signaux du voisinage, pas de la mesure elle-même
PLANCHER_DUREE = 0.5  # une voix qui ne remplit pas sa mesure est toujours montrée (c'est sûrement une erreur de lecture)


def poids_de(ctx):
    """Poids du repérage selon la lecture : POIDS_HOMR pour un scan lu par homr seul, POIDS sinon."""
    return POIDS_HOMR if ctx is not None and getattr(ctx, 'seul', False) else POIDS


def seuil_de(ctx):
    """Seuil d'une mesure montrée selon la lecture (SEUIL_HOMR pour un scan lu par homr seul)."""
    return SEUIL_HOMR if ctx is not None and getattr(ctx, 'seul', False) else SEUIL


def niveaux_de(ctx):
    return NIVEAUX_HOMR if ctx is not None and getattr(ctx, 'seul', False) else NIVEAUX


def indice(sig, poids=None):
    """Indice de doute (0..1) d'une mesure d'après ses signaux."""
    poids = poids or POIDS
    z = poids['biais'] + sum(poids['signaux'].get(k, 0.0) * v for k, v in sig.items())
    x = 1 / (1 + math.exp(-z))
    return max(x, PLANCHER_DUREE) if sig.get('duree') else x


RAISONS = {
    'duree': 'le compte des temps ne tombe pas juste',
    'desaccord': 'l\'autre lecteur lit autre chose ici',
    'desaccord_oui': 'l\'autre lecteur lit autre chose ici',
    'desaccord_h': 'l\'autre lecteur lit d\'autres hauteurs',
    'desaccord_min': 'aucun lecteur ne lit cela',
    'greffe': 'mesure reprise d\'un autre lecteur',
    'remplacee': 'portée reprise d\'un autre lecteur',
    'base_autre': 'page lue par le second lecteur',
    'octave': 'portée descendue d\'une octave',
    'sans_syllabe': 'notes sans syllabe',
    'mot_coupe': 'mot coupé : une syllabe ou une note en trop ou en moins',
    'tessiture': 'note très loin des autres notes de la voix',
    'saut': 'grand saut',
    'silences': 'silence alors que les autres voix chantent',
    'vide': 'rien à chanter alors que la voix chante avant et après',
    'rythme': 'rythme différent des autres voix',
    'rare': 'durée inhabituelle',
    'nolet': 'triolet (ou autre n-olet)',
    'alteration': 'altération hors de la tonalité',
    'voix': 'nombre de voix inhabituel',
    'accords': 'accord inhabituel',
    'page_duree': 'beaucoup de mesures de la page ne tombent pas juste',
    'chiffrage': 'le chiffrage semble mal lu sur cette page',
    'perdues': "l'autre lecteur lit plus de notes",
    'voisins': 'les mesures voisines sont douteuses',
    'colonne': 'les autres voix sont douteuses ici',
    'cle_octave': 'clé de sol octaviée (ténor) ?',
    'mince': "moins de notes ensemble que d'habitude (voix ou note d'accord perdue ?)",
    'page_desaccord': 'les lecteurs se contredisent sur toute la page',
}


_ORIGINE = {}  # signaux de la partition d'avant la séparation (elle ne change pas pendant qu'on corrige)
PROPRES = ('duree', 'chiffrage', 'page_duree')  # signaux qui suivent les corrections : toujours sur les portées corrigées


def _signaux_origine(ctx):
    """{(portée lue, rang): signaux} de la partition telle que lue, avant qu'elle ait une portée par pupitre, et
    {(portée lue, rang): [notes à entourer]}."""
    cle = (str(ctx.origine), ctx.origine.stat().st_mtime_ns)
    if cle not in _ORIGINE:
        racine = ET.parse(ctx.origine).getroot()
        dec = 0 if racine.get('entier') == '1' else ctx.decalage
        avant = Contexte(racine, ctx.lecteurs, ctx.journal, dec, grille=ctx.grille, seul=ctx.seul)
        _ORIGINE.clear()
        lu = lit(racine)
        _ORIGINE[cle] = ({(u['portee'], u['mesure']): u['signaux'] for u in signaux(lu, avant)}, _choisies(lu, avant))
    return _ORIGINE[cle]


def signaux_separes(racine, lu, ctx):
    """signaux() d'une partition séparée en une portée par pupitre (separation.py). Les lecteurs du scan ont lu les portées
    d'avant, et les poids sont appris sur elles : chaque mesure prend les signaux de la portée dont elle vient (attribut
    « origine ») ; seul le compte des temps se fait sur les portées corrigées."""
    if ctx.origine is None:
        # partition séparée dont le fichier d'origine manque : ses portées ne sont pas celles des lecteurs
        return signaux(lu, Contexte(racine, seul=ctx.seul) if racine.get('separee') == '1' else ctx)
    avant, _ = _signaux_origine(ctx)
    parts = [p.findall('measure') for p in racine.findall('part')]
    rangs = racine.get('rangs') == '1'
    out = []
    for u in signaux(lu, Contexte(racine, seul=ctx.seul)):
        m = parts[u['part']][u['mesure']]
        origines = (m.get('origine') or '').split()
        try:
            cle = int(origines[u['staff'] - 1]), int(m.get('lu')) if rangs else u['mesure']
        except (IndexError, TypeError, ValueError):
            cle = None  # mesure ajoutée dans l'éditeur
        if cle is not None:
            sig = {k: v for k, v in avant.get(cle, {}).items() if k not in PROPRES}
            u = dict(u, signaux=dict(sig, **{k: v for k, v in u['signaux'].items() if k in PROPRES}))
        out.append(u)
    return out


def _choisies(lu, ctx, voulues=None):
    poids = POIDS_NOTES_HOMR if getattr(ctx, 'seul', False) else POIDS_NOTES
    return {cle: choisit_notes(couples, poids) for cle, couples in signaux_notes(lu, ctx, voulues).items()}


def notes_douteuses(racine, lu, ctx):
    """{(portée, rang): [identifiants des notes ou silences à entourer]} de la partition corrigée. Une mesure corrigée par
    l'utilisateur n'est plus comparée aux lecteurs ; une partition séparée en une portée par pupitre reprend les notes
    choisies sur les portées d'avant (celles des lecteurs), retrouvées par leur place et leur hauteur."""
    corrigees = {(k, mi) for k, p in enumerate(lu['portees']) for mi in range(len(p['mesures']))
                 if (p['part'], mi) in ctx.vues}
    separee = racine.get('separee') == '1'
    if separee and ctx.origine is not None:
        out, freres = {}, defaultdict(list)
        _, avant = _signaux_origine(ctx)
        parts = [p.findall('measure') for p in racine.findall('part')]
        rangs = racine.get('rangs') == '1'
        for k, p in enumerate(lu['portees']):
            for mi in range(len(p['mesures'])):
                m = parts[p['part']][mi]
                try:
                    cle = int((m.get('origine') or '').split()[p['staff'] - 1]), int(m.get('lu')) if rangs else mi
                except (IndexError, TypeError, ValueError):
                    continue  # mesure ajoutée dans l'éditeur
                if (k, mi) not in corrigees:
                    freres[(cle, mi)].append(k)
        for (cle, mi), ks in freres.items():
            for n in avant.get(cle, []):
                trouves = [(k, x) for k in ks for x in lu['portees'][k]['mesures'][mi]['notes']
                           if not x['cache'] and x['t'] == n['t'] and x['pitch'] == n['pitch']]
                if not trouves:  # un silence refait par la séparation
                    els = [(k, x) for k in ks for x in lu['portees'][k]['mesures'][mi]['notes'] if not x['cache']]
                    i = couvre([x for _, x in els], n['t'])
                    trouves = [] if i is None else [els[i]]
                for k, x in trouves:
                    if x['id'] not in out.setdefault((k, mi), []):
                        out[(k, mi)].append(x['id'])
    else:
        seul = Contexte(racine, seul=ctx.seul) if separee else ctx
        out = {cle: [n['id'] for n in ns] for cle, ns in _choisies(lu, seul).items() if cle not in corrigees}
    if corrigees:
        sans = Contexte(racine, seul=ctx.seul)
        out.update({cle: [n['id'] for n in ns] for cle, ns in _choisies(lu, sans, corrigees).items()})
    return out


def doutes(racine, ctx=None, poids=None, seuil=None):
    """Mesures douteuses de la partition corrigée, dans l'ordre de la partition : [{'mesure' (id « m<partie>-<rang> »),
    'rang', 'num', 'part', 'staff', 'portee', 'indice', 'raisons', 'voix', 'notes' (à entourer)}], indice ≥ seuil, sans les mesures marquées
    justes ; les mesures corrigées n'y restent que par le compte des temps."""
    ctx = ctx or Contexte(racine)
    seuil = seuil_de(ctx) if seuil is None else seuil
    lu = lit(racine)
    poids = poids or poids_de(ctx)
    out = []
    entourees = notes_douteuses(racine, lu, ctx)
    for u in signaux_separes(racine, lu, ctx):
        cle = (u['part'], u['mesure'])
        if cle in ctx.justes:
            continue
        sig = u['signaux']
        if cle in ctx.vues:
            sig = {k: v for k, v in sig.items() if k in DURS}
        x = indice(sig, poids)
        if x < seuil:
            continue
        # raisons dans l'ordre de leur poids, le compte des temps (sûr) d'abord ; celles du voisinage (page, autres
        # voix, mesures voisines) en dernier
        contributions = sorted(((k == 'duree', k not in CONTEXTE, poids['signaux'].get(k, 0) * v, k)
                                for k, v in sig.items()), reverse=True)
        contributions = [(1.0 if k == 'duree' else c, k) for _, _, c, k in contributions]
        raisons = []
        for c, k in contributions:
            if c <= 0.2:
                continue
            if k == 'duree':
                for v, f in sorted(u['voix'].items()):
                    raisons.append(f'voix {v} : {_temps(f)} au lieu de {_temps(u["attendu"])}')
            elif RAISONS.get(k, k) not in raisons:
                raisons.append(RAISONS.get(k, k))
        if sig.get('chiffrage'):
            raisons.insert(0, f"{RAISONS['chiffrage']} (les mesures y font {_temps(u['attendu'])})")
        # une partie plus longue que la première (pages d'un scan mal assemblées) : ses mesures en plus n'ont pas de
        # rang dans lu['mesures'] ; la mesure douteuse reste montrée (sinon IndexError et le scan semble sans doute)
        m = lu['mesures'][u['mesure']] if u['mesure'] < len(lu['mesures']) else {'num': str(u['mesure'] + 1)}
        out.append({'mesure': f"m{u['part']}-{u['mesure']}", 'rang': u['mesure'], 'num': m['num'], 'part': u['part'],
                    'staff': u['staff'], 'portee': u['portee'], 'indice': round(x, 3), 'raisons': raisons[:2],
                    'voix': sorted(u['voix']), 'notes': entourees.get((u['portee'], u['mesure']), [])})
    out.sort(key=lambda d: (d['rang'], d['portee']))
    return out


def _temps(q):
    """Durée en noires écrite pour l'utilisateur : « 3 temps », « 2,5 temps »."""
    x = float(q)
    t = f'{x:g}'.replace('.', ',')
    return f'{t} temps'
