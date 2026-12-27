"""Banc du repérage des mesures douteuses (moteur/doute.py, chantier T) sur les faux scans, dont on connaît la vérité.

Deux temps :

1. « prepare » (lent, une fois, ~8 min pour le réglage et ~5 min pour le contrôle sur le portable) : pour chaque page
   du banc de faux scans, la greffe de l'arbitre est refaite comme dans l'appli (lecture._seconde_lecture, deux
   lecteurs, comme rejoue_fusion.py) dans un dossier « omr » semblable à celui d'un projet (lu.musicxml d'Audiveris,
   homr/page001.musicxml, arbitre.json, fusion.musicxml) ; la vérité de la page (lecteur vectoriel) est écrite à côté
   (verite.json). Tout va dans livraisons/T/pages/<jeu>/ (hors git).
2. « mesure » (rapide, ~1 min) : pour chaque page, l'indice de doute de chaque mesure de chaque portée (doute.py, la
   même fonction que l'appli, sur la partition retenue) est comparé à la vérité : une mesure d'une portée est
   « fausse » si une de ses notes n'est pas dans la vérité (hauteur), a une autre durée ou une autre place dans la
   mesure, ou si une note de la vérité y manque. On donne, selon le seuil, la part des mesures fausses signalées
   (rappel) et la part des mesures signalées vraiment fausses (précision), et la part des mesures à relire.
   « --regle » réapprend les poids de doute.POIDS sur le réglage (régression logistique) et les affiche ; on les
   recopie dans doute.py à la main. Jamais sur le contrôle.

Variante « homr seul » (chantier 07, scans sur le site, sans Audiveris) : --homr. La page est relue comme
lecture._homr_seul (lecture de homr en cache mise en partition, arbitre sur la trame de homr), dans
livraisons/T/pages/<jeu>-homr/ ; la vérité est la même.

Usage : python -X utf8 essais/banc_doute.py prepare [controle] [-j=4] [--homr]
        python -X utf8 essais/banc_doute.py mesure [controle] [--regle] [--sortie=f.json] [--detail]
        python -X utf8 essais/banc_doute.py tout [--sortie=f.json]   (les trois, pour apres_fusion.py)
        python -X utf8 essais/banc_doute.py notes [controle] [--homr] [--regle]   (la note entourée dans la mesure)
        python -X utf8 essais/banc_doute.py vrais    (parties d'un projet, corrigées à la main)
"""
import json
import os
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, os.environ.get('CHORUS_APPLI') or str(RACINE / 'appli'))  # apres_fusion.py --appli=…
from moteur import arbitre, lecture  # noqa: E402

try:
    from moteur import doute
except ImportError:  # « prepare » n'en a pas besoin
    doute = None

import banc_scans as B  # noqa: E402  (après le moteur : CHORUS_APPLI garde le sien)

# pages greffées par le homr de l'appli : à part pour le code principal de homr (617, chantier 07r)
CACHE = RACINE / 'livraisons' / 'T' / ('pages-617' if getattr(lecture, 'HOMR_617', False) else 'pages')
BANCS = {'reglage': ICI / 'banc_scans.json', 'controle': ICI / 'banc_scans_controle.json'}


# --- 1. préparation ----------------------------------------------------------------------------------------------

def _verite(ref, mesures):
    """Notes de la vérité sur les mesures de la page : par portée, [hauteur, rang de la mesure, place, durée]."""
    rangs = {n: k for k, n in enumerate(sorted(mesures))}
    debut = {m['n']: F(m['debut']) for m in ref['mesures']}
    out = []
    for p in ref['portees']:
        ns = [n for n in p['notes'] if n.get('passage', 1) == 1 and n['mesure'] in rangs]
        out.append({'nom': p['nom'], 'notes': sorted([n['pitch'], rangs[n['mesure']], str(F(n['t']) - debut[n['mesure']]),
                                                      str(F(n['dur']))] for n in ns)})
    return {'mesures': len(rangs), 'portees': out}


def _livre(lec, d):
    """Le livre .omr d'Audiveris (confiance des têtes de notes, place des mesures sur la page), comme dans un projet."""
    if list((d / 'omr').glob('essai*/*.omr')):
        return
    livres = sorted((RACINE / lec['audiveris']['xml']).parent.glob('essai*/*.omr'))
    if livres:
        (d / 'omr' / 'essai0').mkdir(parents=True, exist_ok=True)
        shutil.copy(livres[-1], d / 'omr' / 'essai0' / livres[-1].name)


