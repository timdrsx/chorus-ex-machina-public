"""Banc des paroles sur de VRAIS scans (chantier G) : ce que l'appli chante, comparé à des paroles justes.

Chaque scan passe par le vrai chemin de l'appli (Projet.creer puis Projet.lire : lecture.omr, relecture des
paroles, arbitre, parties, lignes), dans un dossier de projets à part. La reconnaissance d'Audiveris et celle de homr
sont mises en cache (livraisons/G/omr/<nom>/) : la première fois elles tournent pour de vrai (~45 s par page), ensuite
elles sont recopiées, et seul le reste de la chaîne (nettoyage des pages, paroles, arbitre, parties) est refait.

Vérité :
- un projet de l'appli corrigé à la main (corrige.musicxml, dans le projet ou ses parties <id>-p<k>) ;
- ou le PDF numérique du même chant (même dossier de la base), lu par le lecteur vectoriel.

Mesure (celle de essais/relecture_bout_en_bout.py) : syllabes chantées justes dans l'ordre. Ce que chante chaque
ligne de la vérité (toutes parties confondues) est apparié, sans remise et meilleures d'abord, à la ligne lue dont
les syllabes s'alignent le mieux (distance d'édition, eval_paroles.aligne_suites) ; on compte les syllabes de la
vérité retrouvées dans l'ordre.

Jeux : le partage de essais/jeux.py pour les chants de la base ; hors base, un projet corrigé à la main est au
réglage (on y diagnostique) et un scan du contrôle au contrôle (on ne fait qu'y mesurer).

Notes (chantier P) : pour un scan de la base dont le dossier a des enregistrements de la chorale par pupitre (pistes
de piano : banc seulement, jamais une fonction de l'appli), chaque pupitre est comparé aux lignes du projet lu, comme
essais/campagne.py (verif_audio.score : part des notes de la ligne retrouvées dans l'enregistrement, meilleure des 12
transpositions, meilleure ligne au nom du pupitre). Les pistes d'un même pupitre (« Partie 1 », « Partie 3 »…) sont
mises bout à bout. Les notes des enregistrements sont gardées en cache (livraisons/P/audio).

Noms et places (chantier 07, scans sur le site, utile surtout avec CHORUS_SCANS=homr) :
- noms : portées du projet qui portent un nom de pupitre (pas « Portée k ») ; pour un scan à enregistrements, pupitres
  enregistrés retrouvés par le nom d'une ligne lue (sinon notes_au_son compare à toutes les lignes) ;
- places : mesures de la partition qui ont une place sur le scan (doute.places, cadre de l'éditeur), et, quand le
  livre d'Audiveris est en cache (essai0/*.omr), places « justes » : le cadre recouvre une mesure d'Audiveris à moitié
  au moins (intersection sur union des largeurs >= 0,5, dans un système d'Audiveris à la même hauteur).

Bancs : « complet » (tous les scans, 6 à 9 min en -j=4 sur le portable, OMR en cache), « rapide » (RAPIDE, ~2 min,
pour le banc d'après fusion), ou un jeu (« reglage », « controle »). Les scans du contrôle ne sont que mesurés.

Hauteurs (chantier 07r) : pour un scan dont la vérité est une partition (PDF numérique jumeau ou projet corrigé à la
main), hauteurs chantées de chaque ligne vraie retrouvées dans l'ordre dans la ligne lue appariée (même appariement
que les syllabes) ; les enregistrements, eux, ne suivent pas toujours l'arrangement du scan.

Usage : python -X utf8 essais/banc_vrais_scans.py [complet|rapide|reglage|controle] [-j=N] [--seul=nom,...]
        [--sortie=f.json] [--appli=dossier]
  -j vaut 4 par défaut. Le JSON de --sortie (par défaut livraisons/P/banc_<quoi>.json) :
  {banc, commit, appli, secondes,
   jeux: {reglage|controle: {syllabes: {justes, verite, taux}, notes: {voix, moyenne}}},
   scans: {nom: {jeu, syllabes: {justes, verite, taux}, notes: {voix: {pupitre: taux}, moyenne}, secondes, erreur?}},
   detail: [...]}
  Les taux sont entre 0 et 1, et valent null quand le scan n'a pas cette vérité. Un scan en erreur n'entre pas dans
  les totaux. « tout » vaut « complet ».
"""
import json
import multiprocessing as mp
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
# --appli=dossier : un autre moteur (par exemple celui d'avant un changement, extrait par git archive)
APPLI = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--appli=')), str(RACINE / 'appli'))
sys.path.insert(0, APPLI)
sys.path.insert(0, str(ICI))

