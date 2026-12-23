"""Étiquettes des portées d'un scan : le nom écrit à gauche de chaque portée (« Soprano », « S », « Org. »…), système
par système, et le pupitre qu'il désigne.

Audiveris ne lit presque jamais ces noms (toutes ses parties s'appellent « Voice ») et range les portées par position :
quand le nombre de portées change d'un système à l'autre (soliste sur une page seulement, orgue masqué), ses parties
mêlent plusieurs pupitres. On relit donc la marge de chaque portée dans l'image du livre .omr (PP-OCR), et
lecture.regroupe_parties range les portées par pupitre.

- pupitre(texte) : nom normalisé (« Soprano », « Alto 1 », « Orgue »…) d'une étiquette, entière ou abrégée, en
  français, anglais, allemand ou italien ; None si ce n'est pas un nom de pupitre ;
- systemes_livre(livre) : par système du livre, ses parties (portées, hauteurs) et l'étiquette lue de chaque portée.
"""
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

# formes normalisées (minuscules, sans accent ni ponctuation) -> pupitre ; les abréviations d'une lettre ne valent
# que seules (« S », « A. », « T », « B »), jamais au milieu d'un mot
PUPITRES = [
    ('Soliste', r'sol|soli|solo|solos|soliste|solistes|solist|solisten|solista|solisti|chantre|cantor|vorsanger'),
    ('Soprano', r's|so|sop|sopr|sopran|soprano|sopranos|soprane|sopranes|soprani|dessus|sopr?\w*'),
    ('Mezzo', r'ms|mez|mezzo|mezzosoprano|mezzosopran'),
    ('Alto', r'a|al|alt|alto|altos|alti|contralto|contraltos|contralti|contr|altus'),
    ('Ténor', r't|te|ten|tenor|tenors|tenore|tenori|taille'),
    ('Baryton', r'bar|bt|bart|baryton|barytons|bariton|baritone|baritono|baritoni'),
    ('Basse', r'b|bs|bas|bass|basse|basses|basso|bassi|basse?\w*'),
    ('Orgue', r'org|orgue|orgues|organ|organo|orgel'),
    ('Piano', r'p|pno|pn|pf|pft|piano|pianoforte|klavier|clavier|harmonium|harm|acc|accomp|accompagnement|'
              r'accompaniment|keyboard|kbd|clav'),
]
# « S/A », « T.B. », « Sopranos-Altos » : deux pupitres sur une portée (lignes._serree les sépare)
SERRES = [('S/A', r'(s|sop\w*)alt\w*|(s|sop|sopr|sopran[oei]?s?)a|femmes|women|dames'), ('T/B', r'(t|ten\w*)(b|bas\w*)|hommes|men|messieurs')]
ROMAINS = {'i': 1, 'ii': 2, 'iii': 3, 'iv': 4}
# lettres que l'OCR confond avec des chiffres dans une étiquette d'une lettre
CHIFFRES_LETTRES = {'5': 's', '8': 'b', '0': 'o', '1': 'l', '7': 't'}
CLAVIERS = ('Orgue', 'Piano')
CONFIANCE_MIN = 60  # confiance moyenne de PP-OCR (en %) en dessous de laquelle une étiquette n'est pas crue
ECART_MAX = 10  # une étiquette finit à moins de 10 interlignes du début des portées


def _norme(texte):
    t = unicodedata.normalize('NFKD', texte or '').encode('ascii', 'ignore').decode().lower()
    return t


def pupitre(texte):
    """Pupitre désigné par une étiquette (« Soprano », « Sop. 1 », « S », « Tenore II », « Org. ») ou None.
    Le numéro de division (1, 2, I, II) est gardé : « Soprano 1 »."""
    t = _norme(texte).strip()
    if not t:
        return None
    if re.fullmatch(r'[\W_]*[0-9][\W_]*', t):
        t = CHIFFRES_LETTRES.get(re.sub(r'\W', '', t), t)  # « 5 » pour « S », « 8 » pour « B »
    # numéro de division à la fin : « S1 », « Sop. 2 », « Tenor II » (chiffre romain séparé du nom : « Soprani »
    # n'est pas « Soprano 1 »)
    num = None
    # (un « 8 » est celui de la clé de sol octaviée écrit dans l'étiquette du ténor : « T. 8. »)
    t = re.sub(r'\W8\W*$', '', t) if re.match(r'\W*t', t) else t
    m = re.fullmatch(r'(.*[a-z].*?)[\s.]*([1-4])\W*', t) or re.fullmatch(r'(.*[a-z].*?)[\s.]+(i{1,3}|iv)\W*', t)
    if m:
        t, num = m.group(1), int(m.group(2)) if m.group(2).isdigit() else ROMAINS[m.group(2)]
    mots = re.sub(r'[^a-z]', '', t)
    if not mots or len(mots) > 20:
        return None
    for nom, motif in SERRES:
        if re.fullmatch(motif, mots) and (len(mots) > 2 or re.fullmatch(r'\W*[st]\W*[/\-&+.,]?\W*[ab]\W*', t)):
            return nom
    for nom, motif in PUPITRES:
        if re.fullmatch(motif, mots):
            if len(mots) == 1 and not re.fullmatch(r'\W*[a-z]\W*', t):
                continue  # une lettre isolée seulement si elle est seule dans l'étiquette
            return nom if num is None or nom in CLAVIERS else f'{nom} {num}'
    return None