def prepare_chant(args):
    from moteur import vectoriel
    rang, r, jeu = args
    lecture.HOMR2 = []
    lecture._homr = lambda png, programme=None: png.with_suffix('.musicxml') if png.with_suffix('.musicxml').exists() else None
    ref, faites = None, 0
    for p in r['pages']:
        lec = p['lecteurs']
        xh = B.xml_homr(lec)
        if 'xml' not in lec.get('audiveris', {}) or not xh:
            continue
        d = CACHE / jeu / f'{rang:03d}' / f"p{p['page']}"
        if (d / 'verite.json').exists():
            _livre(lec, d)
            faites += 1
            continue
        ref = ref or vectoriel.lire_modele(r['f'])
        shutil.rmtree(d, ignore_errors=True)
        out = d / 'omr'
        (out / 'homr').mkdir(parents=True)
        shutil.copy(RACINE / lec['audiveris']['xml'], out / 'lu.musicxml')
        shutil.copy(RACINE / xh, out / 'homr' / 'page001.musicxml')
        try:
            x = lecture._seconde_lecture(out / 'lu.musicxml', [1], out, None)
        except Exception as e:  # noqa: BLE001
            print(r['f'], p['page'], e, flush=True)
            continue
        if Path(x).name != 'fusion.musicxml':
            shutil.copy(x, out / 'fusion.musicxml')
        _livre(lec, d)
        (d / 'verite.json').write_text(json.dumps(dict(_verite(ref, set(p['mesures'])), f=r['f'], page=p['page'],
                                                       dpi=p['dpi']), ensure_ascii=False), encoding='utf-8')
        faites += 1
    return faites


def prepare_chant_homr(args):
    """Variante homr seul : chaque page relue comme lecture._homr_seul (sans paroles ni noms : la vérité n'en a pas
    besoin), à partir de la lecture de homr en cache."""
    from moteur import vectoriel
    rang, r, jeu = args
    lecture.HOMR2 = []
    lecture._paroles_page = lambda *a, **k: None
    lecture._noms_page = lambda *a, **k: {}
    ref, faites = None, 0
    for p in r['pages']:
        lec = p['lecteurs']
        xh = B.xml_homr(lec)
        if not xh:
            continue
        d = CACHE / f'{jeu}-homr' / f'{rang:03d}' / f"p{p['page']}"
        if (d / 'verite.json').exists():
            faites += 1
            continue
        ref = ref or vectoriel.lire_modele(r['f'])
        shutil.rmtree(d, ignore_errors=True)
        out = d / 'omr'
        (out / 'homr').mkdir(parents=True)
        x = out / 'homr' / 'page001.musicxml'
        shutil.copy(RACINE / xh, x)
        lecture._homr = lambda png, programme=None, x=x: x
        try:
            lecture._homr_seul(out, 1)
        except Exception as e:  # noqa: BLE001
            print(r['f'], p['page'], e, flush=True)
            continue
        (d / 'verite.json').write_text(json.dumps(dict(_verite(ref, set(p['mesures'])), f=r['f'], page=p['page'],
                                                       dpi=p['dpi']), ensure_ascii=False), encoding='utf-8')
        faites += 1
    return faites


def prepare(jeu, j, homr=False):
    R = json.load(open(BANCS[jeu], encoding='utf-8'))
    t = time.time()
    with ProcessPoolExecutor(j) as ex:
        n = sum(ex.map(prepare_chant_homr if homr else prepare_chant, [(k, r, jeu) for k, r in enumerate(R)]))
    nom = f'{jeu}-homr' if homr else jeu
    print(f'{nom} : {n} pages prêtes dans {CACHE / nom} ({time.time() - t:.0f} s)')


# --- 2. mesure ---------------------------------------------------------------------------------------------------

def _seq(notes):
    """Notes triées (rang de mesure, place, hauteur)."""
    return sorted(notes, key=lambda n: (n[1], n[2], n[0]))