TRAVAIL = RACINE / 'livraisons' / 'G'
# projets lus par le banc : à part pour chaque session qui le lance en même temps (CHORUS_BANC_PROJETS)
PROJETS_LUS = Path(os.environ.get('CHORUS_BANC_PROJETS') or TRAVAIL / 'projets')
# lectures d'Audiveris et de homr en cache : un autre dossier (CHORUS_BANC_OMR) pour un essai qui en relit une partie
CACHE_OMR = Path(os.environ.get('CHORUS_BANC_OMR') or TRAVAIL / 'omr')
PROJETS = RACINE / 'appli' / 'projets'
BASE = 'base'

# (nom, scan, vérité, jeu) ; vérité = ('projet', id) ou ('pdf', chemin du PDF numérique)
SCANS = []  # à remplir avec ses propres fichiers
# chants de la base qui ont un scan et un PDF numérique du même arrangement
JUMEAUX = []  # à remplir avec ses propres fichiers

# scans de la base sans vérité des paroles, mais avec un enregistrement par pupitre (chantier P) : notes seulement.
# Choisis sur leurs seules caractéristiques (résolution, pages, messe, pupitres enregistrés), jamais sur leur note.
SONS = []  # à remplir avec ses propres fichiers
# banc rapide (~2 min) : un scan du réglage (soliste, couplets, orgue) ; au contrôle
# un scan du contrôle (paroles) et un scan à 49 dpi (notes)
RAPIDE = []  # à remplir avec ses propres fichiers
# pages, pour lancer les plus longs d'abord (les processus finissent ensemble)
PAGES = {}  # à remplir avec ses propres fichiers


def tous_scans():
    import jeux
    out = list(SCANS)
    for nom, scan, vect in JUMEAUX:
        f = Path(RACINE / BASE / scan)
        out.append((nom, f, ('pdf', RACINE / BASE / vect), jeux.jeu(f'{BASE}/{scan}')))
    for nom, scan in SONS:
        out.append((nom, RACINE / BASE / scan, None, jeux.jeu(f'{BASE}/{scan}')))
    return out


# --- notes : enregistrements de la chorale (banc seulement) ----------------------------------------------------

def notes_enregistrement(f):
    """Notes MIDI d'un enregistrement (verif_audio), en cache."""
    import hashlib
    import verif_audio as V
    cle = hashlib.md5(f'{f.name}|{f.stat().st_size}'.encode('utf-8')).hexdigest()[:16]
    c = RACINE / 'livraisons' / 'P' / 'audio' / f'{cle}.json'
    if c.exists():
        return json.loads(c.read_text(encoding='utf-8'))
    n = [int(x) for x in V.notes_audio(V.yin(V.charge(f)))]
    c.parent.mkdir(parents=True, exist_ok=True)
    c.write_text(json.dumps(n), encoding='utf-8')
    return n


