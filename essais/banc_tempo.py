"""Banc du tempo écrit (chantier N) : le tempo de départ lu est-il celui de la partition, à ±5 % près ?

Vérité : l'indication métronomique écrite au-dessus du premier système de la page 1 du PDF numérique (« ♩ = 90 »,
« h = 48 env. », « (♩. = 65) »), tirée du texte du PDF par un code à part du lecteur : la ligne de texte qui porte
« = nombre », et la figure de note juste avant le signe égal, reconnue par une table (police, caractère) -> durée en
noires. La table vient du réglage, chaque cas vérifié à l'œil sur un rendu de la page ; une figure inconnue (police
jamais vue) ne donne pas de vérité, elle est comptée à part. Les enregistrements de la chorale ne servent pas ici.

Usage (depuis la racine) :
  python -X utf8 essais/banc_tempo.py pdf [eval_vect.json]   lecteur vectoriel : tempos lus par eval_vect.py
  python -X utf8 essais/banc_tempo.py faux [reglage|controle] faux scans du banc des scans (caches d'Audiveris), et
                                                             lecture du métronome sur l'image (moteur/metronome.py)
  python -X utf8 essais/banc_tempo.py vrais                   vrais scans du réglage (OMR en cache du chantier G)
  python -X utf8 essais/banc_tempo.py mots                    table mot -> tempo (Andante, Calme…) contre le métronome
"""
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
from jeux import jeu  # noqa: E402

TOLERANCE = 0.05
DEFAUT = 90.0  # tempo de l'appli quand rien n'est lu (projet.py)

# figures de note des indications métronomiques : (début du nom de police en minuscules, caractère) -> noires
SMUFL = {0xECA2: 4, 0xECA3: 2, 0xECA5: 1, 0xECA7: 0.5, 0xECA9: 0.25}
POINT_SMUFL = 0xECB7
SONATA = ('maestro', 'engravertext', 'opustext', 'opus', 'petrucci', 'jazz', 'sonata')
LETTRES_SONATA = {'w': 4, 'h': 2, 'q': 1, 'e': 0.5, 'x': 0.25}
# encodages propres à une police, vus sur le réglage (rendu vérifié) : la figure est une noire, sauf mention
PARTICULIERS = {('petrucci', 'R'): 1, ('petrucci', 'I'): 2, ('maestro', 'N'): 1, ('timesnewroman', 'J'): 1,
                ('arialmt', 'J'): 1, ('emmentaler', '!'): 1, ('emmentaler', '\x88'): 1, ('emmentaler', 'â'): 1,
                ('melotimes', '¢'): 1, ('tte', '\x01'): 1, ('bravuratext', '\x01'): 1, ('bravuratext', '\x02'): 1,
                ('musicalsymbols', ''): 1, ('pizzicato', 'A'): 1, ('n168', 'h'): 2}
# figure dessinée en traits (pas un caractère), vue sur le réglage
DESSINEES = {}  # à remplir avec ses propres fichiers
# indications entièrement dessinées en contours (aucun texte dans le PDF), vues à l'œil sur le réglage : tempo en
# noires par minute (le contrôle n'est jamais regardé : là, de telles indications manquent à la vérité)
VUES = {}  # à remplir avec ses propres fichiers
MOTIF = re.compile(r'[=≈]\s*(?:c\.|ca\.?|env\.?|circa|~)?\s*(\d{2,3})(?:[.,]\d+)?')
MOTS = re.compile(r"\b(grave|largo|larghetto|lento|lent|lentement|adagio|adagietto|andante|andantino|moderato|"
                  r"modéré|allegretto|allegro|vivace|presto|maestoso|calme|allant|tranquille|tranquillo|"
                  r"modérément|joyeux|joyeusement|recueilli|doucement|paisible|solennel|vif|animé)\b", re.I)


def _police(f):
    # préfixe (ou suffixe) de sous-ensemble : « ABCDEF+Maestro », « Maestro+SVXQCS »
    parts = [x for x in f.split('+') if not re.fullmatch(r'[A-Z]{6}', x)] or [f]
    return parts[0].lower().replace(' ', '').replace('-', '')