def etiquettes(lu, verite, detail=None):
    """{(portée lue, rang de mesure): nombre de notes fausses (en trop, de travers, ou manquantes)} pour chaque mesure
    de chaque portée lue de la page (0 = juste). lu = doute.lit(...) de la partition retenue. detail (liste) reçoit chaque
    faute : (sorte, portée lue, mesure, place, hauteur), sorte = trop, duree, place (seulement décalée) ou manque."""
    fin = detail is not None  # la note exacte compte : notes répétées départagées par leur place
    detail = [] if detail is None else detail
    lues = []
    for k, p in enumerate(lu['portees']):
        ns = [(n['pitch'], mi, n['t'], n['dur']) for mi, m in enumerate(p['mesures']) for n in m['notes']
              if n['pitch'] is not None and not n['lie_stop']]
        lues.append(_seq(ns))
    vraies_toutes = [_seq([(a, b, F(c), F(d)) for a, b, c, d in v['notes']]) for v in verite['portees']]
    vraies = [(k, v) for k, v in enumerate(vraies_toutes) if v]
    meme_grille = len(lu['mesures']) == verite['mesures']
    # portées appariées dans l'ordre : une à une quand il y en a autant (Audiveris garde l'ordre des portées ; deux
    # portées voisines se ressemblent trop, voix et piano qui les double, pour les apparier par leurs notes), sinon
    # par l'appariement ordonné de l'arbitre
    if len(lues) == len(verite['portees']):
        vers = {j: j for j, x in enumerate(lues) if x and vraies_toutes[j]}
    else:
        def modele(seqs):
            return {'portees': [{'notes': [{'pitch': n[0], 't': n[1] * 64 + n[2]} for n in s]} for s in seqs]}
        vers = {j: k for k, j in arbitre.apparie(modele(vraies_toutes), modele(lues))
                if j is not None and k is not None}
    faux = Counter()
    for j, p in enumerate(lu['portees']):
        for mi in range(len(p['mesures'])):
            faux[(j, mi)] += 0
    for j, x in enumerate(lues):
        if x and j not in vers:  # portée lue qui ne ressemble à aucune portée de la vérité : tout est en trop
            for n in x:
                faux[(j, n[1])] += 1
                detail.append(('trop', j, n[1], n[2], n[0]))
    for k, v in vraies:
        js = [j for j in vers if vers[j] == k]
        if not js:
            continue  # portée de la vérité perdue entière : aucune mesure lue à qui l'attribuer
        x = _seq([n + (j,) for j in js for n in lues[j]])
        if meme_grille:
            # même grille : mesure par mesure (aligner toute la portée d'un coup associe parfois une note à sa jumelle de
            # même hauteur dans une autre mesure)
            a = [None] * len(v)
            for mi in {n[1] for n in v}:
                iv = [i for i, n in enumerate(v) if n[1] == mi]
                ix = [i for i, n in enumerate(x) if n[1] == mi]
                lien = doute.aligne_places([(v[i][0], v[i][2]) for i in iv], [(x[i][0], x[i][2]) for i in ix]) if fin \
                    else arbitre.aligne([v[i][0] for i in iv], [x[i][0] for i in ix])
                for i, j in zip(iv, lien):
                    a[i] = ix[j] if j is not None else None
        else:
            a = arbitre.aligne([n[0] for n in v], [n[0] for n in x])
        utilisees = set()
        # (portée lue, mesure) de chaque note de la vérité retrouvée : une note perdue est comptée dans la mesure lue
        # de même rang (même grille) ou dans celle de la note retrouvée la plus proche
        places = [(x[a[i]][4], x[a[i]][1]) if a[i] is not None else None for i in range(len(v))]
        for i, n in enumerate(v):
            if a[i] is None:
                q = next((q for q in places[i::-1] + places[i:] if q is not None), (js[0], n[1]))
                faux[(q[0], n[1]) if meme_grille else q] += 1
                detail.append(('manque', q[0], n[1] if meme_grille else q[1], n[2], n[0]))
                continue
            y = x[a[i]]
            utilisees.add(a[i])
            if y[3] != n[3] or (meme_grille and (y[1] != n[1] or y[2] != n[2])):
                faux[(y[4], y[1])] += 1
                detail.append(('duree' if y[3] != n[3] else 'place', y[4], y[1], y[2], y[0]))
        for i, y in enumerate(x):
            if i not in utilisees:
                faux[(y[4], y[1])] += 1
                detail.append(('trop', y[4], y[1], y[2], y[0]))
    return faux