def notes_au_son(P, dossier, par_nom=None):
    """{pupitre: taux} : chaque pupitre enregistré contre la meilleure ligne lue à son nom (toutes les parties bout à
    bout), comme campagne.py. None sans enregistrement par pupitre. par_nom (dict) reçoit {pupitre: vrai si une
    ligne lue porte son nom}."""
    import re
    import campagne as C
    import verif_audio as V
    pistes = {}
    for f in sorted(dossier.iterdir()):
        if f.suffix.lower() in C.AUDIO and C.pupitre_audio(f.stem):
            pistes.setdefault(C.pupitre_audio(f.stem), []).append(f)
    if not pistes:
        return None
    L = {}
    for e in (P.enfants() or [P]):
        for nom, x in e.lignes().items():
            L.setdefault(nom, []).extend(x['evts'])
    out = {}
    for pu, fs in sorted(pistes.items()):
        notes = []
        for f in fs:
            try:
                notes += notes_enregistrement(f)
            except Exception:  # noqa: BLE001 - fichier abîmé (un mp3 du Sanctus de l'Emmanuel) : piste sautée
                print(f'enregistrement illisible, sauté : {f.name}', flush=True)
        if not notes:
            continue
        cand = [k for k in L if re.search(C.PUPITRES[pu], k.lower())]
        if par_nom is not None:
            par_nom[pu] = bool(cand)
        cand = cand or list(L)
        out[pu] = round(float(max((V.score(L[k], notes)[0] for k in cand), default=0.0)), 4)
    return out


def noms_portees(P):
    """(portées du projet, portées nommées d'un pupitre) : un nom qui n'est pas « Portée k »."""
    import re
    noms = [p['nom'] for p in P.partition['portees']]
    return len(noms), sum(1 for n in noms if not re.fullmatch(r'Portée \d+( \(\d+\))?', n or ''))


def places_scan(P, cache):
    """Place des mesures sur le scan (doute.places, comme l'éditeur) : {'mesures', 'placees', 'comparees', 'justes'}
    ; comparées au livre d'Audiveris en cache quand il y en a un."""
    from moteur import doute
    ed = P.edition()
    ctx = ed.contexte()
    pl = doute.places(ctx, ed.premiere_page)
    total = len(doute.lit(ctx.racine)['mesures']) if ctx.racine is not None else 0
    out = {'mesures': total, 'placees': len(pl), 'comparees': 0, 'justes': 0}
    livres = sorted(Path(cache).glob('essai0/*.omr'))
    pages = {p['n']: p for p in doute.livre(livres[-1])} if livres else {}
    for b in pl.values():
        pg = pages.get(b['page'])
        if not pg or not pg['largeur'] or not pg['hauteur'] or not b['portees']:
            continue
        W, H = pg['largeur'], pg['hauteur']
        yc = (b['portees'][0][0] + b['portees'][-1][1]) / 2
        sys_ = [sy for sy in pg['systemes'] if sy['portees'] and sy['mesures']
                and min(p[1] for p in sy['portees']) / H - 0.02 <= yc <= max(p[2] for p in sy['portees']) / H + 0.02]
        out['comparees'] += 1
        if not sys_:
            continue
        def iou(m):
            a0, a1 = m[0] / W, m[1] / W
            inter = max(0.0, min(a1, b['x1']) - max(a0, b['x0']))
            return inter / max(1e-9, max(a1, b['x1']) - min(a0, b['x0']))
        out['justes'] += max(iou(m) for sy in sys_ for m in sy['mesures']) >= 0.5
    return out


# --- OMR en cache ---------------------------------------------------------------------------------------------

