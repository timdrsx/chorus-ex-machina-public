"""Partitions de référence des vrais scans (chantier 08) : lectures indépendantes d'une page par Claude, et
certification des mesures sur lesquelles elles s'accordent.

Lecture A : la page en bandes, transcrite d'un bloc (lecture_ia.lit_page, consigne du chantier S).
Lecture B : chaque portée isolée et agrandie, une image par portée, avec une autre consigne ; elle ne voit ni A ni le
moteur. Une mesure d'une portée est certifiée si A et B donnent les mêmes notes (attaque, durée, hauteur) et si chaque
voix remplit la mesure ; les paroles se certifient à part (mêmes syllabes sur les mêmes attaques).

Les appels passent par l'abonnement : ANTHROPIC_API_KEY est retirée de l'environnement de ce script.
Les données (base, bancs, caches) sont celles du dossier principal du dépôt, même depuis un worktree.
"""
import os
import subprocess
import sys
import threading
from collections import Counter
from fractions import Fraction as F
from pathlib import Path

os.environ.pop('ANTHROPIC_API_KEY', None)  # sinon `claude -p` est facturé à l'usage au lieu de l'abonnement
os.environ.setdefault('CHORUS_RELECTURE_DELAI', '900')
ICI = Path(__file__).resolve().parent
sys.path[:0] = [str(ICI.parent / 'appli'), str(ICI)]
from moteur import lecture_ia, relecture  # noqa: E402


def dossier_principal():
    """Dossier du dépôt principal (celui des données hors git), même si ce fichier est dans un worktree."""
    p = subprocess.run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=ICI,
                       capture_output=True, text=True)
    return Path(p.stdout.strip()).parent if p.returncode == 0 and p.stdout.strip() else ICI.parent


DONNEES = dossier_principal()
SORTIE = DONNEES / 'livraisons' / '08'
CACHE = SORTIE / 'cache'
CACHE_S = DONNEES / 'livraisons' / 'S' / 'cache'
MODELE = 'opus'
LARGEUR = 2000  # largeur visée d'une image de portée, en pixels

CONSIGNE_B = (
    "Tu es un lecteur de musique très rigoureux. Tu lis une portée à la fois, tête de note par tête de note, en "
    "comptant les lignes et interlignes. Tu écris ce qui est imprimé, même si cela te paraît faux. Réponds seulement "
    "par le JSON demandé.")

FORMAT_B = """Voici {n} images. Chacune montre UNE portée d'une page de chant choral scannée, agrandie : c'est la portée
entière, de 5 lignes, au milieu de l'image. On peut voir au-dessus ou au-dessous des bouts des portées voisines ou de
leurs paroles : ne les transcris pas.

Rends « portees » : exactement {n} éléments, dans l'ordre des images. Pour chacun :
- « cle » : G, G8 (clé de sol avec un petit 8 dessous), F, C3 ou C4 ;
- « armure » : nombre de dièses (positif) ou de bémols (négatif) à la clé ;
- « mesures » : une entrée par mesure, de gauche à droite, délimitées par les barres de mesure. Pour chaque mesure,
  « chiffrage » (« 3/4 », « C », « C| ») s'il est imprimé dans cette mesure, sinon chaîne vide, et « voix ».

« voix » : une chaîne par voix. Une seule si toutes les notes ont le même rythme (les accords se notent avec « + »).
Deux si des hampes vers le haut et vers le bas ont des rythmes différents au même moment ; la voix aux hampes vers le
haut d'abord. Chaque chaîne est une suite d'éléments séparés par des espaces, dans l'ordre du temps :
- note : lettre anglaise, altération, octave, « : », durée en noires. Do du milieu = C4. Applique l'armure et les
  altérations accidentelles, qui valent jusqu'à la barre : Bb3:1, F#4:0.5. En clé G8, lis comme en clé de sol simple.
  Durées : 4 ronde, 3 blanche pointée, 2 blanche, 1.5 noire pointée, 1 noire, 0.75 croche pointée, 0.5 croche,
  0.25 double croche ; triolet : 1/3 la croche, 2/3 la noire ;
- accord : D4+F4:2 ; silence : R:1 ; pause d'une mesure entière : R:durée de la mesure ;
- « ~ » après la durée si une liaison relie la note à la suivante DE MÊME HAUTEUR (F4:4~) ; rien pour une liaison
  d'expression entre deux hauteurs différentes ;
- syllabe chantée sur la note, entre crochets, telle qu'imprimée sous CETTE portée : A4:1[sei-] B4:1[gneur]. Un « - »
  final si le mot continue. S'il y a plusieurs lignes de paroles, sépare-les par « | », de haut en bas : [Glo-|Ky-],
  une ligne vide restant vide : [|Ky-]. Une ligne qui suit le rythme de la voix du bas va sur la voix du bas.
  Pas de crochets sur une note sans syllabe. Une espace dans une syllabe s'écrit « _ ». Les numéros de couplet, les
  nuances et les indications de jeu ne sont pas des paroles.

Vérifie chaque mesure avant de l'écrire : la somme des durées de chaque voix doit faire la mesure, et chaque hauteur
doit correspondre à la ligne ou à l'interligne de la tête."""