# --- géométrie du livre et lecture de la marge ----------------------------------------------------

def _portee(st):
    """(gauche, haut, bas) d'une portée du livre : bord gauche et lignes extrêmes au bord gauche."""
    ys = []
    for li in st.iter('line'):
        p = li.find('point')
        if p is not None:
            ys.append(float(p.get('y')))
    if not ys:
        return None
    return int(st.get('left')), min(ys), max(ys)


def geometrie(livre):
    """Par page du livre, ses systèmes : [{'parties': [{'id', 'portees': [(gauche, haut, bas)]}], 'mesures': n}].
    Les parties sont dans l'ordre du système, de haut en bas."""
    pages = []
    with zipfile.ZipFile(livre) as z:
        feuilles = sorted((int(m.group(1)), n) for n in z.namelist()
                          if (m := re.fullmatch(r'sheet#(\d+)/sheet#\d+\.xml', n)))
        for num, nom in feuilles:
            root = ET.fromstring(z.read(nom))
            il = root.find('scale/interline')
            interligne = float(il.get('main')) if il is not None else 20.0
            systemes = []
            for sy in root.iter('system'):
                parties = []
                for pa in sy.findall('part'):
                    pts = [g for st in pa.iter('staff') if (g := _portee(st))]
                    if pts:
                        parties.append({'id': pa.get('id'), 'portees': pts})
                if not parties:
                    continue
                ps = sy.findall('part')
                n = len(ps[0].findall('.//measure')) if ps else len(sy.findall('.//stack'))
                systemes.append({'parties': parties, 'mesures': n})
            pages.append({'feuille': num, 'interligne': interligne, 'systemes': systemes})
    return pages


def image_feuille(livre, num):
    """Image binaire (noir = encre) de la feuille num du livre, en tableau numpy, ou None."""
    import io
    import numpy as np
    from PIL import Image
    with zipfile.ZipFile(livre) as z:
        nom = f'sheet#{num}/BINARY.png'
        if nom not in z.namelist():
            return None
        im = Image.open(io.BytesIO(z.read(nom))).convert('L')
    return np.asarray(im) < 128


def boites_marge(encre, portees, il):
    """Boîtes de texte (x0, y0, x1, y1) dans la marge gauche d'un système : à gauche des portées, entre le haut de la
    première et le bas de la dernière (à 2 interlignes près). Les accolades et crochets (traits hauts) et les
    poussières sont écartés ; les lettres voisines sont réunies en mots, les mots voisins en lignes."""
    import cv2
    import numpy as np
    gauche = min(p[0] for p in portees)
    x1 = int(gauche - 0.5 * il)
    y0, y1 = int(max(0, min(p[1] for p in portees) - 2.5 * il)), int(max(p[2] for p in portees) + 2.5 * il)
    if x1 <= 2 * il:
        return []
    zone = encre[y0:y1, :x1].astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(zone, connectivity=8)
    garde = np.zeros_like(zone)
    for k in range(1, n):
        x, y, w, h, a = st[k]
        if h > 3.2 * il or w > 25 * il or a < 0.02 * il * il:
            continue  # accolade, crochet, cadre ; poussière
        # trait vertical fin et haut (bord du scan, morceau d'accolade) : pas une lettre
        if h > 1.8 * il and w < 0.35 * il:
            continue
        garde[lab == k] = 1
    if not garde.any():
        return []
    # lettres voisines réunies : dilatation horizontale (espace entre mots) et un peu verticale (accents, points)
    noyau = np.ones((max(1, int(0.5 * il)), max(1, int(1.2 * il))), np.uint8)
    n2, lab2, st2, _ = cv2.connectedComponentsWithStats(cv2.dilate(garde, noyau), connectivity=8)
    out = []
    for k in range(1, n2):
        x, y, w, h, _ = st2[k]
        dedans = garde[y:y + h, x:x + w] & (lab2[y:y + h, x:x + w] == k)
        ys, xs = np.nonzero(dedans)
        if len(ys) == 0:
            continue
        bx0, bx1, by0, by1 = x + xs.min(), x + xs.max() + 1, y + ys.min(), y + ys.max() + 1
        if by1 - by0 < 0.7 * il or by1 - by0 > 3.2 * il:
            continue  # trop petit pour une lettre lisible, ou plusieurs lignes mêlées
        out.append((int(bx0), int(by0 + y0), int(bx1), int(by1 + y0)))
    return out


