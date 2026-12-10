"""Parties d'une partition : une messe (Kyrie, Gloria, Sanctus…) ou tout recueil dont les pièces s'enchaînent sur les
mêmes pages. Chaque partie reçoit ses propres pistes.

Une partie commence au début d'un système qui porte, à sa gauche, un titre du lexique liturgique (« Kyrie »,
« Gloire à Dieu », « Agnus Dei »…). Les indices musicaux seuls ne suffisent pas : une barre finale ferme souvent un
refrain, et une même partie change de chiffrage ou de nombre de portées (Gloria à deux chœurs, puis couplets sur
deux portées). Le titre est donc l'indice décisif ; il est cherché selon la source :
- PDF numérique : texte du PDF au-dessus du système, à gauche, en gras ou plus grand que les paroles ;
- scan : textes reconnus par Audiveris (livre .omr), système par système, qui ne sont pas des paroles ;
- MusicXML : texte (<words>) d'une mesure qui commence un système ou suit une double barre.

Le découpage (decoupe) rend, pour chaque partie, une partition au même format que celle de lecture.lire : tout le
reste du moteur (pupitres, paroles, chant, mixage) s'en sert sans rien savoir des parties."""
import json
import difflib
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction as F
from pathlib import Path
from statistics import median

from . import cession

# nom affiché -> débuts de titre reconnus (forme simplifiée, voir _forme)
LEXIQUE = {
    'Kyrie': ('kyrie', 'seigneur prends pitie', 'seigneur ayez pitie', 'preparation penitentielle'),
    'Gloria': ('gloria', 'gloire a dieu'),
    'Credo': ('credo', 'je crois en dieu', 'symbole des apotres', 'profession de foi'),
    'Psaume': ('psaume',),
    'Alléluia': ('alleluia', 'acclamation de l evangile', 'acclamation a l evangile', 'acclamation'),
    'Prière universelle': ('priere universelle',),
    'Offertoire': ('offertoire',),
    'Sanctus': ('sanctus', 'saint le seigneur'),
    'Benedictus': ('benedictus',),
    'Anamnèse': ('anamnese',),
    'Doxologie': ('doxologie', 'grand amen'),
    'Notre Père': ('notre pere', 'pater noster'),
    'Agnus Dei': ('agnus', 'agneau de dieu'),
    'Introït': ('introit',),
    'Graduel': ('graduel',),
    'Communion': ('communion',),
    'Envoi': ('envoi',),
}


def _forme(texte, ocr=False):
    """Minuscules sans accents, lettres et espaces seulement. ocr : les traits verticaux que la reconnaissance de
    caractères confond (i, l, 1, I, |) deviennent tous « l » (« AIIeIUIa » -> « allelula », comme « alleluia »)."""
    t = unicodedata.normalize('NFKD', texte or '')
    t = ''.join(c for c in t if not unicodedata.combining(c)).lower()
    if ocr:
        t = re.sub(r'[il1|!]', 'l', t)
    t = re.sub(r'[^a-z]+', ' ', t)
    return ' '.join(t.split())


def nom_partie(texte, ocr=False):
    """Nom de partie (clé de LEXIQUE) si le texte commence par un titre du lexique, sinon None. Le texte d'un titre
    est court : une ligne de paroles (« Gloria in excelsis Deo, et in terra pax… ») n'en est pas un."""
    f = _forme(texte, ocr)
    mots = f.split()
    if not mots or len(mots) > 6:
        return None
    for nom, debuts in LEXIQUE.items():
        for d in debuts:
            d = _forme(d, ocr)
            n = len(d.split())
            tete = ' '.join(mots[:n])
            if tete == d or (ocr and len(d) >= 6 and difflib.SequenceMatcher(None, tete, d).ratio() >= 0.85):
                return nom
    return None


# --- titres selon la source ------------------------------------------------------------

def _debut_systemes(part):
    """Rang du système -> première mesure écrite (orig) de ce système."""
    out = {}
    for m in part['mesures']:
        if m.get('sys') is not None:
            out[m['sys']] = min(out.get(m['sys'], m['orig']), m['orig'])
    return out


