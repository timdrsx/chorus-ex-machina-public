"""Paroles dessinées en contours : texte sans police (PDF « vectorisé », imprimante PDF qui met tout en tracés).

Le texte n'est plus qu'un ensemble de tracés pleins. On en refait des lettres : chaque contour et ses trous forment
un morceau ; les morceaux assez hauts (corps des lettres) sont rangés en lignes de texte ; les petits (point du i,
accents, ponctuation, trait d'union) rejoignent la lettre sous eux ou restent seuls. La ligne de base de chaque ligne
et la position de chaque lettre par rapport à elle s'estiment ensemble ; une même lettre d'une même police, à la même
taille, a partout le même dessin : ces dessins identiques forment une « police » dont chaque dessin est reconnu une
fois, comme une police sans table de caractères (`lettres.py` : descripteurs, hauteurs comparées à celles de la
police, une lettre par dessin, modèle de langue). La taille (em) de chaque police est celle qui rend ses dessins les
plus ressemblants aux lettres de référence. Les mots sont coupés aux blancs, les syllabes aux traits d'union.
Banc : essais/banc_paroles_contours.py (PDF lisibles convertis en contours, paroles comparées à celles d'origine).
"""
import re
from collections import defaultdict

import numpy as np

from . import cession, formes, lettres

PETIT = 0.6  # morceau plus bas que cette part de la hauteur médiane : point, accent, ponctuation
MIN_LIGNE = 4  # morceaux au moins sur une ligne de texte (toute la largeur de la page)
SEUIL_MOT = 0.75
SEUIL_POLICE = 0.3  # score médian des lettres d'une « police » au-delà duquel ce n'est pas du texte  # score de forme au-delà duquel une lettre d'un mot est laissée de côté
ESPACE = 0.2  # blanc (em) au-delà duquel deux lettres sont dans deux mots
ECHANTILLON = 12  # dessins les plus fréquents d'une police, sur lesquels sa taille est choisie


class Morceau:
    """Un contour et ses trous (coordonnées de la page, y vers le bas)."""
    __slots__ = ('cs', 'x0', 'y0', 'x1', 'y1', 'musique')

    def __init__(self, b, cs):
        self.cs, self.musique = cs, False
        self.x0, self.y0, self.x1, self.y1 = b

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def yc(self):
        return (self.y0 + self.y1) / 2

    @property
    def xc(self):
        return (self.x0 + self.x1) / 2


class Lettre:
    """Morceaux d'une même lettre (le i et son point, le e et son accent). Sa boîte est tenue à jour par ajoute :
    demandée des millions de fois par page, elle n'est pas recalculée à chaque fois."""
    __slots__ = ('ms', 'cle', 'x0', 'y0', 'x1', 'y1')

    def __init__(self, m):
        self.ms = [m]
        self.cle = None
        self.x0, self.y0, self.x1, self.y1 = m.x0, m.y0, m.x1, m.y1

    def ajoute(self, m):
        self.ms.append(m)
        self.x0, self.y0 = min(self.x0, m.x0), min(self.y0, m.y0)
        self.x1, self.y1 = max(self.x1, m.x1), max(self.y1, m.y1)