def lit_boites(encre, boites, lecteur=None):
    """Texte lu dans chaque boîte (PP-OCR par défaut), avec la confiance moyenne : [(texte, confiance)]."""
    import numpy as np
    from PIL import Image
    if not boites:
        return []
    if lecteur is None:
        from . import ocr_paroles
        if ocr_paroles.PPOCR is None:
            return [('', 0.0)] * len(boites)
        lecteur = ocr_paroles.ppocr_lignes
    images = []
    for x0, y0, x1, y1 in boites:
        h = y1 - y0
        m = max(2, int(0.3 * h))
        a = encre[max(0, y0 - m):y1 + m, max(0, x0 - m):x1 + m]
        images.append(Image.fromarray(np.where(a, 0, 255).astype(np.uint8)))
    out = []
    for lettres in lecteur(images):
        txt = ''.join(c for c, *_ in lettres)
        conf = sum(c[3] for c in lettres) / len(lettres) if lettres else 0.0
        out.append((txt.strip(), conf))
    return out


def etiquettes_systeme(encre, systeme, il, lecteur=None):
    """Étiquette de chaque portée du système, dans l'ordre (de haut en bas) : (pupitre ou None, texte lu).

    Une étiquette se rattache à la portée dont elle est à hauteur ; posée entre deux portées d'une même accolade
    (« Orgue », « Piano »), elle vaut pour les deux. Une étiquette qui n'est pas un nom de pupitre est ignorée."""
    portees = [p for pa in systeme['parties'] for p in pa['portees']]
    boites = boites_marge(encre, portees, il)
    lus = lit_boites(encre, boites, lecteur)
    out = [(None, '')] * len(portees)
    gauche = min(p[0] for p in portees)
    # lecture douteuse, ou texte loin des portées (bord du scan, titre) : pas une étiquette
    lues = [(b, txt) for b, (txt, conf) in zip(boites, lus)
            if txt and conf >= CONFIANCE_MIN and b[2] >= gauche - ECART_MAX * il]
    # mots d'une même ligne réunis (« S A », « Sop. 1 ») : une boîte rejoint la ligne qu'elle chevauche en hauteur
    lignes_txt = []
    for b, txt in sorted(lues, key=lambda x: x[0][0]):
        lg = next((lg for lg in lignes_txt if min(lg[0][3], b[3]) - max(lg[0][1], b[1]) > 0.5 * min(
            lg[0][3] - lg[0][1], b[3] - b[1])), None)
        if lg is None:
            lignes_txt.append([b, [txt]])
        else:
            lg[0] = (min(lg[0][0], b[0]), min(lg[0][1], b[1]), max(lg[0][2], b[2]), max(lg[0][3], b[3]))
            lg[1].append(txt)
    cands = []
    for b, txts in lignes_txt:
        # la ligne entière, à défaut son dernier mot (le plus près des portées)
        txt = ' '.join(txts)
        nom = pupitre(txt)
        if nom is None and len(txts) > 1:
            txt = txts[-1]
            nom = pupitre(txt)
        if nom is not None:
            cands.append((b, txt, nom))
    # rattachement : la portée à hauteur de la ligne ; entre deux portées d'une accolade de clavier, les deux
    par_portee = {}
    for (x0, y0, x1, y1), txt, nom in cands:
        yc = (y0 + y1) / 2
        dans = [k for k, (_, h, b) in enumerate(portees) if h - 1.0 * il <= yc <= b + 1.0 * il]
        if not dans:
            entre = [k for k in range(len(portees) - 1) if portees[k][2] < yc < portees[k + 1][1]]
            if entre and nom in CLAVIERS:
                dans = [entre[0], entre[0] + 1]
        for k in dans:
            par_portee.setdefault(k, []).append((yc, x1, txt, nom))
    for k, cs in par_portee.items():
        # étiquettes empilées devant une même portée (« S » sur « A » : portée des sopranos et des altos) : réunies de
        # haut en bas ; à défaut, la plus proche du milieu de la portée
        cs.sort()
        nom = pupitre(' '.join(c[2] for c in cs)) if len(cs) > 1 else None
        if nom is not None:
            out[k] = (nom, ' '.join(c[2] for c in cs))
        else:
            milieu = (portees[k][1] + portees[k][2]) / 2
            c = min(cs, key=lambda c: (abs(c[0] - milieu), -c[1]))
            out[k] = (c[3], c[2])
    return out