SCHEMA_B = {
    'type': 'object',
    'properties': {'portees': {'type': 'array', 'items': {
        'type': 'object',
        'properties': {
            'cle': {'type': 'string'}, 'armure': {'type': 'integer'},
            'mesures': {'type': 'array', 'items': {
                'type': 'object',
                'properties': {'chiffrage': {'type': 'string'},
                               'voix': {'type': 'array', 'items': {'type': 'string'}}},
                'required': ['chiffrage', 'voix'], 'additionalProperties': False}}},
        'required': ['cle', 'armure', 'mesures'], 'additionalProperties': False}}},
    'required': ['portees'], 'additionalProperties': False}


# --- images et appels -------------------------------------------------------------------------------------------

def pages_scan(pdf):
    """PNG des pages d'un scan, redessinées à la résolution de l'image scannée (entre 150 et 300 dpi), en cache."""
    import hashlib
    import pymupdf
    d = SORTIE / 'pages' / hashlib.sha256(Path(pdf).read_bytes()).hexdigest()[:16]
    doc = pymupdf.open(pdf)
    out = []
    for n, page in enumerate(doc, 1):
        f = d / f'p{n}.png'
        if not f.exists():
            d.mkdir(parents=True, exist_ok=True)
            natif = max((i[2] / (page.rect.width / 72) for i in page.get_images()), default=200)
            page.get_pixmap(dpi=int(min(300, max(150, natif))), colorspace=pymupdf.csGRAY).save(str(f))
        out.append(f)
    return out


def images_portees(png):
    """Une image agrandie par portée de la page redressée, avec ce qui l'entoure jusqu'aux portées voisines."""
    from PIL import Image
    im = relecture.redresse(Image.open(png).convert('L'))
    ps = relecture.portees_image(im)
    out = []
    for k, (haut, bas, inter) in enumerate(ps):
        y0 = max(0, haut - 7 * inter, ps[k - 1][1] + inter if k else 0)
        y1 = min(im.size[1], bas + 11 * inter, ps[k + 1][0] - inter if k + 1 < len(ps) else im.size[1])
        b = im.crop((0, int(y0), im.size[0], int(y1)))
        z = LARGEUR / b.size[0]
        out.append(b.resize((LARGEUR, max(1, int(b.size[1] * z))), Image.LANCZOS))
    return out


def lecture_a(png, cache_seul=False, modele=MODELE):
    """Réponse A de la page, prise au cache du chantier S si elle y est."""
    for c in (CACHE_S, CACHE):
        rep, compte = _sans_appel(lecture_ia.lit_page, png, modele=modele, cache=c)
        if rep:
            return rep, compte
    return (None, {}) if cache_seul else lecture_ia.lit_page(png, modele=modele, cache=CACHE)