def unite(chs):
    """chs : [(caractère, police)] avant le signe égal -> durée de la figure en noires, ou None."""
    chs = [(c, _police(f)) for c, f in chs if c.strip() and c not in '()[]']
    if not chs:
        return None
    pointee = False
    if chs[-1][0] in ('', '.', 'k') and len(chs) > 1:
        pointee, chs = True, chs[:-1]
    c, f = chs[-1]
    u = None
    if ord(c) in SMUFL:
        u = SMUFL[ord(c)]
    elif any(f.startswith(s) for s in SONATA) and c in LETTRES_SONATA:
        u = LETTRES_SONATA[c]
    if u is None:
        for (p, ch), v in PARTICULIERS.items():
            if f.startswith(p) and c == ch:
                u = v
        # Maestro « NÉ » : figure en deux caractères
        if u is None and len(chs) > 1 and c == 'É' and chs[-2][0] == 'N' and f.startswith('maestro'):
            u = 1
        if u is None and c == '\x03' and len(chs) > 1 and chs[-2][0] == 'I' and f.startswith('petrucci'):
            u = 2
    if u is None:
        return None
    return u * (1.5 if pointee else 1)


def verite(f):
    """Tempo de départ écrit d'un PDF numérique : {'qpm', 'texte', 'mots'} ; qpm None si rien d'écrit en chiffres au-dessus
    du premier système ; {'inconnue': texte} si la figure n'est pas dans la table."""
    import pymupdf
    from moteur import pdf_vectoriel as pv
    doc = pymupdf.open(f)
    page = doc[0]
    try:
        staves = pv.find_staves(pv.load_page(page)[2])
    except Exception:  # noqa: BLE001
        staves = []
    haut = min((s.top for s in staves), default=page.rect.height * 0.4)
    lignes = []
    for b in page.get_text('rawdict')['blocks']:
        for ln in b.get('lines', []):
            chs = [(c['c'], sp['font']) for sp in ln['spans'] for c in sp['chars']]
            lignes.append((ln['bbox'], chs, ''.join(c for c, _ in chs), [c for sp in ln['spans'] for c in sp['chars']]))
    mots = sorted({m.group(1).lower() for bb, _, s, _ in lignes if bb[3] <= haut + 2 for m in MOTS.finditer(s)})
    cands = []
    for bb, chs, s, brut in lignes:
        if bb[3] > haut + 2:
            continue
        m = MOTIF.search(s)
        if not m or re.search(r'\d\s*Hz|la\d?\s*=|a\s*=\s*4[34]\d', s, re.I):
            continue
        cands.append((bb, m, chs, s, brut))
    vue = next((q for k, q in VUES.items() if k in unicodedata.normalize('NFC', f) and jeu(f) == 'reglage'), None)
    if vue:
        return {'qpm': vue, 'unite': None, 'texte': 'vu (contours)', 'mots': mots}
    if not cands:
        return {'qpm': None, 'mots': mots}
    # indications visibles seulement (un tempo caché dans le fichier, texte blanc ou invisible, ne se voit pas sur
    # la partition) : le signe égal doit être tracé en couleur sombre
    visibles = [c[2] for t in page.get_texttrace() if t['type'] != 3 and t['opacity'] > 0
                and min(t['color'] or (0,)) < 0.8 for c in t['chars'] if c[0] in (0x3D, 0x2248)]
    vis = []
    for c in cands:
        o = c[4][c[1].start()]['origin']
        if any(abs(o[0] - x) < 0.5 and abs(o[1] - y) < 0.5 for x, y in visibles):
            vis.append(c)
    if not vis:
        return {'qpm': None, 'mots': mots, 'cache': True}
    bb, m, chs, s, _ = min(vis, key=lambda c: c[0][1])
    u = unite(chs[:m.start()])
    if u is None:
        u = next((v for k, v in DESSINEES.items() if k in f), None)
    if u is None:
        return {'inconnue': s.strip()[:40], 'mots': mots}
    return {'qpm': float(m.group(1)) * u, 'unite': u, 'texte': s.strip()[:40], 'mots': mots}


def _t(x):
    from fractions import Fraction
    return Fraction(str(x))


