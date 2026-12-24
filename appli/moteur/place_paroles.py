"""Paroles d'un scan relues ligne entière et posées sur les notes par programmation dynamique.

Audiveris trouve les lignes de paroles mais en lit mal le texte et en perd des syllabes (boîtes manquées, syllabes
collées à la portée). Ici, chaque ligne de paroles qu'il a vue est relue d'un bout à l'autre de la portée par un
lecteur de lignes (ocr_paroles), découpée en syllabes (espaces, traits d'union, numéros de couplet en tête), puis
la suite de syllabes est posée sur les attaques de la portée par programmation dynamique :
- l'ordre est conservé, au plus une syllabe par attaque ;
- une attaque peut rester sans syllabe (mélisme : liaison, prolongation « ___ ») sans coût ;
- une syllabe posée coûte son écart horizontal à l'attaque (en interlignes), une syllabe laissée de côté coûte
  SAUT_SYLLABE, et une syllabe ne va jamais à plus de ECART_MAX interlignes de son attaque.

Positions : la note du MusicXML est à x = largeurs des mesures précédentes du système + default-x (dixièmes), les
lettres lues sont en pixels de la page ; par système, pixels = a + interligne / 10 × dixièmes, « a » estimé par la
médiane des syllabes d'Audiveris rapportée au bord gauche de la portée (rattache_paroles).

Couplets : les lignes d'une portée sont numérotées de haut en bas ; une ligne courte (au plus PARASITE_MAX syllabes
et moins du quart de la plus fournie) n'est pas une ligne de paroles (nuance, indication).
"""
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from statistics import median

from . import fredonne, ocr_paroles
from . import rattache_paroles as RP

SAUT_SYLLABE = 1.5  # interlignes : coût d'une syllabe lue laissée sans note
ECART_MAX = 2.5  # interlignes : une syllabe ne va pas sur une attaque plus loin que cela
RECALAGES = 2  # recalages d'une ligne sur l'écart médian de ses syllabes posées
CONNUES_MIN = 0.2  # part des syllabes connues du lexique sous laquelle une ligne n'est pas des paroles
ACCORD_LECTEURS = 6.0  # bonus (log de fréquence) par lecteur de plus qui a lu la même syllabe
GROUPE = 0.25  # interlignes : attaques confondues (deux voix d'une portée au même instant)
PARASITE_MAX = 4
BANDE_HAUTE = 2.5  # interlignes : au-delà, une bande tient plusieurs lignes de texte (ou du texte et des notes)
CREUX = 0.25  # part du maximum d'encre d'une bande sous laquelle une ligne de pixels sépare deux lignes de texte
BANDE_ALIGNEE = True  # chantier R : bande peu sûre gardée si ses syllabes tombent sous les attaques (bande_paroles)
CONFIANCE_ALIGNEE = 45
ALIGNEES_BANDE = 0.5
PRES_ATTAQUE = 0.25
CONFIANCE_BANDE = 60  # confiance moyenne (sur 100) du lecteur sur une bande pour la prendre pour des paroles
TIRETS = '-–—'
TIRET_COURT, TIRET_LONG, TIRET_EPAIS = 0.25, 2.0, 0.5  # interlignes : longueur et épaisseur d'un trait d'union vu
TIRET_FORME = 1.3  # largeur / hauteur minimale (à 150 dpi un trait d'union est un pavé à peine plus large que haut)
FIN_LIGNE = 2.5  # interlignes : un trait d'union jusque-là après la dernière syllabe : mot continué au système suivant
DYNAMIQUES = {'p', 'pp', 'ppp', 'mp', 'mf', 'f', 'ff', 'fff', 'sf', 'sfz', 'fp', 'rf', 'rfz', 'cresc', 'decresc', 'dim',
              'rit', 'rall', 'poco', 'tempo', 'espress', 'dolce', 'legato', 'subito', 'sub', 'piu', 'meno', 'molto'}
TRAITS = set('lI|│![]()1')  # traits verticaux (accolade, barre, bord) lus comme une lettre isolée
PONCTUATION = ',.;:!?'
ESPACE = 2.0  # pas entre deux lettres, en pas médians de la ligne, au-delà duquel on coupe le mot
DECOLLE = True  # mots que le lecteur a collés, coupés quand chacun a sa note (decolle)
MORCEAU_MIN = 2  # lettres d'un mot décollé : « m », « s » isolés seraient des restes de lecture
CONNU_MIN = 3  # fréquence minimale, dans le lexique, d'un mot ou d'une syllabe décollés
MORCEAUX_MAX = 4
RARE = 10  # une syllabe du lexique (pas un mot) se coupe quand même si ses morceaux sont tous RARE fois plus fréquents
LIGNE_CONNUE = 0.7  # part de syllabes connues d'une ligne sous laquelle sa langue n'est pas celle du lexique
ELISION_ESPACE = 2.2  # pas entre deux lettres : au plus, entre deux mots chantés sur une même note (« te es-pan-te »)
ELISION_NOTE = 2.6  # interlignes : la syllabe sans note tombe à cette distance au plus de la note (vectoriel._elisions)
ELISION_MILIEU = 1.5  # interlignes : la note est au milieu des deux mots
ELISION_POSEES = 2 / 3  # part de la ligne qui a sa note : un texte serré perd plusieurs syllabes de suite
PRES_NOTE = 1.5  # interlignes : chaque mot décollé tombe à cette distance au plus de sa note
NUMERO = re.compile(r'^\(?\d{1,2}[.)]?$')