def _morceaux(page, portees):
    """Morceaux des tracés pleins hors des portées, de la taille d'une lettre."""
    from . import texte_pdf
    sp = float(np.median([st.sp for st in portees])) if portees else 2.0
    # symboles reconnus comme musique (formes.reconnait_contours, quand la page a été lue en contours) : marqués
    # (symboles et ligatures ; pas les traits verticaux, qui peuvent être des « l » et des « I »)
    boites = list(getattr(page, '_boites_glyphes', None) or [])
    boites += [(min(q.x for q in pl), min(q.y for q in pl), max(q.x for q in pl), max(q.y for q in pl))
               for pl in getattr(page, '_polys_glyphes', None) or []]
    musique = np.array(boites, float).reshape(-1, 4)
    out = []
    for d in texte_pdf.traces(page):
        if d.get('fill') is None or not d['items']:
            continue
        r = d['rect']
        if r.height > 6 * sp or r.width > 40 * sp:
            continue
        for b, cs in formes._symboles(d, sp):
            h, w = b[3] - b[1], b[2] - b[0]
            if h > 4 * sp or w > 4 * sp or (h < 0.05 * sp and w < 0.05 * sp):
                continue
            yc = (b[1] + b[3]) / 2
            # dans une portée : musique
            if any(st.top - 0.3 * st.sp < yc < st.bottom + 0.3 * st.sp and st.x0 - st.sp < b[0] < st.x1 + st.sp
                   for st in portees):
                continue
            xc = (b[0] + b[2]) / 2
            m = Morceau(b, cs)
            m.musique = bool(len(musique) and np.any((musique[:, 0] - 0.2 <= xc) & (xc <= musique[:, 2] + 0.2)
                                                     & (musique[:, 1] - 0.2 <= yc) & (yc <= musique[:, 3] + 0.2)))
            out.append(m)
    return out


def _lignes(corps):
    """Corps de lettres rangés en lignes de texte : centres triés par hauteur, coupés là où un vide les sépare,
    puis chaque groupe découpé en lignes séparées horizontalement (deux colonnes à la même hauteur restent deux)
    -> (lignes, morceaux rendus aux petits)."""
    if not corps:
        return []
    corps = sorted(corps, key=lambda m: m.yc)
    h = float(np.median([m.h for m in corps]))
    groupes, cur = [], [corps[0]]
    for a, b in zip(corps, corps[1:]):
        if b.yc - a.yc > 0.35 * min(h, a.h, b.h):
            groupes.append(cur)
            cur = []
        cur.append(b)
    groupes.append(cur)
    lignes, rejetes = [], []
    for g in groupes:
        if all(m.musique or m.x1 - m.x0 < 0.3 * m.h for m in g) or 2 * sum(m.musique for m in g) >= len(g):
            # que des symboles reconnus et des traits verticaux (hampes), ou surtout des symboles (notes sous la
            # portée, avec des altérations inconnues de la bibliothèque) : pas une ligne de texte
            continue
        if len(g) < MIN_LIGNE:
            # presque rien sur toute la largeur de la page : apostrophes ou guillemets au-dessus d'une ligne (ils la
            # rejoindront comme petits morceaux), nuances « p », « mf » d'une police musicale inconnue
            rejetes += g
            continue
        g.sort(key=lambda m: m.x0)
        hg = float(np.median([m.h for m in g]))
        ligne = [g[0]]
        for a in g[1:]:
            if a.x0 - max(m.x1 for m in ligne) > 4 * hg:
                lignes.append(ligne)
                ligne = []
            ligne.append(a)
        lignes.append(ligne)
    return lignes, rejetes


def _sans_rangs_de_petits(groupes, petits):
    """Une rangée de morceaux plus petits que les lettres d'une ligne voisine et posée dans le haut de sa bande
    (apostrophes, guillemets) ou dans le bas (virgules, points) n'est pas une ligne : ses morceaux redeviennent des
    petits, qui rejoignent ensuite cette ligne."""
    infos = [(len(g), float(np.median([m.h for m in g])), min(m.y0 for m in g), max(m.y1 for m in g),
              min(m.x0 for m in g), max(m.x1 for m in g)) for g in groupes]
    garde = []
    for g, (n, h, y0, y1, x0, x1) in zip(groupes, infos):
        def dans_la_bande(nm, hm, ym0, ym1, xm0, xm1):
            milieu = (ym0 + ym1) / 2
            return (nm >= 3 and hm > 1.25 * h and xm0 - 3 * hm < x1 and x0 < xm1 + 3 * hm
                    and ((ym0 - 0.3 * hm <= y0 and y1 < milieu) or (y0 > milieu and y1 <= ym1 + 0.5 * hm)))
        if any(dans_la_bande(*i) for i in infos):
            petits = petits + g
        else:
            garde.append(g)
    return garde, petits