def noms_homr(pos, encre, lecteur=None):
    """Scan lu par homr seul (sans livre d'Audiveris, chantier 07) : étiquette de chaque portée lue par homr, d'après
    la marge de ses systèmes sur l'image de la page.

    pos : page.positions.json de homr_lecteur (boîtes des portées, voix par voix) ; encre : image binaire de la page.
    Les systèmes à accolade (homr lit les deux portées d'un chœur serré comme une seule) sont coupés en deux portées
    (paroles_homr.sous_portees). Chaque portée garde le pupitre lu le plus souvent dans ses systèmes.
    Renvoie {(voix de homr, n° de portée dans la voix, à partir de 1): pupitre}, seulement pour les portées nommées."""
    from collections import Counter
    from statistics import median
    from . import paroles_homr
    votes = {}
    for sy in paroles_homr.systemes(pos):
        cles, portees = [], []
        for v, _, b in sy:
            for n, bb in enumerate(paroles_homr.sous_portees(encre, b), 1):
                cles.append((v, n))
                portees.append((bb['gauche'], bb['haut'], bb['bas'], bb['interligne']))
        if not portees:
            continue
        ordre = sorted(range(len(portees)), key=lambda k: portees[k][1])
        systeme = {'parties': [{'portees': [portees[k][:3] for k in ordre]}]}
        noms = etiquettes_systeme(encre, systeme, median(p[3] for p in portees), lecteur)
        for k, (nom, _) in zip(ordre, noms):
            if nom:
                votes.setdefault(cles[k], Counter())[nom] += 1
    return {c: v.most_common(1)[0][0] for c, v in votes.items()}


def systemes_livre(livre, lecteur=None):
    """Systèmes du livre dans l'ordre des pages : [{'parties': [{'id', 'portees', 'noms': [pupitre ou None]}],
    'mesures': n, 'page': rang de la feuille}]."""
    out = []
    for pg in geometrie(livre):
        encre = image_feuille(livre, pg['feuille'])
        for sy in pg['systemes']:
            if encre is None:
                noms = [(None, '')] * sum(len(pa['portees']) for pa in sy['parties'])
            else:
                noms = etiquettes_systeme(encre, sy, pg['interligne'], lecteur)
            k = 0
            for pa in sy['parties']:
                pa['noms'] = [noms[k + i][0] for i in range(len(pa['portees']))]
                pa['textes'] = [noms[k + i][1] for i in range(len(pa['portees']))]
                k += len(pa['portees'])
            out.append(dict(sy, page=pg['feuille']))
    return out


# --- regroupement des parties d'Audiveris par pupitre ----------------------------------------------

def _cles_systemes(systemes):
    """Colonne de chaque partie de chaque système d'après les étiquettes lues : [[nom ou None]]. Une partie porte le
    nom commun de ses portées. Deux parties d'un même système qui portent le même nom de voix sont distinguées
    (« Soliste », « Soliste (2) ») ; dans un système où ce nom est moins souvent écrit, une partie va à la colonne
    qu'avait sa partie d'Audiveris (même numéro) là où il ne pouvait pas y avoir de doute. Un clavier n'est pas
    dédoublé : Audiveris lit parfois ses deux mains comme deux parties."""
    bruts = []
    for sy in systemes:
        ligne = []
        for pa in sy['parties']:
            noms = {n for n in pa['noms'] if n}
            ligne.append(noms.pop() if len(noms) == 1 else None)
        bruts.append(ligne)
    combien = {}
    for ligne in bruts:
        for n in set(ligne):
            if n and n not in CLAVIERS:
                combien[n] = max(combien.get(n, 0), ligne.count(n))
    # parties d'Audiveris -> colonne, dans les systèmes où chaque nom est écrit autant de fois qu'au plus
    assoc = {}
    for sy, ligne in zip(systemes, bruts):
        vus = {}
        for pa, n in zip(sy['parties'], ligne):
            if n and n not in CLAVIERS and ligne.count(n) == combien[n]:
                vus[n] = vus.get(n, 0) + 1
                assoc.setdefault((pa['id'], n), vus[n])
    out = []
    for sy, ligne in zip(systemes, bruts):
        res, pris = [], set()
        for pa, n in zip(sy['parties'], ligne):
            if not n or n in CLAVIERS or combien[n] == 1:
                res.append(n)
                continue
            k = assoc.get((pa['id'], n)) if ligne.count(n) < combien[n] else None
            if k is None or (n, k) in pris:
                k = next(i for i in range(1, combien[n] + 2) if (n, i) not in pris)
            pris.add((n, k))
            res.append(n if k == 1 else f'{n} ({k})')
        out.append(res)
    return out