def une_page(d):
    """[(indice, fausses notes, signaux)] de chaque mesure de chaque portée d'une page en cache."""
    verite = json.loads((d / 'verite.json').read_text(encoding='utf-8'))
    E = doute.Contexte.depuis_omr(d / 'omr')
    lu = doute.lit(E.racine)
    faux = etiquettes(lu, verite)
    out = []
    nm = len(lu['mesures'])
    for u in doute.signaux(lu, E):
        c = lu['portees'][u['portee']]['mesures'][u['mesure']]
        # repérage d'avant (Edition.suspectes, mesures orange) : une voix ne fait pas la durée du chiffrage
        ancien = any(f != c['attendu'] and not (u['mesure'] in (0, nm - 1) and f < c['attendu'])
                     for f in c['fins'].values())
        out.append((u['portee'], u['mesure'], faux.get((u['portee'], u['mesure']), 0), u['signaux'], ancien))
    return str(d), verite['f'], out


# --- la note douteuse dans la mesure ------------------------------------------------------------------------------

def une_page_notes(d):
    """[(mesure fausse, [(signaux, note fausse)])] de chaque mesure de portée montrée par l'appli dans une page."""
    verite = json.loads((d / 'verite.json').read_text(encoding='utf-8'))
    E = doute.Contexte.depuis_omr(d / 'omr')
    lu = doute.lit(E.racine)
    fautes = {}
    detail = []
    faux = etiquettes(lu, verite, detail)
    for x in detail:
        fautes.setdefault((x[1], x[2]), []).append(x)
    montrees = {(u['portee'], u['mesure']) for u in doute.signaux(lu, E)
                if doute.indice(u['signaux'], doute.poids_de(E)) >= doute.seuil_de(E)}
    out = []
    for cle, couples in doute.signaux_notes(lu, E, montrees).items():
        els = [n for n, _ in couples]
        fs = fautes.get(cle, [])
        # une note seulement décalée est la suite d'une autre faute : elle ne compte que s'il n'y en a pas d'autre
        fs = [f for f in fs if f[0] != 'place'] or fs
        ids = set()
        for sorte, _, _, t, h in fs:
            if sorte == 'manque':
                ids.add(doute.couvre(els, t))
            else:
                ids.update(i for i, n in enumerate(els) if n['pitch'] == h and n['t'] == t)
        out.append((bool(faux.get(cle)), [(n, s, i in ids) for i, (n, s) in enumerate(couples)]))
    return out


def notes(jeu, opts):
    """Dans les mesures montrées et vraiment fausses : l'appli entoure-t-elle une note fausse ? Comparé à la première note
    de la mesure (l'ancien anneau rouge). --regle : poids réappris (réglage seulement)."""
    with ProcessPoolExecutor(int(opts.get('j', 4))) as ex:
        mes = [m for l in ex.map(une_page_notes, pages(jeu)) for m in l]
    homr = jeu.endswith('-homr')
    poids = doute.POIDS_NOTES_HOMR if homr else doute.POIDS_NOTES
    if opts.get('regle'):
        if not jeu.startswith('reglage'):
            sys.exit('On ne règle que sur le réglage.')
        poids = regle([(0, 0, x, s) for f, m in mes if f for _, s, x in m], doute.SIGNAUX_NOTES)
        print('POIDS_NOTES =', json.dumps(poids, ensure_ascii=False))
    fausses = [m for f, m in mes if f and any(x for _, _, x in m)]
    # « localisées » : au plus la moitié des notes de la mesure sont fausses, les seules où le choix de la note compte
    r = {'jeu': jeu, 'montrees': len(mes), 'toutes': _bilan_notes(fausses, poids),
         'localisees': _bilan_notes([m for m in fausses if 2 * sum(x for _, _, x in m) <= len(m)], poids)}
    for nom in ('toutes', 'localisees'):
        x = r[nom]
        print(f"{jeu}, mesures fausses {nom} : {x['mesures']} sur {len(mes)} montrées ; une note fausse entourée dans "
              f"{x['touche']:.1%} (première note de la mesure : {x['premiere']:.1%}) ; {x['par_mesure']:.2f} notes "
              f"entourées par mesure, {x['precision']:.1%} fausses (au hasard {x['hasard']:.1%})")
    return r