def _lettres(ligne):
    """Lettres d'une ligne : corps qui se recouvrent horizontalement réunis."""
    lets = []
    for m in sorted(ligne, key=lambda m: m.x0):
        if lets and min(m.x1, lets[-1].x1) - max(m.x0, lets[-1].x0) > 0.5 * min(m.x1 - m.x0, lets[-1].x1 - lets[-1].x0):
            lets[-1].ajoute(m)
        else:
            lets.append(Lettre(m))
    return lets


def _sans_musique(lets, h):
    """Une lettre reconnue comme symbole musical (formes.reconnait_contours) n'en est une que collée à d'autres
    lettres de sa ligne (un « n » pris pour un symbole, au milieu d'un mot)."""
    def musique(l_):
        return all(m.musique for m in l_.ms)
    return [l_ for i, l_ in enumerate(lets) if not musique(l_) or any(
        0 <= j < len(lets) and not musique(lets[j]) and max(lets[j].x0 - l_.x1, l_.x0 - lets[j].x1) < 0.5 * h
        for j in (i - 1, i + 1))]


def _petits(lignes, hauteurs, petits):
    """Petits morceaux posés sur les lignes : juste au-dessus ou au-dessous d'une lettre (point, accent, cédille), ils
    la rejoignent (la plus proche, toutes lignes confondues : une liaison ou une autre ligne voisine n'en prend pas) ;
    sinon, dans la bande d'une ligne, ils sont une lettre à part (ponctuation, trait d'union, apostrophe)."""
    tous = [(l_, h) for lets, h in zip(lignes, hauteurs) for l_ in lets]
    bandes = [(min(l_.y0 for l_ in lets), max(l_.y1 for l_ in lets), min(l_.x0 for l_ in lets),
               max(l_.x1 for l_ in lets)) for lets in lignes]
    ajouts = []
    for m in petits:
        w = m.x1 - m.x0
        proches = []
        for n, (l_, h) in enumerate(tous):
            # recouvrement, ou centre juste au-dessus pour un point (point d'un i penché, décalé vers la droite ; pas
            # une apostrophe, plus haute, posée entre deux lettres)
            if min(m.x1, l_.x1) - max(m.x0, l_.x0) <= 0.4 * w and (m.h > 0.3 * h or max(l_.x0 - m.xc, m.xc - l_.x1) > 0.08 * h):
                continue
            ecart = l_.y0 - m.y1 if m.yc < l_.y0 else m.y0 - l_.y1 if m.yc > l_.y1 else None
            if ecart is not None and -0.3 * h < ecart < (0.6 if m.yc < l_.y0 else 0.3) * h:
                # (la lettre sous le centre du petit morceau d'abord, puis la plus proche verticalement ; à égalité,
                # la première dans l'ordre des lignes : l'adresse en mémoire départageait autrement à chaque lancement)
                proches.append((max(0.0, l_.x0 - m.xc, m.xc - l_.x1), abs(ecart), n, l_))
        if proches:
            ajouts.append((min(proches)[3], m))
            continue
        dans = [(abs(y1 - m.y1), i) for i, (y0, y1, x0, x1) in enumerate(bandes)
                if y0 - 0.2 * hauteurs[i] < m.yc < y1 + 0.2 * hauteurs[i] and x0 - 4 * hauteurs[i] < m.x0 < x1 + 4 * hauteurs[i]]
        if dans:
            ajouts.append((min(dans)[1], m))
    for cible, m in ajouts:
        if isinstance(cible, Lettre):
            cible.ajoute(m)
        else:
            # deux petits l'un sur l'autre (deux-points, point-virgule) : une seule lettre
            seul = [l_ for l_ in lignes[cible] if len(l_.ms) == 1 and l_.ms[0] in petits
                    and min(m.x1, l_.x1) - max(m.x0, l_.x0) > 0.5 * min(m.x1 - m.x0, l_.x1 - l_.x0)]
            if seul:
                seul[0].ajoute(m)
            else:
                lignes[cible].append(Lettre(m))
    for lets in lignes:
        lets.sort(key=lambda l_: l_.x0)