def titres_pdf(chemin, part):
    """PDF numérique : {mesure écrite : nom} des systèmes coiffés d'un titre. Le titre est une ligne de texte entre le
    système précédent de la page (ou le haut de la page) et ce système, en gras ou nettement plus grande que le texte
    courant de la page (les paroles) ; la plus proche du système l'emporte. Elle peut être à gauche, centrée (gravure
    classique) ou en tête de page."""
    import pymupdf
    premiers = {}
    for m in part['mesures']:
        if m.get('sys') is not None and m['sys'] not in premiers and m.get('page'):
            premiers[m['sys']] = m
    out = {}
    lignes_page = {}
    with pymupdf.open(str(chemin)) as doc:
        for sy, m in sorted(premiers.items()):
            cession.cede()
            pg = m['page']
            if pg not in lignes_page:
                lignes, tailles = [], []
                for b in doc[pg - 1].get_text('dict')['blocks']:
                    for li in b.get('lines', []):
                        sp = [s for s in li['spans'] if s['text'].strip()]
                        if not sp:
                            continue
                        tailles += [s['size'] for s in sp]
                        lignes.append({'texte': ' '.join(s['text'].strip() for s in sp), 'bbox': li['bbox'],
                                       'taille': max(s['size'] for s in sp),
                                       'gras': any(s['flags'] & 16 or 'bold' in s['font'].lower() for s in sp)})
                lignes_page[pg] = (lignes, median(tailles) if tailles else 0)
            lignes, courante = lignes_page[pg]
            sp, ytop = m['sp'], m['ytop']
            prec = premiers.get(sy - 1)
            haut = prec['ytop'] + 4 * sp if prec is not None and prec['page'] == pg else -1
            cands = [li for li in lignes
                     if haut <= li['bbox'][1] and li['bbox'][3] <= ytop + sp
                     and (li['gras'] or li['taille'] >= 1.15 * courante)]
            for li in sorted(cands, key=lambda li: -li['bbox'][3]):  # le plus proche du système d'abord
                nom = nom_partie(li['texte'])
                if nom:
                    out[m['orig']] = nom
                    break
    return out


def titres_livre(livre, part):
    """Scan : {mesure écrite : nom} d'après les textes qu'Audiveris a reconnus (livre .omr), système par système.
    Un titre n'est pas une parole et commence à gauche du système, avant la fin de son en-tête (clé, armure).

    Les pages du livre et celles de la partition lue se suivent dans le même ordre. Dans une page, le système du livre
    est placé par son nombre de mesures quand la page a autant de mesures des deux côtés ; sinon par son rang si les
    systèmes sont aussi nombreux (l'arbitre, qui remplace une page par la lecture de homr, perd parfois les sauts de
    système) ; sinon seul le premier système de la page est placé."""
    feuilles_sys = []  # par page du livre : [(nombre de mesures, candidats)]
    with zipfile.ZipFile(livre) as z:
        feuilles = sorted((int(m.group(1)), n) for n in z.namelist()
                          if (m := re.fullmatch(r'sheet#(\d+)/sheet#\d+\.xml', n)))
        for _, nom in feuilles:
            root = ET.fromstring(z.read(nom))
            systemes = []
            feuilles_sys.append(systemes)
            for sy in root.iter('system'):
                portees = list(sy.iter('staff'))
                if not portees:
                    continue
                gauche = min(int(p.get('left')) for p in portees)
                tete = portees[0].find('header')
                fin_tete = int(tete.get('stop')) if tete is not None and tete.get('stop') else gauche + 200
                # les mots ne sont pas dans leur phrase (liens à part dans le livre) : un mot est à la phrase qui
                # contient sa boîte
                mots = [(int(b.get('x')), int(b.get('y')), int(b.get('w')), int(b.get('h')), w.get('value') or '')
                        for w in sy.iter('word') if (b := w.find('bounds')) is not None]
                cands = []
                for se in sy.iter('sentence'):
                    b = se.find('bounds')
                    if se.get('role') == 'Lyrics' or b is None:
                        continue
                    x, y, w, h = (int(b.get(k)) for k in ('x', 'y', 'w', 'h'))
                    if x <= gauche + 0.6 * (fin_tete - gauche):
                        dedans = sorted(m for m in mots if x - 2 <= m[0] and m[0] + m[2] <= x + w + 2
                                        and y - 2 <= m[1] and m[1] + m[3] <= y + h + 2)
                        cands.append((y, ' '.join(m[4] for m in dedans)))
                ps = sy.findall('part')
                n = len(ps[0].findall('.//measure')) if ps else len(sy.findall('.//stack'))
                systemes.append((n, cands))
    # mesures écrites de chaque page, et premières mesures de ses systèmes, dans la partition lue
    par_page, sys_page = {}, {}
    for m in sorted({m['orig']: m for m in part['mesures']}.values(), key=lambda m: m['orig']):
        if m.get('page') is None:
            return {}
        par_page.setdefault(m['page'], []).append(m['orig'])
        sys_page.setdefault(m['page'], {}).setdefault(m.get('sys'), m['orig'])
    pages = sorted(par_page)
    if len(pages) != len(feuilles_sys):
        return {}
    out = {}
    for pg, systemes in zip(pages, feuilles_sys):
        ecr = par_page[pg]
        if sum(n for n, _ in systemes) == len(ecr):
            debuts, k = [], 0
            for n, _ in systemes:
                debuts.append(ecr[k] if k < len(ecr) else None)
                k += n
        elif len(sys_page[pg]) == len(systemes):
            debuts = sorted(sys_page[pg].values())
        else:
            debuts = [ecr[0]] + [None] * (len(systemes) - 1)
        for o, (_, cands) in zip(debuts, systemes):
            if o is None:
                continue
            for _, texte in sorted(cands):
                nom = nom_partie(texte, ocr=True)
                if nom:
                    out[o] = nom
                    break
    return out