def _bilan_notes(fausses, poids):
    touche = premiere = entourees = bonnes = hasard = 0
    for m in fausses:
        vrai = {id(n) for n, _, x in m if x}
        ch = doute.choisit_notes([(n, s) for n, s, _ in m], poids)
        touche += any(id(n) in vrai for n in ch)
        entourees += len(ch)
        bonnes += sum(id(n) in vrai for n in ch)
        un = next((n for n, _, _ in m if n['pitch'] is not None), m[0][0])
        premiere += id(un) in vrai
        hasard += len(vrai) / len(m)
    n = max(1, len(fausses))
    return {'mesures': len(fausses), 'touche': touche / n, 'premiere': premiere / n, 'hasard': hasard / n,
            'precision': bonnes / max(1, entourees), 'par_mesure': entourees / n}


def pages(jeu):
    return sorted(p.parent for p in (CACHE / jeu).glob('*/p*/verite.json'))


# --- vrais scans : parties d'un projet, corrigées à la main par l'utilisateur (réglage) -------------
# (projet de l'appli, partie) : la lecture du scan (lu.musicxml, extrait de la partition entière) et la version
# corrigée (corrige.musicxml). Seules les parties dont la version corrigée a autant de mesures que la lecture (sans
# reprises recopiées) donnent une vérité mesure par mesure : Gloria et Alléluia.
VRAIS = []  # à remplir avec ses propres fichiers


def une_partie_vraie(projet, k):
    import xml.etree.ElementTree as ET
    racine = RACINE / 'appli' / 'projets'
    d = racine / f'{projet}-p{k}'
    etat = json.loads((d / 'etat.json').read_text(encoding='utf-8'))
    lu_r = ET.parse(d / 'lu.musicxml').getroot()
    lu = doute.lit(lu_r)
    vrai = doute.lit(ET.parse(d / 'corrige.musicxml').getroot())
    if len(vrai['mesures']) != len(lu['mesures']):
        return []
    # chaque portée de la version corrigée va à la portée lue qui en retrouve le plus de notes (sopranes et altis
    # corrigés sur deux portées, lus ensemble sur une) ; elles sont réunies portée lue par portée lue
    def notes(p):
        return _seq([(n['pitch'], mi, n['t'], n['dur']) for mi, m in enumerate(p['mesures']) for n in m['notes']
                     if n['pitch'] is not None and not n['lie_stop']])
    lues = [notes(p) for p in lu['portees']]
    reunies = [set() for _ in lues]
    for p in vrai['portees']:
        v = notes(p)
        if not v:
            continue
        j0 = max(range(len(lues)), key=lambda j: sum(y is not None for y in arbitre.aligne([n[0] for n in v],
                                                                                           [n[0] for n in lues[j]])))
        # mesure par mesure : la portée lue qui a le plus de ces hauteurs (deux chœurs en dialogue, puis en tutti sur
        # les mêmes portées), sinon celle de toute la pièce ; les notes doublées (tutti) ne comptent qu'une fois
        for mi in sorted({n[1] for n in v}):
            vm = Counter(n[0] for n in v if n[1] == mi)
            j = max(range(len(lues)), key=lambda j: (sum((vm & Counter(n[0] for n in lues[j] if n[1] == mi)).values()),
                                                      j == j0))
            reunies[j].update(n for n in v if n[1] == mi)
    reunies = [_seq(list(r)) for r in reunies]
    verite = {'mesures': len(vrai['mesures']),
              'portees': [{'nom': '', 'notes': [[a, b, str(c), str(e)] for a, b, c, e in r]} for r in reunies]}
    faux = etiquettes(lu, verite)
    ctx = doute.Contexte.depuis_omr(racine / projet / 'omr', lu_r, etat['partie']['de'])
    return [(u['portee'], u['mesure'], faux.get((u['portee'], u['mesure']), 0), u['signaux'], False)
            for u in doute.signaux(lu, ctx) if reunies[u['portee']] or faux.get((u['portee'], u['mesure']))]