def branche_cache(cache):
    """Remplace Audiveris et homr par leur résultat en cache (fait la première fois)."""
    from moteur import lecture
    # les vrais lecteurs, gardés une fois pour toutes (un processus lit plusieurs scans à la suite)
    if not hasattr(lecture, '_vrais_lecteurs'):
        lecture._vrais_lecteurs = (lecture._audiveris, lecture._homr)
    vrai_audiveris, vrai_homr = lecture._vrais_lecteurs

    def audiveris(pdf, dossier, pages, total, langues, progres):
        c = cache / dossier.name
        if not (c / 'fait').exists():
            res, echecs = vrai_audiveris(pdf, dossier, pages, total, langues, progres)
            shutil.rmtree(c, ignore_errors=True)
            shutil.copytree(dossier, c)
            (c / 'fait').write_text(json.dumps({'echecs': echecs}), encoding='utf-8')
        shutil.rmtree(dossier, ignore_errors=True)
        shutil.copytree(c, dossier, ignore=shutil.ignore_patterns('fait'))
        return sorted(dossier.rglob('*.mxl')), json.loads((c / 'fait').read_text(encoding='utf-8'))['echecs']

    # lectures du homr de l'appli : à part pour le code principal de homr (617, chantier 07r), pour que le banc mesure
    # le lecteur réellement utilisé
    sous = 'homr617' if getattr(lecture, 'HOMR_617', False) else 'homr'

    def homr(png, programme=None):
        c = cache / sous / (png.stem + ('' if programme is None else '-' + Path(programme).stem))
        # homr seul (CHORUS_SCANS=homr) : la place des notes sur la page (page.positions.json) sert aux paroles
        positions = programme is None and lecture.LECTEURS_SCANS == 'homr'
        if not (c / 'fait').exists() or (positions and (c / 'page.musicxml').exists()
                                          and not (c / 'page.positions.json').exists()):
            x = vrai_homr(png, programme)
            c.mkdir(parents=True, exist_ok=True)
            if x is not None:
                shutil.copy(x, c / 'page.musicxml')
                if x.with_suffix('.positions.json').exists():
                    shutil.copy(x.with_suffix('.positions.json'), c / 'page.positions.json')
            (c / 'fait').write_text('1', encoding='utf-8')
        if not (c / 'page.musicxml').exists():
            return None
        x = png.with_suffix('.musicxml')
        shutil.copy(c / 'page.musicxml', x)
        if (c / 'page.positions.json').exists():
            shutil.copy(c / 'page.positions.json', x.with_suffix('.positions.json'))
        return x

    lecture._audiveris, lecture._homr = audiveris, homr


def amorce_cache(nom, cache):
    """Cache déjà fait par un passage de l'appli (projet corrigé à la main, essai de bout en bout du chantier F)."""
    if cache.exists():
        return
    sources = {}  # à remplir avec ses propres fichiers
    src = sources.get(nom)
    if src is None or not (src / 'essai0').exists() or len(list(src.glob('essai*'))) != 1:
        return
    cache.mkdir(parents=True)
    shutil.copytree(src / 'essai0', cache / 'essai0')
    (cache / 'essai0' / 'fait').write_text(json.dumps({'echecs': []}), encoding='utf-8')
    for x in (src / 'homr').glob('page*.musicxml'):
        c = cache / 'homr' / x.stem
        c.mkdir(parents=True)
        shutil.copy(x, c / 'page.musicxml')
        (c / 'fait').write_text('1', encoding='utf-8')


# --- lecture par l'appli et vérité ----------------------------------------------------------------------------

def lit(fichier, dossier):
    """Projet lu par l'appli dans dossier (refait à chaque fois). Renvoie le projet."""
    from moteur import projet
    shutil.rmtree(dossier, ignore_errors=True)
    dossier.mkdir(parents=True)
    projet.RACINE = dossier
    os.environ.pop('CHORUS_RELECTURE_IA', None)
    P = projet.Projet.creer(Path(fichier).name, Path(fichier).read_bytes())
    P.lire()
    return projet.Projet(P.id)


def lignes_projet(P):
    """Syllabes chantées par ligne (toutes parties), dans l'ordre (lettres seules)."""
    import eval_paroles as E
    out = {}
    for e in (P.enfants() or [P]):
        for nom, x in e.lignes().items():
            syl = [E.norme(v.get('texte')) for v in x['evts'] if v.get('pitch') is not None and E.norme(v.get('texte'))]
            if syl:
                out[f"{e.etat['titre']} | {nom}"] = syl
    return out


def hauteurs_projet(P):
    """Hauteurs chantées par ligne (toutes parties), dans l'ordre, en texte (« 67 ») pour l'alignement."""
    out = {}
    for e in (P.enfants() or [P]):
        for nom, x in e.lignes().items():
            h = [str(int(v['pitch'])) for v in x['evts'] if v.get('pitch') is not None]
            if h:
                out[f"{e.etat['titre']} | {nom}"] = h
    return out