def lecture_b(png, cache_seul=False, modele=MODELE):
    ims = images_portees(png)
    if not ims:
        return None, {'erreur': 'aucune portée trouvée'}
    args = (FORMAT_B.format(n=len(ims)), ims)
    kw = dict(schema=SCHEMA_B, modele=modele, consigne=CONSIGNE_B, cache=CACHE)
    return _sans_appel(relecture.appelle, *args, **kw) if cache_seul else relecture.appelle(*args, **kw)


class _Subprocess:
    """subprocess vu par relecture : run() refuse l'appel dans les fils qui ne veulent que le cache."""
    fil = threading.local()

    def __getattr__(self, nom):
        return getattr(subprocess, nom)

    def run(self, *a, **k):
        if getattr(self.fil, 'cache_seul', False):
            raise OSError('cache seul')
        return subprocess.run(*a, **k)


relecture.subprocess = _Subprocess()


def _sans_appel(f, *a, **k):
    _Subprocess.fil.cache_seul = True
    try:
        return f(*a, **k)
    finally:
        _Subprocess.fil.cache_seul = False


# --- forme commune ----------------------------------------------------------------------------------------------

def norme(texte):
    import eval_paroles
    return eval_paroles.norme(texte)


def lit_mesure(m, octave=0):
    """{'notes': {(attaque, durée, hauteur)}, 'liees': {(attaque, hauteur)}, 'syl': {(attaque, texte)},
    'totaux': [durée de chaque voix], 'illisible': bool} d'une mesure au format compact."""
    notes, liees, syl, totaux, illisible = set(), set(), set(), [], False
    for v in m.get('voix') or []:
        elements, erreurs = lecture_ia.lit_voix(v)
        illisible |= bool(erreurs)
        t = F(0)
        for d, hs, lie, paroles in elements:
            for h in hs:
                notes.add((t, d, h + 12 * octave))
                if lie:
                    liees.add((t, h + 12 * octave))
            for s in paroles or []:
                if s and norme(s):
                    syl.add((t, norme(s)))
            t += d
        if elements:
            totaux.append(t)
    return {'notes': notes, 'liees': liees, 'syl': syl, 'totaux': totaux, 'illisible': illisible,
            'chiffrage': lecture_ia._chiffrage(m.get('chiffrage'))}


def portees_lues(rep):
    """[(rang du système, [mesures lues])] dans l'ordre des portées de la page. Une réponse B n'a pas de système."""
    if rep is None:
        return []
    if 'systemes' in rep:
        plates = [(si, p) for si, s in enumerate(rep['systemes']) for p in s['portees']]
    else:
        plates = [(None, p) for p in rep['portees']]
    return [(si, [lit_mesure(m, -1 if (p.get('cle') or '').strip().upper() == 'G8' else 0) for m in p['mesures']])
            for si, p in plates]


def decale(notes, k):
    return {(t, d, h + k) for t, d, h in notes}


def octave_commune(a, b):
    """Écart d'octave constant (0, 12 ou -12) entre deux lectures d'une même portée : le petit 8 d'une clé."""
    na = [m['notes'] for m in a]
    nb = [m['notes'] for m in b]
    return max((0, 12, -12), key=lambda k: (sum(len(x & decale(y, k)) for x, y in zip(na, nb)), k == 0))


# --- certification ----------------------------------------------------------------------------------------------

def longueurs(A, B):
    """Durée de chaque mesure de chaque système, d'après le total que donnent le plus de voix des deux lectures ;
    None à égalité de voix : on ne sait pas quelle portée est incomplète, aucune n'est certifiée."""
    votes = {}
    for P in (A, B):
        for (si, _), (_, ms) in zip(A, P):
            for j, m in enumerate(ms):
                votes.setdefault((si, j), Counter()).update(m['totaux'])
    out = {}
    for k, c in votes.items():
        premiers = c.most_common(2)
        if premiers:
            out[k] = premiers[0][0] if len(premiers) == 1 or premiers[0][1] > premiers[1][1] else None
    return out