def vrais():
    lignes = [x for projet, k in VRAIS for x in une_partie_vraie(projet, k)]
    fausses = sum(1 for x in lignes if x[2])
    sig = [x for x in lignes if doute.indice(x[3]) >= doute.SEUIL]
    vp = sum(1 for x in sig if x[2])
    e = rappel_a_effort(lignes, lambda x: doute.indice(x[3]))
    print(f'vrais scans du réglage (Gloria et Alléluia corrigés à la main) : {len(lignes)} mesures de '
          f'portée, {fausses} fausses ({fausses / max(1, len(lignes)):.1%})')
    print(f'seuil de l\'appli {doute.SEUIL} : {len(sig) / max(1, len(lignes)):.1%} relues, rappel '
          f'{vp / max(1, fausses):.1%}, précision {vp / max(1, len(sig)):.1%}')
    print('en relisant les mesures les plus douteuses : ' + ' ; '.join(
        f'{p:.0%} -> {a:.0%} des mesures fausses' for p, (a, b) in e.items()))
    return {'mesures': len(lignes), 'fausses': fausses, 'relues': len(sig) / max(1, len(lignes)),
            'rappel': vp / max(1, fausses), 'precision': vp / max(1, len(sig)),
            'effort': {str(p): v for p, v in e.items()}}


def courbe(lignes, score):
    """Rappel, précision et part des mesures relues pour une suite de seuils."""
    n = len(lignes)
    fausses = sum(1 for x in lignes if x[2])
    notes = sum(x[2] for x in lignes)
    out = []
    for s in [0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]:
        sig = [x for x in lignes if score(x) >= s]
        vp = sum(1 for x in sig if x[2])
        out.append({'seuil': s, 'relues': len(sig) / max(1, n), 'rappel': vp / max(1, fausses),
                    'precision': vp / max(1, len(sig)), 'notes': sum(x[2] for x in sig) / max(1, notes)})
    return out


def rappel_a_effort(lignes, score, parts=(0.1, 0.2, 0.3, 0.5)):
    """Part des mesures fausses (et des notes fausses) trouvées en relisant les x % de mesures les plus douteuses."""
    tri = sorted(lignes, key=lambda x: -score(x))
    fausses = max(1, sum(1 for x in lignes if x[2]))
    notes = max(1, sum(x[2] for x in lignes))
    out = {}
    for p in parts:
        k = round(p * len(tri))
        out[p] = (sum(1 for x in tri[:k] if x[2]) / fausses, sum(x[2] for x in tri[:k]) / notes)
    return out


def regle(lignes, noms=None):
    """Régression logistique (numpy, L2) des signaux sur « mesure fausse » ; renvoie les poids."""
    import numpy as np
    noms = list(noms or doute.POIDS['signaux'])
    X = np.array([[x[3].get(k, 0.0) for k in noms] for x in lignes], float)
    y = np.array([1.0 if x[2] else 0.0 for x in lignes])
    w, b = np.zeros(len(noms)), 0.0
    lam, pas = 1e-3, 0.5
    for _ in range(4000):
        z = 1 / (1 + np.exp(-(X @ w + b)))
        g = z - y
        w -= pas * (X.T @ g / len(y) + lam * w)
        b -= pas * g.mean()
    return {'biais': round(float(b), 3), 'signaux': {k: round(float(v), 3) for k, v in zip(noms, w)}}