def verite_hauteurs(nom, spec):
    """Hauteurs vraies par ligne (chantier 07r) : partition numérique jumelle (PDF lu exactement) ou projet corrigé à
    la main ; None pour une vérité de paroles seules (Anima). Les enregistrements ne suivent pas toujours
    l'arrangement du scan (Autre scan : passages et reprises) : cette mesure-ci compare à la partition."""
    from moteur import projet
    if spec is None or spec[0] == 'notes':
        return None
    if spec[0] == 'projet':
        projet.RACINE = PROJETS
        P = projet.Projet(spec[1])
        out = {}
        for e in ([x for x in P.enfants() if (x.dir / 'corrige.musicxml').exists()]
                  or ([P] if (P.dir / 'corrige.musicxml').exists() else [])):
            out.update(hauteurs_projet(e))
        return out or None
    f = TRAVAIL / 'verite' / f'{nom}.hauteurs.json'
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    from moteur import lecture
    if hasattr(lecture, '_vrais_lecteurs'):
        lecture._audiveris, lecture._homr = lecture._vrais_lecteurs
    P = lit(spec[1], TRAVAIL / 'verite_projets' / nom)
    if 'Scan' in (P.etat.get('source') or '') or P.etat.get('omr'):
        raise ValueError(f"la vérité de {nom} n'est pas lue exactement ({P.etat.get('source')})")
    out = hauteurs_projet(P)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    return out


def verite_notes(f):
    """Vérité note par note (essais/banc_notes_paroles.py) -> lignes chantées : chaque voix, couplet 1 (sans reprise, l'appli
    ne chante que le premier couplet)."""
    import eval_paroles as E
    v = json.loads(Path(f).read_text(encoding='utf-8'))['voix']
    return {nom: [E.norme(t) for m in sorted(ms, key=int) for t in ms[m][0].split() if t != '_']
            for nom, ms in v.items()}


def verite(nom, spec):
    from moteur import projet
    if spec[0] == 'notes':
        return verite_notes(spec[1])
    if spec[0] == 'projet':
        projet.RACINE = PROJETS
        P = projet.Projet(spec[1])
        out = {}
        for e in ([x for x in P.enfants() if (x.dir / 'corrige.musicxml').exists()]
                  or ([P] if (P.dir / 'corrige.musicxml').exists() else [])):
            out.update(lignes_projet(e))
        return out
    f = TRAVAIL / 'verite' / f'{nom}.json'
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    from moteur import lecture
    if hasattr(lecture, '_vrais_lecteurs'):
        lecture._audiveris, lecture._homr = lecture._vrais_lecteurs
    P = lit(spec[1], TRAVAIL / 'verite_projets' / nom)
    if 'Scan' in (P.etat.get('source') or '') or P.etat.get('omr'):
        raise ValueError(f"la vérité de {nom} n'est pas lue exactement ({P.etat.get('source')})")
    out = lignes_projet(P)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    return out


def apparie(vrai, lu):
    """Lignes de la vérité appariées sans remise (meilleures d'abord) aux lignes lues.
    Renvoie {ligne vraie: (ligne lue ou None, syllabes retrouvées dans l'ordre, paires alignées)}."""
    import eval_paroles as E
    al = {(k, j): E.aligne_suites(a, b)[1] for k, a in vrai.items() for j, b in lu.items()}
    couples = sorted(((len(v), k, j) for (k, j), v in al.items()), reverse=True)
    pris_k, pris_j, out = set(), set(), {}
    for n, k, j in couples:
        if n and k not in pris_k and j not in pris_j:
            pris_k.add(k)
            pris_j.add(j)
            out[k] = (j, n, al[(k, j)])
    for k in vrai:
        out.setdefault(k, (None, 0, []))
    return out