def _cles(lignes):
    """Numéro de dessin de chaque lettre : deux lettres de même dessin (même police, même taille) ont la même suite
    de points relative à leur boîte, au bruit de calcul près (0,05 pt)."""
    reps = defaultdict(list)  # nombre de points de chaque contour -> [(points, numéro)]
    n = 0
    for lets in lignes:
        for l_ in lets:
            cs = [c for m in sorted(l_.ms, key=lambda m: (m.x0, m.y0)) for c in m.cs]
            pts = np.array([q for c in cs for q in c], float) - (l_.x0, l_.y0)
            forme = tuple(len(c) for c in cs)
            for p, k in reps[forme]:
                if np.abs(p - pts).max() < 0.05:
                    l_.cle = k
                    break
            else:
                reps[forme].append((pts, n))
                l_.cle = n
                n += 1


def _bases(lignes):
    """Ligne de base de chaque ligne et décalage de chaque dessin par rapport à elle (descendantes, virgules),
    estimés ensemble : la base est la médiane des bas des lettres corrigés de leur décalage, et le décalage d'un
    dessin la médiane de ses écarts aux bases."""
    dec = defaultdict(float)
    bases = [0.0] * len(lignes)
    for _ in range(3):
        bases = [float(np.median([l_.y1 - dec[l_.cle] for l_ in lets])) for lets in lignes]
        ecarts = defaultdict(list)
        for b, lets in zip(bases, lignes):
            for l_ in lets:
                ecarts[l_.cle].append(l_.y1 - b)
        dec = defaultdict(float, {k: float(np.median(v)) for k, v in ecarts.items()})
    return bases, dec


def _descripteurs(dessins, em):
    """{clé: descripteur de lettres.py} des dessins (clé -> (lettre, base de sa ligne)), à la taille em."""
    out = {}
    for k, (let, b) in dessins.items():
        polys = [[((x - let.x0) / em, (b - y) / em) for x, y in c] for m in let.ms for c in m.cs]
        # (gardé : le même dessin revient d'une page à l'autre, souvent à la même taille et sur la même base ; la clé
        # est faite des points exacts, le descripteur est donc celui qu'on aurait calculé)
        cle = (tuple(len(c) for c in polys), np.array([q for c in polys for q in c], float).tobytes())
        if cle not in _DESCRIPTEURS:
            if len(_DESCRIPTEURS) > 20000:
                _DESCRIPTEURS.clear()  # le serveur tourne longtemps : la mémoire reste bornée
            _DESCRIPTEURS[cle] = lettres.descripteur(polys)
        d = _DESCRIPTEURS[cle]
        if d is not None:
            out[k] = d
    return out


_DESCRIPTEURS = {}


def _scores(bib, d):
    """bib.scores(d), gardé : les mêmes dessins reviennent d'une page à l'autre. Clé exacte : avec une géométrie
    arrondie, deux dessins voisins se partageaient les scores du premier venu, et la lecture d'un PDF pouvait dépendre
    de ce qui avait été lu avant dans le même processus."""
    cle = (d['im'].tobytes(), d['geo'].tobytes(), d['topo'].tobytes())
    if cle not in _VUS:
        if len(_VUS) > 20000:
            _VUS.clear()  # le serveur tourne longtemps : la mémoire reste bornée
        _VUS[cle] = bib.scores(d)
    return dict(_VUS[cle])


_VUS = {}


class _Bib:
    """La bibliothèque de lettres, avec ses scores gardés (même interface pour lettres.ajuste_police)."""
    def __init__(self, bib):
        self.bib = bib

    def scores(self, d):
        return _scores(self.bib, d)