def titres_homr(dossier_omr, part, lecteur=None):
    """Scan lu par homr seul (pas de livre .omr) : {mesure écrite : nom} d'après le texte lu par PP-OCR au-dessus de
    chaque système, à gauche (un titre commence avant la fin de l'en-tête), à la place des systèmes donnée par homr
    (homr/pageNNN.positions.json). Placement des systèmes dans la partition lue comme titres_livre (par leur rang
    quand la page en a autant, sinon le premier seul)."""
    import numpy as np
    from PIL import Image
    from . import etiquettes, paroles_homr
    par_page, sys_page = {}, {}
    for m in sorted({m['orig']: m for m in part['mesures']}.values(), key=lambda m: m['orig']):
        if m.get('page') is None:
            return {}
        par_page.setdefault(m['page'], []).append(m['orig'])
        sys_page.setdefault(m['page'], {}).setdefault(m.get('sys'), m['orig'])
    fichiers = sorted(Path(dossier_omr).glob('homr/page*.positions.json'))
    if len(fichiers) != len(par_page):
        return {}
    out = {}
    for pg, f in zip(sorted(par_page), fichiers):
        try:
            pos = json.loads(f.read_text(encoding='utf-8'))
            png = f.with_name(f.name.replace('.positions.json', '.png'))
            encre = np.asarray(Image.open(png).convert('L')) < 128
        except (OSError, ValueError):
            continue
        if pos.get('recadree'):
            continue
        systemes = paroles_homr.systemes(pos)
        debuts = sorted(sys_page[pg].values())
        if len(debuts) != len(systemes):
            debuts = debuts[:1] + [None] * (len(systemes) - 1)
        bas_avant = 0
        for o, sy in zip(debuts, systemes):
            haut, gauche = sy[0][2]['haut'], min(b['gauche'] for _, _, b in sy)
            il = sy[0][2]['interligne']
            y0, y1 = int(max(bas_avant, haut - TITRE_HAUT * il)), int(haut - 0.8 * il)
            bas_avant = max(b['bas'] for _, _, b in sy) + TITRE_SOUS_SYSTEME * il
            if o is None or y1 - y0 < il:
                continue
            boites = [b for b in _lignes_texte(encre, int(max(0, gauche - 3 * il)), y0, encre.shape[1], y1, il)
                      if b[0] <= gauche + TITRE_DEBUT * il]
            for (txt, conf), _ in sorted(zip(etiquettes.lit_boites(encre, boites, lecteur), boites),
                                         key=lambda x: -x[1][3]):  # le plus proche du système d'abord
                nom = nom_partie(txt, ocr=True) if conf >= etiquettes.CONFIANCE_MIN else None
                if nom:
                    out[o] = nom
                    break
    return out


TITRE_HAUT = 8  # interlignes au-dessus du système où chercher son titre
TITRE_SOUS_SYSTEME = 6  # interlignes sous le système précédent (ses paroles) écartés
TITRE_DEBUT = 6  # un titre commence à moins de 6 interlignes du début des portées (avant la fin de l'en-tête)


def _lignes_texte(encre, x0, y0, x1, y1, il):
    """Lignes de texte (x0, y0, x1, y1) dans une zone de l'image : lettres réunies en mots, mots voisins en lignes."""
    import cv2
    import numpy as np
    zone = encre[y0:y1, x0:x1].astype(np.uint8)
    if not zone.any():
        return []
    noyau = np.ones((max(1, int(0.4 * il)), max(1, int(1.5 * il))), np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(zone, noyau), connectivity=8)
    out = []
    for k in range(1, n):
        x, y, w, h, _ = st[k]
        if 0.8 * il <= h <= 4 * il and w >= 1.5 * il:
            out.append((x0 + int(x), y0 + int(y), x0 + int(x + w), y0 + int(y + h)))
    return out