def _forme(sy):
    return tuple(len(pa['portees']) for pa in sy['parties'])


# pupitres que porte une portée de chœur serré : une étiquette lue à moitié (« S » pour « S A » empilés) les désigne
COMPOSANTES = {'S/A': ('Soprano', 'Alto', 'Mezzo'), 'T/B': ('Ténor', 'Basse', 'Baryton')}


def _reunit_composantes(systemes, cles, portees, cle_col):
    """Une portée « S A » lue « S » dans un système, « S A » dans un autre : deux colonnes pour une même portée. Une
    colonne qui porte un des pupitres d'une colonne de chœur serré (Soprano pour S/A, Basse pour T/B), qui n'est
    jamais dans le même système qu'elle, et qui a autant de portées et les mêmes clés, rejoint cette colonne, si elle
    est la seule dans ce cas. Un déchant « S » écrit au-dessus de la portée « S/A » reste à part (les deux sont dans le
    même système), comme les portées Soprano et Alto d'une page en partition ouverte (elles sont deux)."""
    for serre, parts in COMPOSANTES.items():
        if serre not in portees:
            continue
        avec = {s for s, ligne in enumerate(cles) if serre in ligne}
        cands = [c for c in portees if c.split(' ')[0] in parts]
        # une seule : Soprano et Alto chacun sur sa portée (partition ouverte, puis serrée) restent des colonnes
        if len(cands) == 1 and not ({s for s, ligne in enumerate(cles) if cands[0] in ligne} & avec)                 and portees[cands[0]] == portees[serre]                 and not (cle_col.get(cands[0]) and cle_col.get(serre) and cle_col[cands[0]] != cle_col[serre]):
            c = cands[0]
            for ligne in cles:
                for k, x in enumerate(ligne):
                    if x == c:
                        ligne[k] = serre
            del portees[c]
            cle_col.pop(c, None)