def _police(cles, dessins, poids):
    """Taille (em) d'une police (ensemble de dessins) -> (em, {clé: {lettre: score}}). Une première taille vient de la
    hauteur médiane des dessins ; ses dessins les plus fréquents, reconnus à cette taille, la corrigent : la hauteur
    de chacun au-dessus de la ligne de base, rapportée à celle de la lettre reconnue dans les polices de référence."""
    bib = lettres.bibliotheque()
    ref = _hauteurs_ref(bib)
    em = float(np.median([dessins[k][0].y1 - dessins[k][0].y0 for k in cles])) / 0.6
    frequents = sorted(cles, key=lambda k: -poids[k])[:ECHANTILLON]
    for _ in range(2):
        rapports = []
        for k, d in _descripteurs({k: dessins[k] for k in frequents}, em).items():
            cession.cede()  # site : moteur.cession
            sc = _scores(bib, d)
            ch = min(sc, key=sc.get) if sc else None
            if ch in ref and sc[ch] < 0.3:
                rapports += [(dessins[k][1] - dessins[k][0].y0) / ref[ch]] * poids[k]
        if len(rapports) < 3:
            break
        em = float(np.median(rapports))
    return em, lettres.ajuste_police(_Bib(bib), _descripteurs({k: dessins[k] for k in cles}, em), deplace=False)


_REF = {}


def _hauteurs_ref(bib):
    """Hauteur médiane (em) au-dessus de la ligne de base des lettres et chiffres des polices de référence."""
    if not _REF:
        par = defaultdict(list)
        for ch, g in zip(bib.ch, bib.geo):
            if ch.isalnum():
                par[ch].append(g[1])
        _REF.update({ch: float(np.median(v)) for ch, v in par.items() if np.median(v) > 0.3})
    return _REF