def titres_musicxml(chemin, part):
    """MusicXML : {mesure écrite : nom} d'après les textes (<words>) d'une mesure qui commence un système (ou la
    pièce) ou qui suit une double barre ou une barre finale."""
    from .lecture import _xml_brut
    root = _xml_brut(Path(chemin))
    p = root.find('part')
    if p is None:
        return {}
    debuts = set(_debut_systemes(part).values())
    out, apres_barre = {}, True
    for i, m in enumerate(p.findall('measure')):
        if i in debuts or apres_barre:
            for w in m.iter('words'):
                nom = nom_partie(w.text or '')
                if nom:
                    out[i] = nom
                    break
        apres_barre = any((b.findtext('bar-style') or '') in ('light-heavy', 'light-light')
                          for b in m.findall('barline') if b.get('location', 'right') == 'right')
    return out


def titres(part, source, travail):
    """Titres de parties de la partition lue, selon sa source (voir le haut du module)."""
    travail = Path(travail)
    if (part.get('source') or '').startswith('PDF numérique'):
        return titres_pdf(source, part)
    if part.get('omr'):
        livres = sorted((travail / 'omr').glob('essai*/*.omr'))
        if len(livres) == 1 or (livres and len(list(livres[-1].parent.glob('*.mxl'))) == 1):
            return titres_livre(livres[-1], part)
        if not livres:  # homr seul (site dans le navigateur) : titres lus sur l'image
            return titres_homr(travail / 'omr', part)
        return {}
    for x in (travail / 'export_musescore.musicxml', Path(source)):
        if x.exists() and x.suffix.lower() in ('.musicxml', '.xml', '.mxl'):
            return titres_musicxml(x, part)
    return {}


# --- détection et découpe ----------------------------------------------------------------

def ecrites(part):
    """Mesures écrites, dans l'ordre : [(orig, numéro écrit)]."""
    vus = {}
    for m in part['mesures']:
        vus.setdefault(m['orig'], m['num'])
    return sorted(vus.items())


def _chantees(part, de, a):
    return any(de <= _orig(part, n['mesure']) <= a for p in part['portees'] for n in p['notes'])


def _orig(part, n, _cache={}):
    cle = id(part['mesures'])
    if _cache.get('cle') != cle:
        _cache.clear()
        _cache.update(cle=cle, t={m['n']: m['orig'] for m in part['mesures']})
    return _cache['t'].get(n, -1)


def bornes(part, debuts):
    """[(nom, de, a)] (mesures écrites, bornes comprises) à partir des débuts [(orig, nom)] ; avant le premier
    titre, les mesures forment une partie « Début » si on y chante, sinon elles rejoignent la première partie.
    Deux parties de même nom gardent des noms distincts (« Alléluia (2) »)."""
    ecr = [o for o, _ in ecrites(part)]
    if not ecr:
        return []
    debuts = sorted(debuts)
    if not debuts or debuts[0][0] > ecr[0]:
        if debuts and not _chantees(part, ecr[0], debuts[0][0] - 1):
            debuts[0] = (ecr[0], debuts[0][1])
        else:
            debuts.insert(0, (ecr[0], 'Début'))
    out = []
    for k, (de, nom) in enumerate(debuts):
        a = debuts[k + 1][0] - 1 if k + 1 < len(debuts) else ecr[-1]
        out.append([nom, de, a])
    vus = {}
    for x in out:
        vus[x[0]] = vus.get(x[0], 0) + 1
        if vus[x[0]] > 1:
            x[0] = f'{x[0]} ({vus[x[0]]})'
    return [tuple(x) for x in out]


def detecte(part, titres_lus):
    """Parties trouvées : [{'nom', 'de', 'a'}] (mesures écrites, bornes comprises), ou [] si la partition n'en a
    qu'une. Un titre qui répète le nom de la partie en cours (en-tête de page « Gloria (suite) ») n'en ouvre pas une
    nouvelle."""
    debuts, courant = [], None
    for o, nom in sorted(titres_lus.items()):
        if nom != courant:
            debuts.append((o, nom))
            courant = nom
    if len(debuts) < 2:
        return []
    return [{'nom': nom, 'de': de, 'a': a} for nom, de, a in bornes(part, debuts)]