def colonnes(systemes):
    """Colonne (pupitre) de chaque partie de chaque système et ordre des colonnes : (colonnes, ordre), ou None si les
    étiquettes ne suffisent pas.

    - étiquette lue : la colonne de ce nom ;
    - sans étiquette : la colonne qu'elle a dans le système entièrement nommé de même forme (mêmes parties, mêmes
      portées) le plus proche, si les étiquettes lues ne le contredisent pas ; sinon, la première colonne libre de
      même nombre de portées entre ses voisines nommées ; sinon une colonne nouvelle (« Portée k »).
    Les étiquettes ne servent que si un système au moins en a sur la moitié de ses parties (deux au moins) : une
    étiquette isolée peut être une lecture de hasard."""
    cles = _cles_systemes(systemes)
    if not any(sum(1 for c in ligne if c) >= max(2, len(ligne) / 2) for ligne in cles):
        return None
    portees = {}  # colonne -> nombre de portées d'une partie qui la porte
    cle_col = {}  # colonne -> clés de ses portées (du MusicXML, si regroupe les a notées)
    for sy, ligne in zip(systemes, cles):
        for pa, c in zip(sy['parties'], ligne):
            if c:
                portees.setdefault(c, len(pa['portees']))
                cle_col.setdefault(c, pa.get('cles'))
    _reunit_composantes(systemes, cles, portees, cle_col)
    cles_lues = [list(ligne) for ligne in cles]
    complets = [s for s, ligne in enumerate(cles) if all(ligne)]
    for s, ligne in enumerate(cles):
        if all(ligne):
            continue
        modele = sorted((t for t in complets if _forme(systemes[t]) == _forme(systemes[s])),
                        key=lambda t: (abs(t - s), t > s))
        if modele and all(c is None or c == r for c, r in zip(ligne, cles[modele[0]])):
            cles[s] = list(cles[modele[0]])
    # ordre des colonnes : fusion des ordres de haut en bas des systèmes (le premier vu d'abord)
    ordre = []
    for ligne in cles:
        connus = list(dict.fromkeys(c for c in ligne if c))
        for k, c in enumerate(connus):
            if c in ordre:
                continue
            suivant = next((x for x in connus[k + 1:] if x in ordre), None)
            ordre.insert(ordre.index(suivant) if suivant else len(ordre), c)
    for s, ligne in enumerate(cles):
        pris = {c for c in ligne if c}
        for k, c in enumerate(ligne):
            if c:
                continue
            n_p = len(systemes[s]['parties'][k]['portees'])
            avant = next((ligne[x] for x in range(k - 1, -1, -1) if ligne[x]), None)
            apres = next((ligne[x] for x in range(k + 1, len(ligne)) if ligne[x]), None)
            lo = ordre.index(avant) + 1 if avant in ordre else 0
            hi = ordre.index(apres) if apres in ordre else len(ordre)
            # même nombre de portées et mêmes clés (clé de sol octaviée comprise : une portée sans étiquette en clé de
            # sol, une portée S/A de chœur serré, ne va pas au ténor)
            cles_p = systemes[s]['parties'][k].get('cles')
            cands = [c2 for c2 in ordre[lo:hi] if c2 not in pris and portees.get(c2) == n_p
                     and (not cles_p or not cle_col.get(c2) or cle_col[c2] == cles_p)]
            # de préférence la colonne de la même partie d'Audiveris dans le système nommé le plus proche
            pid = systemes[s]['parties'][k]['id']
            meme = [cles_lues[t][i] for t in sorted(range(len(cles_lues)), key=lambda t: (abs(t - s), t > s))
                    for i, pa in enumerate(systemes[t]['parties']) if pa['id'] == pid and cles_lues[t][i]]
            if meme and meme[0] in cands:
                cands.insert(0, meme[0])
            if cands:
                c = cands[0]
            else:
                n = 1
                while f'Portée {n}' in portees:
                    n += 1
                c = f'Portée {n}'
                portees[c] = n_p
                cle_col[c] = cles_p
                ordre.insert(max(lo, min(hi, len(ordre))), c)
            ligne[k] = c
            pris.add(c)
    return cles, ordre


def _cles_debut(mesures):
    """Clés en vigueur à la fin de ces mesures, par portée : ('G', 'G8', 'F'…)."""
    der = {}
    for m in mesures:
        for c in m.findall('attributes/clef'):
            oct_ = c.findtext('clef-octave-change')
            der[c.get('number', '1')] = (c.findtext('sign') or '') + ('8' if oct_ and oct_ != '0' else '')
    return tuple(v for _, v in sorted(der.items()))


def _nst(part):
    st = part.find('measure/attributes/staves')
    return int(st.text) if st is not None and (st.text or '').isdigit() else 1


def _pos_fin(m):
    """Position (en divisions) à la fin du contenu d'une mesure MusicXML."""
    pos = 0
    for x in m:
        try:
            d = int(x.findtext('duration') or 0)
        except ValueError:
            d = 0
        if x.tag == 'note' and x.find('chord') is None and x.find('grace') is None:
            pos += d
        elif x.tag == 'backup':
            pos -= d
        elif x.tag == 'forward':
            pos += d
    return pos


def _echelle(m, k):
    """Multiplie par k les durées d'une mesure (notes, retours, avances, décalages des indications)."""
    if k == 1:
        return
    for x in m.iter():
        if x.tag in ('duration', 'offset') and x.text and x.text.strip().lstrip('-').isdigit():
            x.text = str(int(x.text) * k)


def _place(m, portee0, voix0):
    """Mesure d'une partie posée à partir de la portée portee0 (1 = la première) d'une partie à plusieurs portées ;
    ses voix sont décalées de voix0."""
    for n in m.iter('note'):
        st = n.find('staff')
        if st is None:
            st = ET.Element('staff')
            st.text = '1'
            avant = next((i for i, x in enumerate(n) if x.tag in ('beam', 'notations', 'lyric', 'play', 'listen')),
                         len(n))
            n.insert(avant, st)
        st.text = str(int(st.text if (st.text or '').isdigit() else 1) + portee0 - 1)
        v = n.find('voice')
        if v is not None and voix0 and (v.text or '').isdigit():
            v.text = str(int(v.text) + voix0)
    for c in m.iter('clef'):
        c.set('number', str(int(c.get('number', '1')) + portee0 - 1))
    for d in m.iter('direction'):
        st = d.find('staff')
        if st is not None and (st.text or '').isdigit():
            st.text = str(int(st.text) + portee0 - 1)