def segmente(lettres, x0=0, tirets=(), fin_ligne=None, bornes=None):
    """Lettres lues sur une ligne -> (numéro de couplet lu en tête ou None, [(texte, x du milieu, syllabique)]).
    Mots séparés par les espaces ; syllabes d'un mot par les traits d'union, collés (« Jé-sus ») ou isolés
    (« Jé - sus ») ; les traits de prolongation (« ___ ») et ce qui n'a pas de lettre sont écartés.
    tirets : x (pixels de la page) des traits d'union vus sur l'image (traits_union) : un trait entre la dernière
    lettre d'une syllabe et la première de la suivante les lie, même si le lecteur ne l'a pas écrit ; un trait
    après la dernière syllabe (à moins de « fin_ligne » pixels) dit que le mot continue au système suivant. Un trait
    d'union écrit en fin de ligne par le lecteur le dit aussi (la dernière syllabe reste « begin » ou « middle »).
    bornes : dictionnaire rempli de {x du milieu: (x du début, x de la fin, pas médian entre deux lettres)}."""
    jetons, cur = [], []
    for c, a, b, _ in list(lettres) + [(' ', 0, 0, 0)]:
        if c == ' ':
            if cur:
                jetons.append(cur)
            cur = []
        else:
            cur.append((c, x0 + a, x0 + b))
    # pas entre deux lettres voisines d'un même jeton : un pas bien plus grand que d'habitude est une espace que le
    # lecteur n'a pas écrite (les syllabes des paroles sont écartées pour tomber sous leurs notes)
    pas = sorted((jt[i + 1][1] + jt[i + 1][2] - jt[i][1] - jt[i][2]) / 2 for jt in jetons for i in range(len(jt) - 1)
                 if jt[i][0].isalpha() and jt[i + 1][0].isalpha())
    seuil = ESPACE * pas[len(pas) // 2] if len(pas) >= 4 else float('inf')
    # ponctuation collée au mot suivant (« sus,Jé ») : deux jetons
    coupes = []
    for jt in jetons:
        cur = []
        for i, l in enumerate(jt):
            cur.append(l)
            if i + 1 < len(jt) and ((l[0] in PONCTUATION and jt[i + 1][0].isalpha())
                                    or (jt[i + 1][1] + jt[i + 1][2] - l[1] - l[2]) / 2 > seuil):
                coupes.append(cur)
                cur = []
        coupes.append(cur)
    jetons = coupes
    numero = None
    if jetons and NUMERO.match(''.join(c for c, _, _ in jetons[0])):
        numero = int(re.sub(r'\D', '', ''.join(c for c, _, _ in jetons[0])))
        jetons = jetons[1:]
    syl, lie = [], []  # syllabes [(lettres)], lie[i] : la syllabe i continue sur la suivante
    for jt in jetons:
        texte = ''.join(c for c, _, _ in jt)
        if all(c in TIRETS for c in texte):
            if syl:
                lie[-1] = True
            continue
        morceaux, m = [], []
        for c, a, b in jt + [('-', 0, 0)]:
            if c in TIRETS or c == '_':
                if m:
                    morceaux.append(m)
                m = []
            else:
                m.append((c, a, b))
        morceaux = [m for m in morceaux if any(c.isalpha() for c, _, _ in m)
                    and not all(c in TRAITS for c, _, _ in m)]
        for k, m in enumerate(morceaux):
            syl.append(m)
            lie.append(k < len(morceaux) - 1)
        if texte.endswith(tuple(TIRETS)) and syl:
            lie[-1] = True
    if tirets:
        for i, m in enumerate(syl):
            fin = (m[-1][1] + m[-1][2]) / 2
            if i + 1 < len(syl):
                debut = (syl[i + 1][0][1] + syl[i + 1][0][2]) / 2
            elif fin_ligne is not None:
                debut = fin + fin_ligne
            else:
                break
            if any(fin < t < debut for t in tirets):
                lie[i] = True
    out = []
    for i, m in enumerate(syl):
        avant = i > 0 and lie[i - 1]
        apres = lie[i]
        sy = ('middle' if avant else 'begin') if apres else ('end' if avant else 'single')
        a, b = min(a for _, a, _ in m), max(b for _, _, b in m)
        out.append((''.join(c for c, _, _ in m), (a + b) / 2, sy))
        if bornes is not None and len(pas) >= 4:
            bornes[(a + b) / 2] = (a, b, pas[len(pas) // 2])
    return numero, out


def coupe_connue(texte, lexique, suite=False, continue_=False):
    """Rangs où couper un texte inconnu du lexique en mots connus (« foinous » -> [3], « nevoientqu'un » -> [2, 8]) :
    le moins de morceaux possible, puis les plus fréquents. Le premier morceau peut n'être qu'une syllabe si un trait
    d'union précède le texte (suite : « tou-joursgrande »), le dernier si un trait d'union le suit (continue_ :
    « espré-sent »). None si le texte est un mot, une syllabe connue (sauf RARE), ou ne se coupe pas."""
    forme = ocr_paroles.forme
    f = forme(texte)
    if len(f) < 2 * MORCEAU_MIN or f in lexique.mots:
        return None
    seuil = max(CONNU_MIN, RARE * lexique.syl.get(f, 0))
    n = len(texte)
    meilleur = [None] * n + [(0, 0.0, [])]  # meilleure coupe de texte[i:] : (morceaux, -log des fréquences, rangs)
    for i in range(n - 1, -1, -1):
        for j in range(i + 1, n + 1):
            if meilleur[j] is None or not texte[i].isalpha() or (j < n and not texte[j].isalpha()):
                continue
            m = forme(texte[i:j])
            freq = lexique.mots.get(m, 0)
            if (i == 0 and suite) or (j == n and continue_):
                freq = max(freq, lexique.syl.get(m, 0))
            if len(m) < MORCEAU_MIN or freq < seuil:
                continue
            k, cout, rangs = meilleur[j]
            c = (k + 1, cout - math.log(freq), [j] + rangs if j < n else rangs)
            if meilleur[i] is None or c < meilleur[i]:
                meilleur[i] = c
    if meilleur[0] is None or not 2 <= meilleur[0][0] <= MORCEAUX_MAX:
        return None
    return meilleur[0][2]


def elidables(syl, bornes):
    """Pour chaque syllabe (texte, x, syllabique...), l'écart entre son milieu et celui du groupe qu'elle ferait avec la
    suivante si les deux peuvent se chanter sur une même note (« te es-pan-te ») : deux mots, l'un finit et l'autre
    commence par une voyelle, séparés d'une simple espace. None sinon. bornes : voir segmente."""
    from .vectoriel import _voyelle_au_bord
    out = [None] * len(syl)
    for i, (s, t) in enumerate(zip(syl, syl[1:])):
        a, b = bornes.get(s[1]), bornes.get(t[1])
        if (a and b and s[2] in ('end', 'single') and s[0][-1] not in '.!?;:' and b[0] - a[1] <= ELISION_ESPACE * a[2]
                and _voyelle_au_bord(s[0], False) and _voyelle_au_bord(t[0], True)):
            out[i] = (a[0] + b[1]) / 2 - s[1]
    return out


def elisions(syl, xs, choix, xs_att, interligne, elidable):
    """Syllabes restées sans note, réunies à leur voisine sur la note de celle-ci (« te‿es ») : {rang de la syllabe
    posée: (rang de l'autre, texte réuni, syllabique, milieu du groupe)}. syl : [(texte, syllabique)], xs : leurs
    abscisses calées sur les notes. Sur un scan, une syllabe sans note vient surtout d'une note que la lecture a
    manquée : elle est alors loin de la note voisine, qui n'est pas au milieu des deux mots."""
    out, prises = {}, set()
    if len(choix) < ELISION_POSEES * len(syl):
        return out
    for i in range(len(syl)):
        if i in choix or any(0 <= k < len(syl) and k not in choix for k in (i - 1, i + 1)):
            continue
        for a, b in ((i - 1, i), (i, i + 1)):
            k = a if b == i else b
            if a < 0 or b >= len(syl) or elidable[a] is None or k in prises:
                continue
            note, milieu = xs_att[choix[k]], xs[a] + elidable[a]
            if abs(xs[i] - note) <= ELISION_NOTE * interligne and abs(milieu - note) <= ELISION_MILIEU * interligne:
                avant, apres = syl[a][1] == 'end', syl[b][1] in ('begin', 'middle')
                out[k] = (i, syl[a][0] + '‿' + syl[b][0],
                          ('middle' if avant else 'begin') if apres else ('end' if avant else 'single'), milieu)
                prises.add(k)
                break
    return out


def decolle(lettres, x0, xs_att, interligne, lexique, saut=None, ecart_max=None):
    """Espaces que le lecteur a oubliées entre des mots serrés (« la foinous dit ») rendues aux lettres lues. Un mot
    inconnu du lexique est coupé en morceaux connus (coupe_connue) seulement si la ligne ainsi coupée pose chaque
    morceau de plus sur une note, sans en retirer à une autre syllabe, à PRES_NOTE interlignes au plus : un mot
    étranger (LIGNE_CONNUE) ou chanté sur une seule note reste entier."""
    lettres = list(lettres)
    if not DECOLLE or lexique is None or len(xs_att) < 3 or \
            connues([x[:1] for x in segmente(lettres, x0)[1]], lexique) < LIGNE_CONNUE:
        return lettres

    # même décalage de la ligne avant et après la coupe : recalée de nouveau, elle peut perdre une syllabe lointaine qui
    # tenait de justesse, sans rapport avec le mot coupé
    dx = []
    place_recale([x for _, x, _ in segmente(lettres, x0)[1]], xs_att, interligne, decalage=dx, saut=saut,
                 ecart_max=ecart_max)

    def pose(ls):
        xs = [x - dx[0] for _, x, _ in segmente(ls, x0)[1]]
        return xs, place(xs, xs_att, interligne, saut, ecart_max)
    mots, debut = [], None  # [début, fin[ des suites de lettres et d'apostrophes
    for i, c in enumerate([x[0] for x in lettres] + [' ']):
        if c.isalpha() or (c in "'’" and debut is not None):
            debut = i if debut is None else debut
        elif debut is not None:
            mots.append((debut, i))
            debut = None
    avant = None
    for a, b in reversed(mots):  # de droite à gauche : les rangs des mots qui restent ne bougent pas
        rangs = coupe_connue(''.join(x[0] for x in lettres[a:b]), lexique,
                             next((x[0] in TIRETS for x in reversed(lettres[:a]) if x[0] != ' '), False),
                             next((x[0] in TIRETS for x in lettres[b:] if x[0] != ' '), False))
        if not rangs:
            continue
        avant = avant or pose(lettres)
        essai = list(lettres)
        for r in reversed(rangs):
            x = (essai[a + r - 1][2] + essai[a + r][1]) / 2
            essai.insert(a + r, (' ', x, x, 0.0))
        apres = pose(essai)
        xs, choix = apres
        if len(xs) != len(avant[0]) + len(rangs) or len(choix) < len(avant[1]) + len(rangs):
            continue
        g, d = x0 + lettres[a][1] - dx[0], x0 + lettres[b - 1][2] - dx[0]
        neufs = [i for i, x in enumerate(xs) if g <= x <= d]
        if all(i in choix and abs(xs[i] - xs_att[choix[i]]) <= PRES_NOTE * interligne for i in neufs):
            lettres, avant = essai, apres
    return lettres


def traits_union(image, interligne):
    """x (pixels de l'image) des traits d'union d'une ligne de paroles vus sur l'image : composante d'encre isolée,
    horizontale (au moins TIRET_FORME fois plus large que haute), courte (TIRET_LONG interlignes au plus, assez pour ne pas
    prendre un trait de prolongation « ___ ») et mince, dont le milieu est à mi-hauteur des minuscules (pas sur la
    ligne de base comme un trait de prolongation, ni au-dessus comme un accent). La hauteur des minuscules est la
    bande des lignes d'encre les plus chargées."""
    import numpy as np
    from scipy import ndimage
    a = np.asarray(image.convert('L')) < 128
    if a.size == 0 or not a.any():
        return []
    prof = a.sum(1)
    coeur = np.nonzero(prof >= 0.5 * prof.max())[0]
    haut, bas = int(coeur[0]), int(coeur[-1])
    if bas - haut < 2:
        return []
    lab, n = ndimage.label(a, structure=np.ones((3, 3)))
    out = []
    for k, sl in enumerate(ndimage.find_objects(lab), 1):
        if sl is None:
            continue
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        yc = (sl[0].start + sl[0].stop - 1) / 2
        if (w >= max(3, TIRET_COURT * interligne) and w <= TIRET_LONG * interligne and w >= TIRET_FORME * h
                and h <= max(2, TIRET_EPAIS * interligne)
                and haut + 0.2 * (bas - haut) <= yc <= bas - 0.2 * (bas - haut)):
            out.append((sl[1].start + sl[1].stop - 1) / 2)
    return sorted(out)


def place(xs_syl, xs_att, interligne, saut=None, ecart_max=None):
    """Programmation dynamique : syllabes (x croissants) -> attaques (x croissants). Renvoie {i syllabe: j attaque}.
    Ordre conservé, au plus une syllabe par attaque, attaques libres sans coût, syllabe laissée : coût « saut »,
    syllabe posée : écart en interlignes (au plus ecart_max). Par défaut SAUT_SYLLABE et ECART_MAX."""
    saut = SAUT_SYLLABE if saut is None else saut
    ecart_max = ECART_MAX if ecart_max is None else ecart_max
    n, m = len(xs_syl), len(xs_att)
    inf = float('inf')
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        D[i][0] = i * saut
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best = min(D[i][j - 1], D[i - 1][j] + saut)
            d = abs(xs_syl[i - 1] - xs_att[j - 1]) / interligne
            if d <= ecart_max:
                best = min(best, D[i - 1][j - 1] + d)
            D[i][j] = best
    out, i, j = {}, n, m
    while i and j:
        d = abs(xs_syl[i - 1] - xs_att[j - 1]) / interligne
        if d <= ecart_max and abs(D[i][j] - (D[i - 1][j - 1] + d)) < 1e-9:
            out[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif abs(D[i][j] - D[i][j - 1]) < 1e-9:
            j -= 1
        else:
            i -= 1
    return out


def place_recale(xs_syl, xs_att, interligne, tours=RECALAGES, decalage=None, saut=None, ecart_max=None):
    """place(), puis la ligne entière décalée de l'écart médian entre ses syllabes posées et leurs attaques, tant
    que cet écart dépasse un dixième d'interligne (le calage du système vient des syllabes d'Audiveris ou des
    accords : une ligne peut être décalée, par exemple une ligne alignée à gauche plutôt que centrée). Le décalage
    retenu est ajouté à la liste « decalage » si elle est donnée."""
    dx = 0.0
    choix = place(xs_syl, xs_att, interligne, saut, ecart_max)
    for _ in range(tours):
        if len(choix) < 3:
            break
        e = median(xs_syl[i] - xs_att[j] for i, j in choix.items())
        if abs(e) < 0.1 * interligne:
            break
        dx += e
        choix = place([x - dx for x in xs_syl], xs_att, interligne, saut, ecart_max)
    if decalage is not None:
        decalage.append(dx)
    return choix


def geometrie(omr):
    """Par système, dans l'ordre du livre : dict(page, interligne, portees [(haut, bas, gauche, droite)] de haut en
    bas, rang {id de portée du livre: rang}, accords {rang: [x du milieu]}, lignes {(rang, n° de ligne): [syllabe]})
    (syllabes de ocr_paroles.lignes_omr)."""
    z = zipfile.ZipFile(omr)
    feuilles = sorted((int(m.group(1)), n) for n in z.namelist() if (m := RP.FEUILLE.fullmatch(n)))
    syllabes = dict(ocr_paroles.lignes_omr(omr))
    out = []
    for page, nom in feuilles:
        root = ET.fromstring(z.read(nom))
        il = float(root.find('scale/interline').get('main'))
        for k, sy in enumerate(root.iter('system')):
            portees, rang = [], {}
            for st in sy.iter('staff'):
                lignes = st.find('lines')
                if lignes is None or len(lignes) < 5:
                    continue
                ys = [float(ln.find('point').get('y')) for ln in lignes]
                rang[st.get('id')] = len(portees)
                portees.append((min(ys), max(ys), float(st.get('left') or 0), float(st.get('right') or 0)))
            accords = {}
            for ch in sy.iter('head-chord'):
                b = ch.find('bounds')
                if ch.get('staff') in rang and b is not None:
                    accords.setdefault(rang[ch.get('staff')], []).append(float(b.get('x')) + float(b.get('w')) / 2)
            lignes = {}
            systemes = syllabes.get(page, [])
            for s in (systemes[k] if k < len(systemes) else []):
                if str(s['portee']) in rang:
                    lignes.setdefault((rang[str(s['portee'])], s['ligne']), []).append(s)
            out.append({'page': page, 'interligne': il, 'portees': portees, 'rang': rang, 'accords': accords,
                        'lignes': lignes})
    return out


ACCORD = re.compile(r'^\(?([A-G]|Do|Ré|Re|Mi|Fa|Sol|La|Si)[#b♯♭]?(m|maj|min|dim|aug|sus|add|M|°|ø)?\d*'
                    r'(/([A-G]|Do|Ré|Re|Mi|Fa|Sol|La|Si)[#b♯♭]?)?\)?$')
# accords français sans égard à la casse (« la m », « FA Rém SIb ») ; groupe 2 : ce qui les distingue du solfège ou de
# syllabes comme « mi », « la », « do » (mineur, altération, chiffre)
ACCORD_FR = re.compile(r'^\(?(do|ré|re|mi|fa|sol|la|si)([#b♯♭]?(?:m|maj|min|dim|aug|sus|add|°|ø)?\d*)'
                       r'(?:/(?:do|ré|re|mi|fa|sol|la|si)[#b♯♭]?)?\)?$', re.I)
SUITE_ACCORD = re.compile(r'^(?:m|maj|min|dim|sus|[#b♯♭]m?)?\d*\)?$')  # « m » écrit à part de son accord (« la m »)
ACCORDS_FR_MIN = 0.8  # part de noms d'accords, sans égard à la casse, d'une ligne d'accords
# accord à basse imposée dont le lecteur a abîmé le début (« Do#m7/Mi » lu « Dotto/Mi ») : jamais dans des paroles
BASSE_IMPOSEE = re.compile(r'\w/([A-G]|Do|Ré|Re|Mi|Fa|Sol|La|Si)[#b♯♭]?\)?$')


def bandes(page, g, suivant=None):
    """Bandes de texte sous chaque portée d'un système, repérées sur l'image : {rang: [(y0, y1)]}. Zone : du bas de
    la portée au haut de la suivante (sous la dernière : jusqu'au système suivant de la page, au plus 8
    interlignes). Les traits verticaux (hampes, barres) sont retirés, puis les lignes d'encre consécutives forment
    des bandes ; une bande garde une hauteur de texte (0,6 à 3,5 interlignes) et ne recouvre pas les lignes de
    paroles déjà vues par Audiveris."""
    import numpy as np
    il = g['interligne']
    a = np.asarray(page.convert('L')) < 128
    H, W = a.shape
    out = {}
    for k, (haut, bas, gauche, droite) in enumerate(g['portees']):
        y0 = int(bas + 0.6 * il)
        if k + 1 < len(g['portees']):
            y1 = int(g['portees'][k + 1][0] - 0.6 * il)
        else:
            y1 = int(min(bas + 8 * il, (suivant['portees'][0][0] - 0.6 * il) if suivant else H))
        x0, x1 = max(0, int(gauche)), min(W, int(droite))
        if y1 - y0 < 0.6 * il or x1 <= x0:
            continue
        z = a[y0:y1, x0:x1]
        # traits verticaux : encre sur au moins 1,2 interligne de haut (ouverture verticale)
        n = max(2, int(1.2 * il))
        vert = _ouverture_verticale(z, n)
        prof = (z & ~vert).sum(1)
        actif = prof > max(3, 0.02 * (x1 - x0))
        vues = [(min(s['haut'] for s in ss), max(s['haut'] + s['h'] for s in ss))
                for (kk, _), ss in g['lignes'].items() if kk == k]
        runs, debut, trou = [], None, 0
        for y, v in enumerate(list(actif) + [False] * (int(0.3 * il) + 1)):
            if v:
                debut = y if debut is None else debut
                trou = 0
            elif debut is not None:
                trou += 1
                if trou > 0.3 * il:
                    runs.append((debut, y - trou + 1))
                    debut, trou = None, 0
        morceaux = []
        for r0, r1 in runs:
            morceaux += recoupe(prof, r0, r1, il) if r1 - r0 > BANDE_HAUTE * il else [(r0, r1)]
        for r0, r1 in morceaux:
            h = r1 - r0
            if not 0.6 * il <= h <= 3.5 * il:
                continue
            Y0, Y1 = y0 + r0, y0 + r1
            if any(min(Y1, b1) - max(Y0, b0) > 0.3 * h for b0, b1 in vues):
                continue
            out.setdefault(k, []).append((Y0, Y1))
    return out


def recoupe(prof, r0, r1, il, part=CREUX):
    """Bande trop haute pour une seule ligne de texte (couplets serrés, ou texte collé aux notes de la portée) :
    recoupée aux creux de son profil d'encre. Les morceaux sont les suites de lignes dont l'encre dépasse « part »
    du maximum de la bande ; [(début, fin)] relatifs au profil."""
    seuil = part * max(prof[r0:r1])
    out, debut = [], None
    for y in range(r0, r1 + 1):
        if y < r1 and prof[y] > seuil:
            debut = y if debut is None else debut
        elif debut is not None:
            out.append((debut, y))
            debut = None
    return out


def _ouverture_verticale(z, n):
    """Pixels d'encre appartenant à un trait vertical d'au moins n pixels de haut."""
    import numpy as np
    # longueur de la colonne d'encre continue passant par chaque pixel
    H = z.shape[0]
    haut = np.zeros(z.shape, np.int32)
    bas = np.zeros(z.shape, np.int32)
    for y in range(H):
        haut[y] = (haut[y - 1] + 1) * z[y] if y else z[y]
    for y in range(H - 1, -1, -1):
        bas[y] = (bas[y + 1] + 1) * z[y] if y < H - 1 else z[y]
    return (haut + bas - 1) >= n


def _notes_par_portee(root):
    """{(système, partie, portée): [notes]} : toutes les notes (accords compris), pour effacer leurs paroles."""
    out = {}
    for pi, part in enumerate(root.findall('part')):
        si = -1
        for m in part.findall('measure'):
            if si < 0 or m.find('print[@new-system="yes"]') is not None or m.find('print[@new-page="yes"]') is not None:
                si += 1
            for n in m.findall('note'):
                out.setdefault((si, pi, n.findtext('staff') or '1'), []).append(n)
    return out


def decalages(root, omr, geo, par, note_de):
    """« a » de chaque système (pixels = a + interligne / 10 × dixièmes) : médiane des syllabes d'Audiveris du
    système rapportée au bord gauche de ses portées ; pour un système sans syllabes, calage par les accords du livre
    (calage_accords), à défaut la médiane des autres systèmes."""
    corr = ocr_paroles.correspondances(root, omr)
    pos = {n: x for lst in par.values() for x, n in lst}
    ecarts = {}
    for ly, s, pg, si in corr:
        n = note_de.get(ly)
        if n in pos and si < len(geo) and geo[si]['portees']:
            ecarts.setdefault(si, []).append(s['x'] + s['w'] / 2 - geo[si]['interligne'] / 10 * pos[n]
                                             - geo[si]['portees'][0][2])
    c = median(median(v) for v in ecarts.values()) if ecarts else None
    out = {}
    for si, g in enumerate(geo):
        if not g['portees']:
            continue
        if len(ecarts.get(si, [])) >= 3:
            out[si] = median(ecarts[si]) + g['portees'][0][2]
            continue
        a = calage_accords(par, si, g)
        if a is not None:
            out[si] = a
        elif c is not None:
            out[si] = c + g['portees'][0][2]
    return out


def calage_accords(par, si, g):
    """« a » d'un système par les accords du livre : chaque couple (attaque du MusicXML, accord du livre) propose
    a = x de l'accord − interligne / 10 × x de l'attaque ; on prend la valeur la plus proposée (à un quart
    d'interligne près), affinée par la médiane des propositions voisines. None sans accords ni attaques."""
    il = g['interligne']
    xs = [x for (s2, _, _), lst in par.items() if s2 == si for x, _ in lst]
    ch = [c for v in g['accords'].values() for c in v]
    if len(xs) < 3 or len(ch) < 3:
        return None
    props = sorted(c - il / 10 * x for c in ch for x in xs)
    pas = 0.25 * il
    from collections import Counter
    comptes = Counter(round(p / pas) for p in props)
    mode = max(comptes, key=lambda b: comptes[b] + comptes[b - 1] + comptes[b + 1]) * pas
    proches = [p for p in props if abs(p - mode) <= 0.5 * il]
    return median(proches)


def groupes(attaques, interligne, a, z):
    """Attaques d'une portée en pixels, triées, celles à moins de GROUPE interligne confondues : [(x, note)]."""
    out = []
    for x, n in sorted(((a + z * x, n) for x, n in attaques), key=lambda t: t[0]):
        if out and x - out[-1][0] < GROUPE * interligne:
            continue
        out.append((x, n))
    return out


def relit_et_place(root, omr, images, lecteur, lexique=None, cherche_bandes=False, journal=None, traits=True,
                   lignes_lues=None):
    """Relit chaque ligne de paroles vue par Audiveris sur toute la largeur de sa portée et pose ses syllabes sur
    les attaques (programmation dynamique) ; les paroles d'Audiveris de la portée dans ce système sont remplacées.
    Avec un lexique, chaque mot garde la lecture d'Audiveris de ses notes ou prend celle du lecteur
    (ocr_paroles.choisit, le lecteur préféré à égalité). Avec cherche_bandes, les bandes de texte qu'Audiveris n'a
    pas prises pour des paroles (bandes()) sont lues aussi et gardées si elles ressemblent à des paroles
    (ressemble_paroles). Avec une liste lignes_lues, chaque ligne posée y est notée entière, syllabes sans attaque
    comprises (ecrit_lignes, pose_sur_notes). Renvoie le nombre de syllabes posées."""
    geo = geometrie(omr)
    par, note_de = RP.attaques(root)
    if not par or 1 + max(si for si, _, _ in par) != len(geo):
        return 0
    a = decalages(root, omr, geo, par, note_de)
    if not a:
        return 0
    pages = {g['page']: images(g['page']) for g in geo}
    if any(im is None for im in pages.values()):
        return 0
    taches = []  # (système, rang de portée, n° de ligne du livre ou None pour une bande, boîte)
    for si, g in enumerate(geo):
        il = g['interligne']
        for (k, ligne), ss in g['lignes'].items():
            haut, bas, gauche, droite = g['portees'][k]
            h = median(s['h'] for s in ss)
            y0 = min(s['haut'] for s in ss) - 0.3 * h
            y1 = max(s['haut'] + s['h'] for s in ss) + 0.3 * h
            taches.append((si, k, ligne, (int(gauche - 3 * il), int(y0), int(droite + il), int(y1))))
        if cherche_bandes:
            suivant = geo[si + 1] if si + 1 < len(geo) and geo[si + 1]['page'] == g['page'] else None
            for k, lst in bandes(pages[g['page']], g, suivant).items():
                gauche, droite = g['portees'][k][2:]
                for y0, y1 in lst:
                    m = 0.25 * (y1 - y0)
                    taches.append((si, k, None, (int(gauche - 3 * il), int(y0 - m), int(droite + il), int(y1 + m))))
    if not taches:
        return 0
    lecteurs = lecteur if isinstance(lecteur, (list, tuple)) else [lecteur]
    crops = [pages[geo[si]['page']].crop(b) for si, _, _, b in taches]
    tous = [lit(crops) for lit in lecteurs]
    lus = tous[0]
    notes = _notes_par_portee(root)
    bornes_de = {}  # id de la liste de syllabes d'une ligne -> bornes de ses syllabes (segmente)
    par_portee = {}  # (système, clé MusicXML) -> [(y, numéro lu, [(texte lu, x, syllabique, texte d'Audiveris)])]
    indications = []  # bandes « bouche fermée » (fredonne.py) : (système, clé, x du début, texte lu)
    for n_t, ((si, k, ligne, b), lettres) in enumerate(zip(taches, lus)):
        g = geo[si]
        cle = RP._portee_xml(par, si, k, len(g['portees']), a[si], g['interligne'], g['accords'].get(k, []))
        if cle is None:
            continue
        tirets = [b[0] + t for t in traits_union(crops[n_t], g['interligne'])] if traits else ()
        il = g['interligne']
        lettres = decolle(lettres, b[0], [x for x, _ in groupes(par.get(cle, []), il, a[si], il / 10)], il, lexique)
        bornes = {}
        numero, syl = segmente(lettres, b[0], tirets, FIN_LIGNE * il, bornes)
        if journal is not None:
            journal.append({'tache': n_t, 'systeme': si, 'page': g['page'], 'rang': k, 'cle': cle,
                            'ligne': ligne, 'boite': b, 'brut': ''.join(c for c, *_ in lettres),
                            'syllabes': [t for t, *_ in syl],
                            'audiveris': [s['v'] for s in g['lignes'][(k, ligne)]] if ligne is not None else None,
                            'gardee': ligne is not None or bande_paroles(syl, lettres, par, cle, g, a[si]),
                            'confiance': _confiance(lettres)})
        if ligne is None:
            if not bande_paroles(syl, lettres, par, cle, g, a[si]):
                brut = ''.join(c for c, *_ in lettres)
                if syl and fredonne.mode_texte(brut, flou=True, phrase=True):
                    indications.append((si, cle, min(x for _, x, _ in syl), brut))
                continue
            syl = [(t, x, sy, '') for t, x, sy in syl]  # texte lu, x, syllabique, texte d'Audiveris
        else:
            syl = fusionne(syl, g['lignes'][(k, ligne)])
        # autres lecteurs : chaque syllabe lue rapprochée de celle du premier par sa position
        autres = [segmente(lu[n_t], b[0])[1] for lu in tous[1:]]
        syl = [x + tuple(a) for x, a in zip(syl, rapproche_lecteurs(syl, autres, g['interligne']))]
        if syl:
            bornes_de[id(syl)] = bornes
            par_portee.setdefault((si, cle), []).append((b[1], numero, syl))
    posees = 0
    suites = {}  # (partie, portée, couplet) -> {système: [<lyric> posés, dans l'ordre]}
    indices = indices_portees(root)
    for (si, cle), lignes in par_portee.items():
        g = geo[si]
        il, z = g['interligne'], g['interligne'] / 10
        plus = max(len(s) for _, _, s in lignes)
        lignes = [x for x in sorted(lignes, key=lambda t: t[0]) if not _ecartee(x[2], plus, lexique, journal, si, cle)]
        att = groupes(par.get(cle, []), il, a[si], z)
        if not att:
            continue
        for n in notes.get((si, cle[1], cle[2]), []):
            for ly in n.findall('lyric'):
                n.remove(ly)
        for v, (y, _, syl) in enumerate(lignes, 1):
            if journal is not None:
                journal.append((si, cle, v, y, ' '.join(x[0] for x in syl)))
            dx = []
            choix = place_recale([x[1] for x in syl], [x for x, _ in att], il, decalage=dx)
            textes = [x[0] for x in syl]
            if lexique is not None:
                textes = ocr_paroles.choisit([[x[3], x[0], *x[4:]] for x in syl], [x[2] for x in syl], lexique,
                                             accord=ACCORD_LECTEURS if len(lecteurs) > 1 else 0.0)
            if journal is not None:
                journal.append(('placement', len(syl), len(choix), len(att)))
            elidable = elidables(syl, bornes_de[id(syl)])
            xs = [x[1] - dx[0] for x in syl]
            reunies = elisions([(t, x[2]) for t, x in zip(textes, syl)], xs, choix, [x for x, _ in att], il, elidable)
            sans_note = {r[0] for r in reunies.values()}
            posees_ici = {}
            for i, j in sorted(choix.items()):
                texte, sy = reunies[i][1:3] if i in reunies else (textes[i], syl[i][2])
                ly = ET.SubElement(att[j][1], 'lyric', number=str(v))
                ET.SubElement(ly, 'syllabic').text = sy
                ET.SubElement(ly, 'text').text = texte
                suites.setdefault((cle[1], cle[2], v), {}).setdefault(si, []).append(ly)
                posees_ici[i] = ly
                posees += 1
            if lignes_lues is not None and choix:
                # x en dixièmes depuis le début du système (comme RP.attaques), décalage de la ligne retiré
                lignes_lues.append({'partie': cle[1], 'portee': cle[2], 'indice': indices[cle[1]] + int(cle[2]) - 1,
                                    'systeme': si, 'couplet': v,
                                    'syllabes': [[((reunies[i][3] if i in reunies else xs[i]) - a[si]) / z, textes[i],
                                                  x[2], posees_ici.get(i),
                                                  None if elidable[i] is None or i in reunies else elidable[i] / z]
                                                 for i, x in enumerate(syl) if i not in sans_note]})
    continue_mots(suites)
    return posees + pose_indications(root, indications, par, a, geo, journal)


def pose_indications(root, indications, par, a, geo, journal=None):
    """Bande de texte d'un scan qui n'est pas une ligne de paroles mais une indication de fredonnement (« Bouche
    fermée ») : écrite dans le MusicXML comme texte de la portée (<direction><words>), juste avant l'attaque sous
    laquelle elle commence (la dernière attaque à moins d'un interligne après son début, sinon la première du
    système), pour que la lecture (fredonne.py) la trouve."""
    posees = 0
    mesure_de = {n: m for part in root.findall('part') for m in part.findall('measure') for n in m.findall('note')}
    for si, cle, x, texte in indications:
        g = geo[si]
        il = g['interligne']
        att = groupes(par.get(cle, []), il, a[si], il / 10)
        avant = [n for xa, n in att if xa <= x + il]  # la note sous laquelle le texte commence (ou la première)
        n = avant[-1] if avant else (att[0][1] if att else None)
        if n is None or n not in mesure_de:
            continue
        m = mesure_de[n]
        d = ET.Element('direction', placement='below')
        ET.SubElement(ET.SubElement(d, 'direction-type'), 'words').text = texte
        if n.findtext('staff'):
            ET.SubElement(d, 'staff').text = n.findtext('staff')
        m.insert(list(m).index(n), d)
        posees += 1
        if journal is not None:
            journal.append({'indication': texte, 'systeme': si, 'cle': cle})
    return posees


def _ecartee(syl, plus, lexique, journal=None, si=None, cle=None):
    """Raison pour laquelle une ligne lue n'est pas une ligne de paroles (courte, nuances, accords, inconnue du
    lexique), ou None."""
    r = ('courte' if len(syl) <= PARASITE_MAX and len(syl) * 4 < plus else 'nuances' if nuances(syl)
         else 'accords' if accords(syl) else 'inconnue' if lexique is not None and connues(syl, lexique) < CONNUES_MIN
         else None)
    if r and journal is not None:
        journal.append({'ecartee': r, 'systeme': si, 'cle': cle, 'syllabes': [x[0] for x in syl]})
    return r


def continue_mots(suites):
    """Mot coupé d'un système au suivant (« Jé- » en fin de ligne, « sus » au début de la suivante) : la première
    syllabe de la même ligne au système suivant continue le mot (« single » -> « end », « begin » -> « middle »).
    suites : {(partie, portée, couplet): {système: [<lyric>]}}."""
    for par_sys in suites.values():
        for si, lys in par_sys.items():
            suite = par_sys.get(si + 1)
            if not lys or not suite or lys[-1].findtext('syllabic') not in ('begin', 'middle'):
                continue
            e = suite[0].find('syllabic')
            e.text = {'single': 'end', 'begin': 'middle'}.get(e.text, e.text)


def connues(syl, lexique):
    """Part des syllabes d'une ligne que le lexique connaît (lues par le lecteur ou par Audiveris)."""
    if not syl:
        return 0.0
    ok = sum(any(ocr_paroles.forme(t) in lexique.syl for t in (x[0], x[3] if len(x) > 3 else '') if t) for x in syl)
    return ok / len(syl)


def accords(syl):
    """Ligne d'accords chiffrés (« Am D7 G », « La Mi Fa#m Ré ») : la moitié au moins de ses syllabes, deux au
    moins, ont la forme d'un nom d'accord (majuscule comprise) ou finissent par une basse imposée (« /Mi »)."""
    mots = [x[0].strip(',.;:!?') for x in syl]
    n = sum(bool(ACCORD.match(m) or BASSE_IMPOSEE.search(m)) for m in mots)
    return (n >= 2 and n * 2 >= len(syl)) or accords_francais(mots)


def accords_francais(mots):
    """Ligne d'accords français en minuscules ou en capitales, le « m » parfois écrit à part (« mi m la m Ré », « FA Rém
    SIb »). « do », « mi », « la » sont aussi des syllabes (« do-mi-no », « la la la ») : il faut que presque toute la
    ligne soit des noms d'accords (ACCORDS_FR_MIN) et que deux au moins, ou un sur trois, soient mineurs, altérés ou
    chiffrés."""
    noms = []
    for m in mots:
        if noms and m and SUITE_ACCORD.match(m) and ACCORD_FR.match(noms[-1] + m):
            noms[-1] += m
        else:
            noms.append(m)
    vus = [x for x in map(ACCORD_FR.match, noms) if x]
    marques = sum(bool(x.group(2)) for x in vus)
    return len(vus) >= 2 and len(vus) >= ACCORDS_FR_MIN * len(noms) and (marques >= 2 or marques * 3 >= len(vus))


def nuances(syl):
    """Ligne faite surtout de nuances (« p », « mf », « cresc. ») : la moitié au moins de ses syllabes."""
    n = sum(forme_nuance(t) in DYNAMIQUES for t, *_ in syl)
    return n * 2 >= len(syl)


def forme_nuance(t):
    return ''.join(c for c in t.lower() if c.isalpha())


def bande_paroles(syl, lettres, par, cle, g, a):
    """Bande repérée sur l'image gardée comme ligne de paroles : elle en a l'air avec une confiance du lecteur d'au
    moins CONFIANCE_BANDE ; ou bien (chantier R), avec une confiance d'au moins CONFIANCE_ALIGNEE, ses syllabes
    tombent sous les attaques de sa portée (bande_alignee). Une ligne de mélismes aux syllabes très espacées et aux
    longs traits de prolongation est lue avec peu d'assurance (soliste d'un scan du réglage m. 16-18), mais sa place
    sous les notes la trahit ; un texte qui n'est pas des paroles (titre, indication) ne suit pas les notes."""
    if ressemble_paroles(syl, lettres):
        return True
    if not BANDE_ALIGNEE or not ressemble_paroles(syl, lettres, CONFIANCE_ALIGNEE):
        return False
    il = g['interligne']
    att = groupes(par.get(cle, []), il, a, il / 10)
    return bande_alignee([x for _, x, _ in syl], [x for x, _ in att], il)


def bande_alignee(xs, xs_att, il):
    """Les syllabes d'une bande vont sur les attaques de la portée : au moins 3 et ALIGNEES_BANDE des syllabes ou des
    attaques (le plus petit des deux : le lecteur de notes en perd) posées par place_recale, à moins de PRES_ATTAQUE
    interligne de leur attaque en médiane."""
    if len(xs) < 3 or len(xs_att) < 3:
        return False
    dx = []
    choix = place_recale(xs, xs_att, il, decalage=dx)
    if len(choix) < max(3, ALIGNEES_BANDE * min(len(xs), len(xs_att))):
        return False
    return median(abs(xs[i] - dx[0] - xs_att[j]) for i, j in choix.items()) <= PRES_ATTAQUE * il


def ressemble_paroles(syl, lettres, confiance=CONFIANCE_BANDE):
    """Une bande lue est-elle une ligne de paroles ? Au moins 3 syllabes, la moitié d'au moins 2 lettres, pas une
    suite d'accords chiffrés (« Am D7 G »), et une confiance moyenne du lecteur d'au moins « confiance »."""
    if len(syl) < 3 or sum(len(t) >= 2 for t, _, _ in syl) * 2 < len(syl):
        return False
    if accords(syl):
        return False
    return _confiance(lettres) >= confiance


def _confiance(lettres):
    confs = [c for ch, _, _, c in lettres if ch.strip()]
    return sum(confs) / len(confs) if confs else 0.0


def rapproche_lecteurs(syl, autres, interligne, ecart=0.8):
    """Pour chaque syllabe du premier lecteur, le texte de chaque autre lecteur en face (syllabe la plus proche à
    moins de « ecart » interligne, une seule fois) ou « »."""
    out = [[''] * len(autres) for _ in syl]
    for k, lst in enumerate(autres):
        couples = sorted((abs(x - y), i, j) for i, (_, x, *_) in enumerate(syl) for j, (_, y, _) in enumerate(lst)
                         if abs(x - y) < ecart * interligne)
        pris_i, pris_j = set(), set()
        for _, i, j in couples:
            if i not in pris_i and j not in pris_j:
                out[i][k] = lst[j][0]
                pris_i.add(i)
                pris_j.add(j)
    return out


def fusionne(lues, audiveris, marge=0.3):
    """Syllabes lues par le lecteur de lignes et syllabes d'Audiveris de la même ligne : [(texte lu, x, syllabique,
    texte d'Audiveris en face ou « »)], triées par x. Une syllabe d'Audiveris dont la boîte contient le milieu d'une
    syllabe lue (à « marge » hauteur près) lui est associée ; celles que le lecteur n'a pas vues sont gardées (texte
    d'Audiveris des deux côtés)."""
    out, prises = [], set()
    for t, x, sy in lues:
        face = [i for i, s in enumerate(audiveris)
                if s['x'] - marge * s['h'] <= x <= s['x'] + s['w'] + marge * s['h'] and i not in prises]
        aud = ''
        if face:
            i = min(face, key=lambda i: abs(audiveris[i]['x'] + audiveris[i]['w'] / 2 - x))
            prises.add(i)
            aud = audiveris[i]['v']
        out.append((t, x, sy, aud))
    for i, s in enumerate(audiveris):
        if i in prises or not any(c.isalpha() for c in s['v']):
            continue
        cx = s['x'] + s['w'] / 2
        # recouvre-t-elle une syllabe lue ? (deux syllabes lues dans une boîte d'Audiveris collée)
        if any(s['x'] <= x <= s['x'] + s['w'] for _, x, _, _ in out):
            continue
        out.append((s['v'], cx, s.get('syl', 'single'), s['v']))
    return sorted(out, key=lambda t: t[1])


# --- lignes entières reportées sur les notes d'un autre lecteur (homr) ---------------------------------------------
#
# Audiveris perd des notes ; une syllabe lue sous une note qu'il n'a pas vue reste sans attaque. Quand l'arbitre
# prend une portée chez homr (qui a lu ces notes mais ne donne ni paroles ni positions), la ligne de paroles entière
# est reposée sur ses notes : l'abscisse de chaque note de homr est celle de la note d'Audiveris de même hauteur que
# l'alignement des deux lectures de la portée lui associe, ou est interpolée selon son instant entre deux notes ainsi
# placées (les instants d'Audiveris, eux, sont souvent faux sur un scan) ; puis la même programmation dynamique que
# place() pose les syllabes par leur abscisse.

def ecrit_lignes(lignes, f):
    """Lignes notées par relit_et_place -> JSON (texte des syllabes posées repris de leur <lyric>, qui a pu être
    corrigé depuis, par exemple par texte_connu)."""
    import json
    out = []
    for li in lignes:
        syl = []
        for x, texte, sy, ly, *elidable in li['syllabes']:
            if ly is not None:
                texte, sy = ly.findtext('text') or texte, ly.findtext('syllabic') or sy
            syl.append([round(float(x), 1), texte, sy] + [round(float(e), 1) for e in elidable if e is not None])
        out.append(dict(li, syllabes=syl))
    Path(f).write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')


def indices_portees(root):
    """Rang, parmi les portées de music21 (une par portée d'une partie à plusieurs portées), de la première portée
    de chaque partie du MusicXML."""
    out, k = [], 0
    for part in root.findall('part'):
        out.append(k)
        k += max([int(x.text) for x in part.iter('staves') if (x.text or '').strip().isdigit()] or [1])
    return out


def lit_lignes(f):
    """JSON de ecrit_lignes -> {rang de la portée chez music21 (lecture.lire_musicxml) : [ligne]}, ou {}."""
    import json
    if not f or not Path(f).exists():
        return {}
    out = {}
    for li in json.loads(Path(f).read_text(encoding='utf-8')):
        out.setdefault(li['indice'], []).append(li)
    return out


def ancres(xml):
    """Notes d'Audiveris dont on connaît l'abscisse : ({n (rang de la mesure + 1): système}, {rang de la portée chez
    music21: {système: [(x, hauteur MIDI, n de la mesure, place dans la mesure)]}}), x en dixièmes depuis le début du
    système (comme rattache_paroles.attaques), notes triées par x puis hauteur (accords compris, silences et petites
    notes exclus). La place dans la mesure (0 au début, 1 à la fin) vient de l'abscisse, entre la première note de la
    mesure (toutes portées) et celle de la mesure suivante : les durées d'Audiveris sont souvent fausses sur un
    scan, ses abscisses non."""
    root = xml if isinstance(xml, ET.Element) else ET.parse(xml).getroot()
    systeme_de, notes = {}, {}
    pas = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
    for pi, (part, k0) in enumerate(zip(root.findall('part'), indices_portees(root))):
        si, debut = -1, 0.0
        for k, m in enumerate(part.findall('measure'), 1):
            if si < 0 or m.find('print[@new-system="yes"]') is not None or m.find('print[@new-page="yes"]') is not None:
                si, debut = si + 1, 0.0
            systeme_de.setdefault(k, si)
            for n in m.findall('note'):
                p = n.find('pitch')
                if p is None or n.find('grace') is not None or n.get('default-x') is None:
                    continue
                try:
                    h = (int(p.findtext('octave')) + 1) * 12 + pas[p.findtext('step')] + round(float(p.findtext('alter') or 0))
                except (TypeError, ValueError, KeyError):
                    continue
                cle = k0 + int(n.findtext('staff') or 1) - 1
                notes.setdefault(cle, {}).setdefault(si, []).append((debut + float(n.get('default-x')), h, k))
            debut += float(m.get('width') or 0)
    xs = {}
    for par_sys in notes.values():
        for lst in par_sys.values():
            for x, _, k in lst:
                xs.setdefault(k, []).append(x)
    bornes = {}
    for k, v in xs.items():
        if k + 1 in xs and systeme_de.get(k + 1) == systeme_de[k] and min(xs[k + 1]) > min(v):
            bornes[k] = (min(v), min(xs[k + 1]))
        else:  # dernière mesure du système : la dernière note est à peu près à la place de sa dernière attaque
            bornes[k] = (min(v), max(v) + max(10.0, 0.25 * (max(v) - min(v))))
    for cle, par_sys in notes.items():
        for si, lst in par_sys.items():
            par_sys[si] = sorted((x, h, k, (x - bornes[k][0]) / (bornes[k][1] - bornes[k][0])) for x, h, k in lst)
    return systeme_de, notes


def _chaine(points):
    """Plus longue suite de points (t, x) croissante en t et en x (une syllabe ne recule pas)."""
    if not points:
        return []
    meilleur, prec = [1] * len(points), [None] * len(points)
    for i, (t, x) in enumerate(points):
        for j in range(i):
            if points[j][0] < t and points[j][1] < x and meilleur[j] + 1 > meilleur[i]:
                meilleur[i], prec[i] = meilleur[j] + 1, j
    i = max(range(len(points)), key=lambda i: meilleur[i])
    out = []
    while i is not None:
        out.append(points[i])
        i = prec[i]
    return out[::-1]


def _cout(a, b, ecart):
    """Coût d'associer une note d'Audiveris et une note d'un autre lecteur (None : impossible)."""
    if a[1] != b[1] or a[2] != b[2]:
        return None
    return ecart * min(1.0, abs(float(a[3]) - float(b[3])))


def aligne_notes(audiveris, autres, ecart=0.4, saut=0.5):
    """Alignement des notes d'Audiveris [(x, hauteur, mesure, place dans la mesure)] (triées par x) et d'un autre
    lecteur [(t, hauteur, mesure, place dans la mesure)] (triées par t) ; place : de 0 au début de la mesure à 1 à la
    fin. Deux notes ne vont ensemble que de même hauteur et dans la même mesure ; à hauteurs égales (notes
    répétées), la place départage (coût « ecart » × écart des places). Une note sans partenaire coûte « saut ».
    Renvoie [(i, j)]."""
    n, m = len(audiveris), len(autres)
    inf = float('inf')
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        for j in range(m + 1):
            if i or j:
                D[i][j] = min(D[i - 1][j] + saut if i else inf, D[i][j - 1] + saut if j else inf)
            if i and j:
                c = _cout(audiveris[i - 1], autres[j - 1], ecart)
                if c is not None:
                    D[i][j] = min(D[i][j], D[i - 1][j - 1] + c)
    out, i, j = [], n, m
    while i and j:
        c = _cout(audiveris[i - 1], autres[j - 1], ecart)
        if c is not None and abs(D[i][j] - D[i - 1][j - 1] - c) < 1e-9:
            out.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif abs(D[i][j] - D[i - 1][j] - saut) < 1e-9:
            i -= 1
        else:
            j -= 1
    return out[::-1]


def reperes(audiveris, autres):
    """Couples (instant t de l'autre lecteur, x d'Audiveris) des notes alignées (aligne_notes). autres : [(t,
    hauteur, mesure, place dans la mesure)] triés par t."""
    return [(float(autres[j][0]), audiveris[i][0]) for i, j in aligne_notes(audiveris, autres)]


def interpole(P, t):
    """x à l'instant t, P = [(t, x)] croissants (au moins deux) : interpolé entre deux repères, pente moyenne
    au-delà."""
    if t <= P[0][0] or t >= P[-1][0]:
        pente = (P[-1][1] - P[0][1]) / (P[-1][0] - P[0][0])
        t0, x0 = P[0] if t <= P[0][0] else P[-1]
        return x0 + pente * (t - t0)
    k = next(k for k in range(1, len(P)) if t <= P[k][0])
    (t0, x0), (t1, x1) = P[k - 1], P[k]
    return x0 + (x1 - x0) * (t - t0) / (t1 - t0)


ALIGNEES_MIN = 0.7  # part des notes d'Audiveris alignées sur l'autre lecteur pour se fier aux positions estimées


def reporte_lignes(lignes, ancres_, portees, pos):
    """Lignes de paroles lues (lit_lignes) reposées sur les notes d'un autre lecteur, recalées sur les mesures
    d'Audiveris (n de mesure d'Audiveris). portees : {rang de la portée chez music21: notes} (les portées prises chez
    l'autre lecteur sur une page, avec les paroles qu'y a déjà reportées lecture._reporte_paroles) ; pos : {n: (rang,
    début, durée)} des mesures.

    Une ligne n'est reposée que sur un système où l'on peut se fier aux positions estimées : au moins ALIGNEES_MIN
    des notes d'Audiveris de la portée y sont alignées sur l'autre lecteur. Ailleurs (hauteurs mal lues par l'un des
    deux, scan à 131 dpi par exemple), le report d'origine reste. Abscisse de
    chaque note : celle de la note d'Audiveris de même hauteur que l'alignement de la portée lui associe ; sinon
    interpolée selon son instant entre les notes ainsi placées de toutes ces portées (les instants sont communs aux
    portées), en gardant la plus longue suite croissante. Renvoie {rang: copies des notes avec leurs paroles
    ({couplet: {texte, syl}})} pour les portées où une ligne a été reposée."""
    from fractions import Fraction as F
    systeme_de, aud = ancres_
    copies, par_sys, points, reposer = {}, {}, {}, set()
    for k, notes in portees.items():
        copies[k] = sorted((dict(n, paroles=dict(n.get('paroles') or {})) for n in notes),
                           key=lambda n: (F(n['t']), n['pitch']))
        for n in copies[k]:
            if n['mesure'] in systeme_de and n['mesure'] in pos:
                par_sys.setdefault((k, systeme_de[n['mesure']]), []).append(n)
    for (k, si), ns in par_sys.items():
        autres = [(F(n['t']), n['pitch'], n['mesure'],
                   (F(n['t']) - F(pos[n['mesure']][1])) / F(pos[n['mesure']][2]) if pos[n['mesure']][2] else 0)
                  for n in ns]
        a = aud.get(k, {}).get(si, [])
        r = reperes(a, autres)
        for t, x in r:
            points.setdefault(si, {}).setdefault(t, []).append(x)
        if a and len(r) >= ALIGNEES_MIN * len(a):
            reposer.add((k, si))
    chaines = {si: _chaine(sorted((t, median(xs)) for t, xs in d.items())) for si, d in points.items()}
    out = {}
    for k in portees:
        par_systeme = {}
        for li in lignes.get(k, []):
            par_systeme.setdefault(li['systeme'], []).append(li)
        for si, lis in par_systeme.items():
            ns, P = par_sys.get((k, si), []), chaines.get(si, [])
            if (k, si) not in reposer or len(P) < 2 or not ns:
                continue
            att = []
            for x, n in sorted(((interpole(P, float(n['t'])), n) for n in ns), key=lambda t: t[0]):
                if att and x - att[-1][0] < GROUPE * 10:
                    continue
                att.append((x, n))
            for n in ns:
                n['paroles'] = {}
            for li in lis:
                syl = li['syllabes']
                dx, xs_att = [], [x for x, _ in att]
                choix = place_recale([s[0] for s in syl], xs_att, 10.0, decalage=dx) if syl else {}
                reunies = elisions([s[1:3] for s in syl], [s[0] - dx[0] for s in syl], choix, xs_att, 10.0,
                                   [s[3] if len(s) > 3 else None for s in syl]) if choix else {}
                for i, j in choix.items():
                    texte, sy = reunies[i][1:3] if i in reunies else syl[i][1:3]
                    att[j][1]['paroles'][int(li['couplet'])] = {'texte': texte, 'syl': sy}
            out[k] = copies[k]
    return out