def mesure(jeu, opts):
    t = time.time()
    with ProcessPoolExecutor(int(opts.get('j', 4))) as ex:
        res = list(ex.map(une_page, pages(jeu)))
    lignes = [x for _, _, l in res for x in l]
    if not lignes:
        sys.exit(f'Rien en cache pour {jeu} : lancer « prepare » d\'abord.')
    poids = doute.POIDS_HOMR if jeu.endswith('-homr') else doute.POIDS  # comme doute.poids_de dans l'appli
    if opts.get('regle'):
        if not jeu.startswith('reglage'):
            sys.exit('On ne règle que sur le réglage.')
        poids = regle(lignes)
        print('POIDS =', json.dumps(poids, ensure_ascii=False))

    def score(x):
        return doute.indice(x[3], poids)

    fausses = sum(1 for x in lignes if x[2])
    c = courbe(lignes, score)
    e = rappel_a_effort(lignes, score)
    seuil = doute.SEUIL_HOMR if jeu.endswith("-homr") else doute.SEUIL
    sig = [x for x in lignes if score(x) >= seuil]
    vp = sum(1 for x in sig if x[2])
    print(f'{jeu} : {len(res)} pages, {len(lignes)} mesures de portée, {fausses} fausses ({fausses / len(lignes):.1%}), '
          f'{sum(x[2] for x in lignes)} notes fausses ({time.time() - t:.0f} s)')
    print(f'seuil de l\'appli {seuil} : {len(sig) / len(lignes):.1%} relues, rappel {vp / max(1, fausses):.1%}, '
          f'précision {vp / max(1, len(sig)):.1%}')
    anc = [x for x in lignes if x[4]]
    va = sum(1 for x in anc if x[2])
    print(f"repérage d'avant (compte des temps seul) : {len(anc) / len(lignes):.1%} relues, rappel "
          f"{va / max(1, fausses):.1%}, précision {va / max(1, len(anc)):.1%}")
    print('seuil   relues  rappel  précision  notes fausses trouvées')
    for r in c:
        print(f"{r['seuil']:5.2f}  {r['relues']:6.1%}  {r['rappel']:6.1%}  {r['precision']:8.1%}  {r['notes']:6.1%}")
    print('en relisant les mesures les plus douteuses : ' + ' ; '.join(
        f'{p:.0%} -> {a:.0%} des mesures fausses, {b:.0%} des notes fausses' for p, (a, b) in e.items()))
    # chaque signal seul : part des mesures fausses où il s'allume, et précision
    print('signal              allumé  rappel  précision')
    for k in doute.POIDS['signaux']:
        on = [x for x in lignes if x[3].get(k, 0) > 0]
        vk = sum(1 for x in on if x[2])
        print(f'{k:18s} {len(on) / len(lignes):6.1%}  {vk / max(1, fausses):6.1%}  {vk / max(1, len(on)):8.1%}')
    if opts.get('detail'):
        par_chant = Counter()
        for _, f, l in res:
            par_chant[f] += sum(1 for x in l if x[2] and score(x) < seuil)
        print('mesures fausses non signalées, par chant :', par_chant.most_common(10))
    r = {'jeu': jeu, 'pages': len(res), 'mesures': len(lignes), 'fausses': fausses, 'seuil': seuil,
         'relues': len(sig) / len(lignes), 'rappel': vp / max(1, fausses), 'precision': vp / max(1, len(sig)),
         'courbe': c, 'effort': {str(p): v for p, v in e.items()}, 'secondes': round(time.time() - t),
         'avant': {'relues': len(anc) / len(lignes), 'rappel': va / max(1, fausses),
                   'precision': va / max(1, len(anc))}}
    if opts.get('sortie'):
        json.dump(r, open(opts['sortie'], 'w', encoding='utf-8'), indent=1)
    return r


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('-')]
    opts = {a[2:].split('=', 1)[0] if a.startswith('--') else a[1:].split('=', 1)[0]:
            (a.split('=', 1)[1] if '=' in a else True) for a in sys.argv[1:] if a.startswith('-')}
    jeu = 'controle' if 'controle' in args else 'reglage'
    if args and args[0] == 'prepare':
        prepare(jeu, int(opts.get('j', 4)), bool(opts.get('homr')))
    elif args and args[0] == 'notes':
        notes(f'{jeu}-homr' if opts.get('homr') else jeu, opts)
    elif args and args[0] == 'tout':
        # banc d'après fusion (apres_fusion.py) : réglage, contrôle et vrais scans, cache préparé s'il manque (~1 min 30)
        r = {}
        for j in ('reglage', 'controle'):
            if not pages(j):
                prepare(j, int(opts.get('j', 4)))
            r[j] = mesure(j, dict(opts, sortie=None))
        r['vrais'] = vrais()
        if opts.get('sortie'):
            json.dump(r, open(opts['sortie'], 'w', encoding='utf-8'), indent=1)
    elif args and args[0] == 'vrais':
        r = vrais()
        if opts.get('sortie'):
            json.dump(r, open(opts['sortie'], 'w', encoding='utf-8'), indent=1)
    else:
        mesure(f'{jeu}-homr' if opts.get('homr') else jeu, opts)