def juste(lu, vrai):
    return abs(lu / vrai - 1) <= TOLERANCE


def bilan(lignes, titre):
    for j in ('reglage', 'controle'):
        l = [x for x in lignes if x['jeu'] == j]
        ecrits = [x for x in l if x.get('vrai')]
        lus = [x for x in ecrits if x['lu_ecrit']]
        justes = [x for x in ecrits if juste(x['lu'], x['vrai'])]
        print(f'{titre} {j:9s} : {len(l):3d} partitions, tempo écrit {len(ecrits):3d} (figure inconnue '
              f'{sum(1 for x in l if x.get("inconnue"))}), lu {len(lus):3d}, juste à ±5 % {len(justes):3d} '
              f'({len(justes) / max(1, len(ecrits)):.1%}) ; lus sans écrit {sum(1 for x in l if not x.get("vrai") and x["lu_ecrit"])}')


def _verite_sure(f):
    try:
        return verite(f)
    except Exception as e:  # noqa: BLE001
        return {'qpm': None, 'erreur': str(e)}


def verites(fichiers):
    """Vérités de plusieurs PDF, sur tous les cœurs, gardées dans essais/banc_tempo_verite.json (le texte des PDF
    ne change pas ; effacer le fichier après une modification de la table)."""
    import os
    from concurrent.futures import ProcessPoolExecutor
    cache = ICI / 'banc_tempo_verite.json'
    connu = json.load(open(cache, encoding='utf-8')) if cache.exists() else {}
    manque = [f for f in fichiers if f not in connu]
    if manque:
        with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
            connu.update(zip(manque, ex.map(_verite_sure, manque, chunksize=4)))
        json.dump(connu, open(cache, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    return connu


def pdf(chemin='essais/eval_vect.json', voir=False, ancien=False):
    """ancien : tempo de départ comme l'appli avant le chantier N (tempo écrit au temps 0, sinon 90)."""
    from moteur import metronome
    res = json.load(open(chemin, encoding='utf-8'))
    vs = verites([x['f'] for x in res])
    lignes = []
    for x in res:
        v = vs[x['f']]
        tempos = [{'t': _t(t), 'qpm': q} for t, q in x.get('tempos', [])]
        if ancien:
            t0 = [t['qpm'] for t in tempos if t['t'] == 0]
            lu = t0[0] if t0 else DEFAUT
        else:
            t0 = tempos
            lu = metronome.depart(tempos)  # ce que chante l'appli (projet.py)
        lignes.append({'f': x['f'], 'jeu': x['jeu'], 'genre': x['genre'], 'vrai': v.get('qpm'), 'inconnue': v.get('inconnue'),
                       'lu': lu, 'lu_ecrit': bool(t0), 'texte': v.get('texte'), 'mots': v.get('mots'),
                       'fiab': x.get('fiab')})
    bilan(lignes, 'PDF numériques')
    if voir:  # réglage seulement : on ne regarde jamais un fichier du contrôle un par un
        for x in lignes:
            if x['jeu'] == 'reglage' and (x.get('inconnue') or (x['vrai'] and not juste(x['lu'], x['vrai']))):
                print(f"  {x['genre']:26s} vrai {x['vrai']} lu {x['lu']}{'' if x['lu_ecrit'] else ' (défaut)'} "
                      f"« {x['texte'] or x['inconnue']} » {Path(x['f']).name}")
    return lignes


def _faux_un(x):
    """Une page 1 de faux scan : (tempo lu par Audiveris, tempo lu sur l'image) en noires par minute (None : rien)."""
    import cv2
    import numpy as np
    from moteur import lecture, metronome, nettoyage
    d = Path(x['dossier'])
    aud = None
    xml = d / 'audiveris' / 'omr' / 'lu.musicxml'
    if xml.exists():
        try:
            part = lecture.lire_musicxml(xml, 'omr', reprises=False)
            ecrits = [t for t in part['tempos'] if not t.get('deduit')]
            aud = {'t0': next((float(t['qpm']) for t in ecrits if t['t'] == 0), None),
                   'depart': metronome.depart(part['tempos']) if ecrits else None}
        except Exception as e:  # noqa: BLE001
            aud = {'erreur': str(e)}
    img, lus = None, []
    png = d / 'scan.png'
    if png.exists():
        gris = cv2.imdecode(np.fromfile(str(png), np.uint8), cv2.IMREAD_GRAYSCALE)
        bw, _ = nettoyage.nettoie(gris)  # comme l'appli : la page nettoyée (lecture.omr, page001.png)
        lus = metronome.lit_image(bw)
        img = lus[0]['qpm'] if lus else None
    appli = None
    if xml.exists():  # ce que chante l'appli : lecture._tempo_scan
        part = lecture.lire_musicxml(xml, 'omr', reprises=False)
        metronome.corrige_scan(part, lus=lus)
        if any(not t.get('deduit') for t in part['tempos']):
            appli = metronome.depart(part['tempos'])
    return {'audiveris': aud, 'image': img, 'appli': appli}


def faux(jeu_=None):
    """Faux scans du banc des scans (page 1 seulement : l'indication de départ y est) : Audiveris seul, la lecture
    sur l'image (moteur/metronome.lit_image), et ce que chante l'appli (Audiveris, sinon l'image)."""
    import os
    from concurrent.futures import ProcessPoolExecutor
    lots = []
    for nom, travail, j in (('banc_scans.json', 'banc_scans_travail', 'reglage'),
                            ('banc_scans_controle.json', 'banc_scans_controle_travail', 'controle')):
        if jeu_ and j != jeu_:
            continue
        for x in json.load(open(ICI / nom, encoding='utf-8')):
            for pg in x['pages']:
                xml = (pg['lecteurs'].get('audiveris') or {}).get('xml') or ''
                parts = Path(xml.replace(chr(92), '/')).parts
                if pg['page'] != 1 or travail not in parts:
                    continue
                k = parts.index(travail)
                lots.append({'f': x['f'], 'jeu': j, 'dpi': pg.get('dpi'),
                             'dossier': str(ICI / travail / parts[k + 1] / parts[k + 2])})
    vs = verites(sorted({x['f'] for x in lots}))
    os.environ.setdefault('CHORUS_ORT_FILS', '1')
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        lus = list(ex.map(_faux_un, lots, chunksize=1))
    lignes = {'avant': [], 'audiveris': [], 'image': [], 'appli': []}
    for x, r in zip(lots, lus):
        v = vs[x['f']].get('qpm')
        a = r['audiveris'] or {}
        base = {'f': x['f'], 'jeu': x['jeu'], 'vrai': v, 'dpi': x['dpi']}
        lignes['avant'].append(dict(base, lu=a.get('t0') or DEFAUT, lu_ecrit=a.get('t0') is not None))
        lignes['audiveris'].append(dict(base, lu=a.get('depart') or DEFAUT, lu_ecrit=a.get('depart') is not None))
        lignes['image'].append(dict(base, lu=r['image'] or DEFAUT, lu_ecrit=r['image'] is not None))
        lignes['appli'].append(dict(base, lu=r['appli'] or DEFAUT, lu_ecrit=r['appli'] is not None))
    for k, l in lignes.items():
        bilan(l, f'faux scans, {k:9s}')
    for x, r in zip(lots, lus):
        v = vs[x['f']].get('qpm')
        if x['jeu'] == 'reglage' and (v or r['appli']) and not (v and r['appli'] and juste(r['appli'], v)):
            print(f"  vrai {vs[x['f']].get('qpm')} audiveris {r['audiveris']} image {r['image']} {x['dpi']} dpi "
                  f"{Path(x['f']).name}")
    return lignes


# vrais scans du réglage (OMR en cache du chantier G, livraisons/G/omr) : vérité vue à l'œil sur la page 1, ou tirée
# du PDF numérique jumeau (même arrangement, banc_vrais_scans.JUMEAUX). Un scan du contrôle n'a pas de
# vérité : on ne le regarde pas.
VRAIS = []  # à remplir avec ses propres fichiers


def _vrai_un(x):
    import cv2
    import numpy as np
    import pymupdf
    from moteur import lecture, metronome, nettoyage
    with pymupdf.open(x['scan']) as doc:
        gris = nettoyage.rend_page(doc[0])
    bw, _ = nettoyage.nettoie(gris)
    lus = metronome.lit_image(bw)
    aud = appli = None
    mxl = Path(x['cache']) / 'essai0' / 'partition.mxl'
    if mxl.exists():
        part = lecture.lire_musicxml(mxl, 'omr', reprises=False)
        ecrits = [t for t in part['tempos'] if not t.get('deduit')]
        aud = metronome.depart(part['tempos']) if ecrits else None
        metronome.corrige_scan(part, lus=lus)
        if any(not t.get('deduit') for t in part['tempos']):
            appli = metronome.depart(part['tempos'])
    return {'image': lus[0]['qpm'] if lus else None, 'audiveris': aud, 'appli': appli}


def vrais():
    import os
    from concurrent.futures import ProcessPoolExecutor
    sys.path.insert(0, str(ICI))
    from banc_vrais_scans import BASE, JUMEAUX, RACINE
    lots = [{'nom': n, 'scan': str(RACINE / f), 'vrai': v} for n, f, v in VRAIS]
    for nom, scan, vect in JUMEAUX:
        if jeu(f'{BASE}/{scan}') == 'reglage' and nom not in {n for n, _, _ in VRAIS}:
            lots.append({'nom': nom, 'scan': str(RACINE / BASE / scan), 'vect': f'{BASE}/{vect}'})
    vs = verites([x['vect'] for x in lots if 'vect' in x])
    for x in lots:
        if 'vect' in x:
            x['vrai'] = vs[x['vect']].get('qpm')
        x['cache'] = str(RACINE / 'livraisons' / 'G' / 'omr' / x['nom'])
    os.environ.setdefault('CHORUS_ORT_FILS', '1')
    with ProcessPoolExecutor(min(len(lots), max(1, (os.cpu_count() or 2) - 1))) as ex:
        lus = list(ex.map(_vrai_un, lots))
    for k in ('audiveris', 'image', 'appli'):
        bilan([{'jeu': 'reglage', 'vrai': x['vrai'], 'lu': r[k] or DEFAUT, 'lu_ecrit': r[k] is not None}
               for x, r in zip(lots, lus)], f'vrais scans, {k:9s}')
    for x, r in zip(lots, lus):
        print(f"  {x['nom']:14s} vrai {x['vrai']} {r}")


def mots():
    """Table mot -> tempo (metronome.tempo_mots), jugée sur les PDF qui portent à la fois un mot de tempo et un
    métronome au-dessus du premier système : écart au métronome écrit, contre le tempo par défaut (90)."""
    import statistics
    from moteur import metronome
    inv = json.load(open(ICI / 'inventaire.json', encoding='utf-8'))
    vs = verites([x['f'] for x in inv if x['genre'].startswith('vectoriel')])
    for j in ('reglage', 'controle'):
        l = [x for f, x in vs.items() if jeu(f) == j and x.get('qpm') and x.get('mots')]
        em = [abs(metronome.tempo_mots(' '.join(x['mots'])) / x['qpm'] - 1) for x in l]
        ed = [abs(DEFAUT / x['qpm'] - 1) for x in l]
        print(f'mots {j:9s} : {len(l)} partitions ; écart médian au métronome : mots {statistics.median(em):.0%} '
              f'(à ±15 % : {sum(e <= 0.15 for e in em)}), défaut 90 {statistics.median(ed):.0%} '
              f'(à ±15 % : {sum(e <= 0.15 for e in ed)}) ; mots sans métronome : '
              f'{sum(1 for f, x in vs.items() if jeu(f) == j and x.get("mots") and not x.get("qpm"))}')


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'pdf'
    opts = [a for a in sys.argv[2:] if a.startswith('--')]
    args = [a for a in sys.argv[2:] if not a.startswith('--')]
    if mode == 'pdf':
        pdf(*args, voir='--voir' in opts, ancien='--ancien' in opts)
    elif mode == 'faux':
        faux(*args)
    elif mode == 'mots':
        mots()
    elif mode == 'vrais':
        vrais()