ORDRE_ATTRIBUTS = ['footnote', 'level', 'divisions', 'key', 'time', 'staves', 'part-symbol', 'instruments', 'clef',
                   'staff-details', 'transpose', 'directive', 'measure-style']


def _attribut(m, el):
    """Pose l'élément el dans le premier <attributes> de la mesure, à sa place ; il remplace celui de même nom (de
    même numéro de portée pour une clé)."""
    a = m.find('attributes')
    if a is None:
        a = ET.Element('attributes')
        m.insert(sum(1 for x in m if x.tag == 'print'), a)
    for x in a.findall(el.tag):
        if el.tag != 'clef' or x.get('number', '1') == el.get('number', '1'):
            a.remove(x)
    rang = ORDRE_ATTRIBUTS.index(el.tag)
    a.insert(sum(1 for x in a if x.tag in ORDRE_ATTRIBUTS and ORDRE_ATTRIBUTS.index(x.tag) <= rang), el)


def regroupe(root, systemes):
    """Range les parties d'Audiveris (root : MusicXML brut, divisions réparées) par pupitre d'après les étiquettes
    des systèmes du livre (systemes_livre) : une partie par colonne, nommée d'après le pupitre, muette dans les
    systèmes où le pupitre n'a pas de portée. Renvoie True si c'est fait, False si les étiquettes ou la
    correspondance avec le livre ne suffisent pas (rien n'est alors changé)."""
    import copy
    from math import gcd
    plist = root.find('part-list')
    parts = {p.get('id'): p for p in root.findall('part')}
    if plist is None or not parts:
        return False
    mesures = {pid: p.findall('measure') for pid, p in parts.items()}
    nm = min(len(x) for x in mesures.values())
    # systèmes du MusicXML (sauts de système ou de page de la première partie) contre systèmes du livre
    p0 = mesures[root.find('part').get('id')]
    debuts = [j for j, m in enumerate(p0[:nm]) if j == 0 or m.find('print[@new-system="yes"]') is not None
              or m.find('print[@new-page="yes"]') is not None]
    # (le livre compte parfois une mesure de plus ou de moins qu'il n'en exporte : seul le nombre de systèmes compte)
    if len(debuts) != len(systemes):
        return False
    # clés de chaque partie au début de chaque système (« G8 » : clé de sol octaviée)
    for sy, j in zip(systemes, debuts):
        for pa in sy['parties']:
            pid = 'P' + pa['id']
            if pid in mesures:
                pa['cles'] = _cles_debut(mesures[pid][:j + 1])
    r = colonnes(systemes)
    if r is None:
        return False
    cles, ordre = r
    sources = {}  # (colonne, système) -> [(id de partie, première portée dans la colonne)]
    nportees = {}
    for s, (sy, ligne) in enumerate(zip(systemes, cles)):
        for pa, c in zip(sy['parties'], ligne):
            pid = 'P' + pa['id']
            if pid not in parts or _nst(parts[pid]) != len(pa['portees']):
                return False
            src = sources.setdefault((c, s), [])
            src.append((pid, 1 + sum(_nst(parts[p]) for p, _ in src)))
            nportees[c] = max(nportees.get(c, 1), sum(_nst(parts[p]) for p, _ in src))
    sys_de = [s for s, (a, b) in enumerate(zip(debuts, debuts[1:] + [nm])) for _ in range(a, b)]
    from .lecture import _attributs_courants

    def courants(pid, j):
        return _attributs_courants(mesures[pid][:j + 1])

    def div(pid, j):
        d = courants(pid, j).get('divisions')
        try:
            return max(1, int(d.text)) if d is not None else 1
        except ValueError:
            return 1

    def cles_source(pid, j, k):
        """Clés en vigueur dans la partie pid à la mesure j, numérotées dans la colonne (première portée k)."""
        der = {}
        for a in mesures[pid][:j + 1]:
            for cl in a.findall('attributes/clef'):
                der[cl.get('number', '1')] = cl
        out = []
        for num, cl in sorted(der.items()):
            cl = copy.deepcopy(cl)
            cl.set('number', str(int(num if num.isdigit() else 1) + k - 1))
            out.append(cl)
        return out

    def en_vigueur(m, pid, j, k):
        cour = courants(pid, j)
        for tag in ('key', 'time'):
            if tag in cour and m.find(f'attributes/{tag}') is None:
                _attribut(m, copy.deepcopy(cour[tag]))
        for cl in cles_source(pid, j, k):
            if not any(x.get('number', '1') == cl.get('number') for x in m.findall('attributes/clef')):
                _attribut(m, cl)

    nouvelles = []
    for c in ordre:
        refs = [(pid, j) for j in range(nm) for pid, _ in sources.get((c, sys_de[j]), [])]
        if not refs:
            continue
        L = 1
        for pid, j in refs:
            d = div(pid, j)
            L = L * d // gcd(L, d)
        n_st = nportees[c]
        np_ = ET.Element('part', id=f'R{len(nouvelles) + 1}')
        prec = None
        for j in range(nm):
            src = sources.get((c, sys_de[j]), [])
            if src:
                morceaux = []
                for pid, k in src:
                    m = copy.deepcopy(mesures[pid][j])
                    for a in m.findall('attributes'):
                        for x in a.findall('divisions') + a.findall('staves'):
                            a.remove(x)
                    _echelle(m, L // div(pid, j))
                    if n_st > 1:
                        _place(m, k, 4 * (k - 1))
                    morceaux.append(m)
                m = morceaux[0]
                for autre in morceaux[1:]:
                    fin = _pos_fin(m)
                    if fin > 0:
                        b = ET.SubElement(m, 'backup')
                        ET.SubElement(b, 'duration').text = str(fin)
                    premiers_attr = True
                    for x in list(autre):
                        if x.tag == 'print':
                            continue
                        if x.tag == 'attributes' and premiers_attr:
                            premiers_attr = False
                            for y in list(x):
                                if y.tag in ORDRE_ATTRIBUTS:
                                    _attribut(m, y)
                            continue
                        m.append(x)
                if tuple(src) != prec:
                    # changement de partie source : armure, chiffrage et clés en vigueur dans la source
                    for pid, k in src:
                        en_vigueur(m, pid, j, k)
                prec = tuple(src)
            else:
                # pupitre absent de ce système : mesure de silence de la durée de la mesure dans les autres parties
                m = ET.Element('measure')
                pr = p0[j].find('print')
                if pr is not None:
                    m.append(copy.deepcopy(pr))
                long_ = max((_pos_fin(mesures[pid][j]) / div(pid, j) for pid in mesures), default=0)
                if long_ <= 0:
                    t = courants(refs[0][0], j).get('time')
                    long_ = 4 * int(t.findtext('beats') or 4) / int(t.findtext('beat-type') or 4) \
                        if t is not None and (t.findtext('beats') or '4').isdigit() else 4
                dur = str(max(1, round(long_ * L)))
                for st in range(1, n_st + 1):
                    if st > 1:
                        b = ET.SubElement(m, 'backup')
                        ET.SubElement(b, 'duration').text = dur
                    n = ET.SubElement(m, 'note')
                    ET.SubElement(n, 'rest', measure='yes')
                    ET.SubElement(n, 'duration').text = dur
                    ET.SubElement(n, 'voice').text = str(1 + 4 * (st - 1))
                    if n_st > 1:
                        ET.SubElement(n, 'staff').text = str(st)
                if prec is None:
                    # début de partie muet : armure, chiffrage et clés de sa première vraie mesure
                    pid, j1 = refs[0]
                    k1 = next(k for p, k in sources[(c, sys_de[j1])] if p == pid)
                    en_vigueur(m, pid, j1, k1)
                prec = ()
            if j == 0:
                d = ET.Element('divisions')
                d.text = str(L)
                _attribut(m, d)
                if n_st > 1:
                    s_ = ET.Element('staves')
                    s_.text = str(n_st)
                    _attribut(m, s_)
            if n_st == 1:
                for cl in m.iter('clef'):
                    cl.attrib.pop('number', None)
            m.set('number', str(j + 1))
            np_.append(m)
        nouvelles.append((c, np_))
    pos_part = list(root).index(root.find('part'))
    pos_sp = list(plist).index(plist.find('score-part'))
    for p in parts.values():
        root.remove(p)
    for sp in plist.findall('score-part'):
        plist.remove(sp)
    for i, (c, np_) in enumerate(nouvelles):
        sp = ET.Element('score-part', id=np_.get('id'))
        ET.SubElement(sp, 'part-name').text = c
        plist.insert(pos_sp + i, sp)
        root.insert(pos_part + i, np_)
    return True