def _polices(lignes):
    """Lignes groupées par police : deux lignes qui partagent des dessins sont dans la même police et la même taille.
    Un ou deux dessins communs ne suffisent pas : le numéro « 1. » d'un couplet en italique a le dessin de celui des
    couplets droits, et les lettres des deux polices ne doivent pas être jugées ensemble."""
    cles = [{l_.cle for l_ in lets} for lets in lignes]
    parent = list(range(len(lignes)))

    def racine(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    par_cle = defaultdict(list)
    for i, c in enumerate(cles):
        for k in c:
            par_cle[k].append(i)
    for i, c in enumerate(cles):
        voisins = {j for k in c for j in par_cle[k] if j < i}
        for j in voisins:
            if len(c & cles[j]) >= min(3, (min(len(c), len(cles[j])) + 1) // 2):
                parent[racine(i)] = racine(j)
    groupes = defaultdict(list)
    for i in range(len(lignes)):
        groupes[racine(i)].append(i)
    return list(groupes.values())


def _tiret(let, base, em):
    """Trait d'union : un seul morceau plat, plus large que haut, à mi-hauteur des minuscules."""
    if len(let.ms) != 1:
        return False
    h, w = let.y1 - let.y0, let.x1 - let.x0
    return h < 0.12 * em and 0.12 * em < w < 0.7 * em and w > 1.8 * h and 0.12 * em < base - (let.y0 + let.y1) / 2 < 0.45 * em


def _mots_entiers(mots, decoupe):
    """Syllabes d'une même ligne réunies par les traits d'union dessinés (pour la liste de mots de lettres.py)."""
    out, prec = [], None
    for m, (_, b, lie) in zip(mots, decoupe):
        if prec is not None and prec[2] and prec[1] == b:
            out[-1].append(m)
        else:
            out.append([m])
        prec = (m, b, lie)
    return out


def syllabes(page, portees):
    """Syllabes du texte en contours de la page, au format de texte_pdf.syllabes_page, et traits d'union [(x, y)]."""
    ms = _morceaux(page, portees)
    if len(ms) < 2:
        return [], []
    hmed = float(np.median([m.h for m in ms]))
    # (un symbole reconnu comme musique n'est pas une lettre ; mais un point reconnu comme point de durée peut être
    # celui d'un i)
    corps = [m for m in ms if m.h >= PETIT * hmed or (m.x1 - m.x0) >= PETIT * hmed]
    petits = [m for m in ms if not (m.h >= PETIT * hmed or (m.x1 - m.x0) >= PETIT * hmed)]
    groupes, rejetes = _lignes(corps)
    groupes, petits = _sans_rangs_de_petits(groupes, petits + rejetes)
    lignes, hauteurs = [], []
    for g in groupes:
        h = float(np.median([m.h for m in g]))
        lets = _sans_musique(_lettres(g), h)
        if lets:
            lignes.append(lets)
            hauteurs.append(h)
    _petits(lignes, hauteurs, petits)
    _cles(lignes)
    bases, dec = _bases(lignes)
    out, tirets = [], []
    for num, g in enumerate(_polices(lignes)):
        cession.cede()
        # un exemplaire de chaque dessin, posé sur la base de sa ligne corrigée de son décalage
        dessins, poids = {}, defaultdict(int)
        for i in g:
            for l_ in lignes[i]:
                poids[l_.cle] += 1
                if l_.cle not in dessins:
                    dessins[l_.cle] = (l_, l_.y1 - dec[l_.cle])
        if sum(poids.values()) < 3:
            continue  # trait isolé (liaison, soufflet) : pas du texte
        em, tab = _police(list(dessins), dessins, poids)
        meilleurs = [min(tab[k].values()) for k in dessins for _ in range(poids[k]) if tab.get(k)]
        if not meilleurs or (len(dessins) <= 3 and float(np.median(meilleurs)) > SEUIL_POLICE):
            # deux ou trois dessins qui ne ressemblent pas à des lettres : nuances (« p », « mf ») d'une police
            # musicale inconnue ; une vraie police, même manuscrite et mal reconnue, a bien plus de dessins
            continue
        mots, decoupe = [], []
        for i in g:
            b = bases[i]
            mot_, prec = [], None
            for l_ in lignes[i] + [None]:
                if l_ is not None and _tiret(l_, b, em):
                    tirets.append(((l_.x0 + l_.x1) / 2, b))
                    l_ = 'tiret'
                if mot_ and (l_ is None or l_ == 'tiret' or l_.x0 - prec.x1 > ESPACE * em):
                    mots.append([x.cle for x in mot_])
                    decoupe.append((mot_, b, l_ == 'tiret'))
                    mot_ = []
                if isinstance(l_, Lettre):
                    mot_.append(l_)
                    prec = l_
        lg = lettres.langue()
        if lg is not None:
            lettres._selon_la_langue(tab, mots, lg, lies=_mots_entiers(mots, decoupe), deplace=False)
        for mot_, b, lie in decoupe:
            cands = [tab.get(l_.cle, {}) for l_ in mot_]
            lu = lettres.mot(cands)
            # dans un mot, une lettre mal reconnue (police manuscrite) reste la plus ressemblante : le texte en contours
            # n'a pas d'autre lecture
            seuil = SEUIL_MOT if len(mot_) > 1 else lettres.SEUIL
            t = ''.join(ch if cd and cd.get(ch, 9) <= seuil else '' for ch, cd in zip(lu, cands))
            t = t.replace("''", '"').replace('’’', '"')  # guillemets droits : deux apostrophes côte à côte
            if t in ('-', '–'):
                tirets.append(((mot_[0].x0 + mot_[-1].x1) / 2, b))  # trait d'union reconnu comme une lettre
                continue
            if t.endswith(('-', '–')):
                t, lie = t.rstrip('-–'), True  # trait d'union reconnu comme une lettre
            if not re.search(r'[^\W\d_]', t):
                continue  # ni lettre ni syllabe : ponctuation, chiffres, morceau de symbole
            x0, x1 = mot_[0].x0, mot_[-1].x1
            out.append({'t': t, 'x': (x0 + x1) / 2, 'x0': x0, 'y': b, 'lie': lie, 'taille': em,
                        'police': f'contours{num}'})
    return out, tirets