def certifie(repA, repB):
    """[(système, portée de la page, [ {'notes': bool, 'paroles': bool, 'A': mesure, 'B': mesure} ])], ou [] si les
    deux lectures n'ont pas le même nombre de portées. Une portée dont le nombre de mesures diffère n'est pas
    certifiée."""
    A, B = portees_lues(repA), portees_lues(repB)
    if not A or len(A) != len(B):
        return []
    L = longueurs(A, B)
    out = []
    for k, ((si, a), (_, b)) in enumerate(zip(A, B)):
        meme = len(a) == len(b)
        o = octave_commune(a, b) if meme else 0
        ms = []
        for j, x in enumerate(a):
            y = b[j] if meme else None
            pleine = y is not None and not x['illisible'] and not y['illisible'] and x['totaux'] and y['totaux'] \
                and set(x['totaux']) | set(y['totaux']) == {L.get((si, j))}
            notes = bool(pleine and x['notes'] == decale(y['notes'], o))
            paroles = bool(y is not None and x['syl'] == y['syl']
                           and {t for t, _, _ in x['notes']} == {t for t, _, _ in y['notes']})
            ms.append({'notes': notes, 'paroles': paroles, 'A': x, 'B': y})
        out.append((si, k, ms))
    return out


# --- vérité d'un faux scan --------------------------------------------------------------------------------------

def verite_page(ref, mesures):
    """[ {portée de la vérité: [mesure comme lit_mesure]} ] par système de la page."""
    import eval_paroles
    ms = [m for m in ref['mesures'] if m['n'] in set(mesures) and m.get('passage', 1) == 1]
    systemes = {}
    for m in ms:
        systemes.setdefault(m['sys'], []).append(m)
    out = []
    for _, lm in sorted(systemes.items()):
        s = {}
        for k, p in enumerate(ref['portees']):
            lignes = []
            for m in lm:
                ns = [n for n in p['notes'] if n['mesure'] == m['n'] and n.get('passage', 1) == 1]
                # ensemble : la vérité pose une syllabe sur chaque tête de l'instant, une lecture l'écrit une fois
                syl = set()
                for n in ns:
                    for t in {c: eval_paroles.norme(v['texte']) for c, v in (n.get('paroles') or {}).items()
                              if isinstance(v, dict) and v.get('texte')}.values():
                        if t:
                            syl.add((F(n['t']) - F(m['debut']), t))
                lignes.append({'notes': {(F(n['t']) - F(m['debut']), F(n['dur']), n['pitch']) for n in ns}, 'syl': syl,
                               'n': m['n']})
            s[k] = lignes
        out.append(s)
    return out


def apparie(lues, vraies):
    """Associe les portées lues d'un système à celles de la vérité, dans l'ordre de haut en bas, au plus grand nombre
    de notes communes (programmation dynamique). {rang lu: (portée vraie, octave)}."""
    ks = sorted(vraies)

    def score(a, b):
        n = min(len(a), len(b))
        o = octave_commune(b[:n], a[:n])
        return sum(len(decale(x['notes'], o) & y['notes']) for x, y in zip(a, b)), o
    S = [[score(a, vraies[k]) for k in ks] for a in lues]
    n, m = len(lues), len(ks)
    T = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            T[i][j] = max(T[i - 1][j], T[i][j - 1], T[i - 1][j - 1] + S[i - 1][j - 1][0])
    out, i, j = {}, n, m
    while i and j:
        if S[i - 1][j - 1][0] and T[i][j] == T[i - 1][j - 1] + S[i - 1][j - 1][0]:
            out[i - 1] = (ks[j - 1], S[i - 1][j - 1][1])
            i, j = i - 1, j - 1
        elif T[i][j] == T[i - 1][j]:
            i -= 1
        else:
            j -= 1
    return out