def un_scan(args):
    nom, scan, spec, jeu = args
    t0 = time.time()
    try:
        cache = CACHE_OMR / nom
        vrai = verite(nom, spec) if spec else None
        vraies_h = verite_hauteurs(nom, spec)
        amorce_cache(nom, cache)
        branche_cache(cache)
        P = lit(scan, PROJETS_LUS / nom)
        lu = lignes_projet(P)
        r = {'nom': nom, 'jeu': jeu, 'parties': [e.etat['titre'] for e in P.enfants()],
             'lu': sum(len(b) for b in lu.values())}
        if vrai is not None:
            ap = apparie(vrai, lu)
            r.update(verite=sum(len(a) for a in vrai.values()), justes=sum(n for _, n, _ in ap.values()),
                     lignes={k: {'vrai': vrai[k], 'lu': lu.get(j) if j else None, 'ligne_lue': j, 'justes': n,
                                 'paires': p} for k, (j, n, p) in ap.items()},
                     lignes_lues_seules={j: b for j, b in lu.items() if j not in {x[0] for x in ap.values()}})
        if vraies_h:
            ap = apparie(vraies_h, hauteurs_projet(P))
            r['hauteurs'] = {'justes': sum(n for _, n, _ in ap.values()), 'verite': sum(len(a) for a in vraies_h.values()),
                             'lignes': {k: [j, n, len(vraies_h[k])] for k, (j, n, _) in ap.items()}}
        if Path(scan).resolve().is_relative_to((RACINE / BASE).resolve()):
            r['noms_pupitres'] = {}
            r['notes'] = notes_au_son(P, Path(scan).parent, r['noms_pupitres'])
        r['portees'], r['portees_nommees'] = noms_portees(P)
        try:
            r['places'] = places_scan(P, cache)
        except Exception:  # noqa: BLE001 - un moteur d'avant le chantier 07 n'a pas toujours de quoi placer
            r['places'] = None
            r['places_erreur'] = traceback.format_exc().strip().splitlines()[-1]
        r['secondes'] = round(time.time() - t0)
    except Exception:  # noqa: BLE001
        r = {'nom': nom, 'jeu': jeu, 'erreur': traceback.format_exc(), 'secondes': round(time.time() - t0)}
    return r


def taux(a, b):
    return round(a / b, 4) if b else None


def resume(res, banc, secondes):
    """Résumé machine (banc d'après fusion, chantier Q) ; le détail ligne par ligne reste dans « detail »."""
    import subprocess
    try:
        commit = subprocess.run(['git', '-C', APPLI, 'rev-parse', '--short', 'HEAD'], capture_output=True,
                                text=True, timeout=20).stdout.strip() or None
    except Exception:  # noqa: BLE001
        commit = None
    scans, par_jeu = {}, {}
    for r in res:
        s = {'jeu': r['jeu'], 'secondes': r.get('secondes'), 'syllabes': None, 'notes': None,
             'portees': [r.get('portees_nommees'), r.get('portees')], 'noms_pupitres': r.get('noms_pupitres'),
             'places': r.get('places'), 'hauteurs': None}
        scans[r['nom']] = s
        if 'erreur' in r:
            s['erreur'] = r['erreur'].strip().splitlines()[-1]
            continue
        t = par_jeu.setdefault(r['jeu'], {'syl': [0, 0], 'voix': [], 'nommees': [0, 0], 'par_nom': [0, 0],
                                          'places': [0, 0, 0, 0], 'h': [0, 0]})
        t['nommees'][0] += r.get('portees_nommees') or 0
        t['nommees'][1] += r.get('portees') or 0
        for v in (r.get('noms_pupitres') or {}).values():
            t['par_nom'][0] += bool(v)
            t['par_nom'][1] += 1
        if r.get('places'):
            for i, k in enumerate(('placees', 'mesures', 'justes', 'comparees')):
                t['places'][i] += r['places'][k]
        if 'verite' in r:
            s['syllabes'] = {'justes': r['justes'], 'verite': r['verite'], 'taux': taux(r['justes'], r['verite'])}
            t['syl'][0] += r['justes']
            t['syl'][1] += r['verite']
        if r.get('hauteurs'):
            h = r['hauteurs']
            s['hauteurs'] = {'justes': h['justes'], 'verite': h['verite'], 'taux': taux(h['justes'], h['verite'])}
            t['h'][0] += h['justes']
            t['h'][1] += h['verite']
        if r.get('notes'):
            v = r['notes']
            s['notes'] = {'voix': v, 'moyenne': round(sum(v.values()) / len(v), 4)}
            t['voix'] += list(v.values())
    jeux_ = {k: {'syllabes': {'justes': v['syl'][0], 'verite': v['syl'][1], 'taux': taux(*v['syl'])},
                 'notes': {'voix': len(v['voix']),
                           'moyenne': round(sum(v['voix']) / len(v['voix']), 4) if v['voix'] else None},
                 'hauteurs': {'justes': v['h'][0], 'verite': v['h'][1], 'taux': taux(*v['h'])},
                 'noms': {'portees_nommees': v['nommees'][0], 'portees': v['nommees'][1],
                          'pupitres_par_nom': v['par_nom'][0], 'pupitres': v['par_nom'][1],
                          'taux_pupitres': taux(*v['par_nom'])},
                 'places': {'placees': v['places'][0], 'mesures': v['places'][1], 'taux': taux(*v['places'][:2]),
                            'justes': v['places'][2], 'comparees': v['places'][3], 'taux_justes': taux(*v['places'][2:])}}
             for k, v in sorted(par_jeu.items())}
    return {'banc': banc, 'commit': commit, 'appli': APPLI, 'secondes': round(secondes), 'jeux': jeux_,
            'scans': scans, 'detail': res}