def decoupe(part, de, a, titre=None):
    """Partition réduite aux mesures écrites de à a (bornes comprises), au même format que lecture.lire : mesures
    renumérotées depuis 1 et temps ramenés à 0, portées muettes dans la partie retirées, tempo en cours repris au
    début. Les numéros écrits (num) et les pages restent ceux de la partition entière."""
    gardees = [m for m in part['mesures'] if de <= m['orig'] <= a]
    if not gardees:
        raise ValueError('Partie vide')
    nouv, decal, t = {}, {}, F(0)
    mesures = []
    for m in gardees:
        nouv[m['n']] = len(mesures) + 1
        decal[m['n']] = t - m['debut']
        mesures.append(dict(m, n=len(mesures) + 1, debut=t))
        t += m['duree']

    def deplace(e):
        return dict(e, t=e['t'] + decal[e['mesure']], mesure=nouv[e['mesure']])
    portees, rang = [], {}
    for j, p in enumerate(part['portees']):
        notes = [deplace(e) for e in p['notes'] if e['mesure'] in nouv]
        if not notes:
            continue
        rang[j] = len(portees)
        portees.append(dict(p, notes=notes, silences=[deplace(e) for e in p['silences'] if e['mesure'] in nouv]))
    # tempos : celui qui joue au début de la partie, puis ceux des mesures gardées
    debut0 = gardees[0]['debut']
    avant = [x for x in part['tempos'] if x['t'] <= debut0]
    # (une rampe commencée avant la partie n'y est pas reprise : son tempo de départ vaut dès le début)
    tempos = ([dict(avant[-1], t=F(0)) if avant[-1]['t'] == debut0 else {'t': F(0), 'qpm': avant[-1]['qpm']}]
              if avant else [])
    for x in part['tempos']:
        m = next((m for m in gardees if m['debut'] <= x['t'] < m['debut'] + m['duree']), None)
        if m is not None and x['t'] > debut0:
            tempos.append(dict(x, t=x['t'] + decal[m['n']]))
    nums = {m['num'] for m in gardees}
    pages = {m.get('page') for m in gardees}
    alertes = []
    for x in part['alertes']:
        if x.get('mesure') is not None and str(x['mesure']) not in nums:
            continue
        if x.get('mesure') is None and x.get('page') is not None and x['page'] not in pages:
            continue
        if x.get('portee') is not None:
            if x['portee'] not in rang:
                continue
            x = dict(x, portee=rang[x['portee']])
        alertes.append(x)
    out = dict(part, mesures=mesures, portees=portees, tempos=tempos, alertes=alertes,
               reprises=any(m['passage'] > 1 for m in mesures))
    for k in ('omr', 'enchaine'):
        out.pop(k, None)
    if titre:
        out['titre'] = titre
    return out


def extrait_musicxml(src, dst, de, a):
    """MusicXML réduit aux mesures écrites de à a (bornes comprises), pour corriger une partie dans l'appli. La
    première mesure gardée reçoit les attributs en vigueur (divisions, armure, chiffrage, clés), qui n'étaient
    peut-être écrits qu'au début de la partition entière."""
    import copy
    from .lecture import _xml_brut
    root = _xml_brut(Path(src))
    ordre = ('divisions', 'key', 'time', 'staves', 'part-symbol', 'instruments', 'clef', 'staff-details',
             'transpose', 'directive', 'measure-style')
    for part in root.findall('part'):
        mesures = part.findall('measure')
        courant = {}  # balise (et numéro de clé) -> élément en vigueur
        for m in mesures[:de]:
            for at in m.findall('attributes'):
                for x in at:
                    courant[(x.tag, x.get('number'))] = x
        for m in mesures:
            part.remove(m)
        gardees = mesures[de:a + 1]
        if gardees and courant:
            premiere = gardees[0]
            at = premiere.find('attributes')
            if at is None:
                at = ET.Element('attributes')
                premiere.insert(next((i for i, x in enumerate(premiere) if x.tag != 'print'), len(premiere)), at)
            deja = {(x.tag, x.get('number')) for x in at}
            for k, x in courant.items():
                if k not in deja:
                    at.append(copy.deepcopy(x))
            at[:] = sorted(at, key=lambda x: ordre.index(x.tag) if x.tag in ordre else len(ordre))
        for m in gardees:
            part.append(m)
    ET.ElementTree(root).write(str(dst), encoding='utf-8', xml_declaration=True)
    return dst