if __name__ == '__main__':
    quoi = next((a for a in sys.argv[1:] if not a.startswith('-')), 'complet')
    quoi = {'tout': 'complet'}.get(quoi, quoi)
    assert quoi in ('complet', 'rapide', 'reglage', 'controle'), quoi
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], '1') for a in sys.argv[1:] if a.startswith('--'))
    j = int(next((a[3:] for a in sys.argv[1:] if a.startswith('-j=')), '4'))
    choix = [s for s in tous_scans()
             if quoi == 'complet' or quoi == s[3] or (quoi == 'rapide' and s[0] in RAPIDE)]
    if 'seul' in opts:
        choix = [s for s in tous_scans() if s[0] in opts['seul'].split(',')]
    choix.sort(key=lambda s: -PAGES.get(s[0], 1))
    t0 = time.time()
    if j > 1 and len(choix) > 1:
        with mp.Pool(min(j, len(choix))) as pool:
            res = pool.map(un_scan, choix, chunksize=1)
    else:
        res = [un_scan(s) for s in choix]
    out = resume(res, quoi, time.time() - t0)
    for r in res:
        s = out['scans'][r['nom']]
        if 'erreur' in s:
            print(f"{r['nom']:18s} {r['jeu']:9s} ERREUR {s['erreur']}")
            continue
        syl = (f"{r['justes']:5d} / {r['verite']:5d} = {s['syllabes']['taux'] or 0:6.1%}" if s['syllabes']
               else ' ' * 24)
        no = ''
        if s['notes']:
            no = f"notes {s['notes']['moyenne']:6.1%} (" + ' '.join(
                f'{k[:3]} {v:.0%}' for k, v in s['notes']['voix'].items()) + ')'
        ha = f"hauteurs {s['hauteurs']['taux']:6.1%}" if s['hauteurs'] else ''
        print(f"{r['nom']:18s} {r['jeu']:9s} {syl}  {no}  {ha}  ({r['secondes']} s)")
    for jeu, v in out['jeux'].items():
        sy, no = v['syllabes'], v['notes']
        print(f"{jeu} : syllabes chantées justes, dans l'ordre {sy['justes']} / {sy['verite']} = {sy['taux'] or 0:.1%} ;"
              f" notes au son {no['moyenne'] or 0:.1%} ({no['voix']} voix) ; hauteurs justes dans l'ordre (contre la "
              f"partition) {v['hauteurs']['justes']} / {v['hauteurs']['verite']} = {v['hauteurs']['taux'] or 0:.1%}")
        nm, pl = v['noms'], v['places']
        print(f"{jeu} : portées nommées {nm['portees_nommees']} / {nm['portees']} ; pupitres enregistrés retrouvés par "
              f"leur nom {nm['pupitres_par_nom']} / {nm['pupitres']} ; mesures placées sur le scan {pl['placees']} / "
              f"{pl['mesures']}, justes (contre Audiveris) {pl['justes']} / {pl['comparees']}")
    print(f"{out['secondes']} s")
    sortie = Path(opts.get('sortie', RACINE / 'livraisons' / 'P' / f'banc_{quoi}.json'))
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
