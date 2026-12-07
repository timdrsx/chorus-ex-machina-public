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

Bancs : « complet » (tous les scans, 6 à 9 min en -j=4 sur le portable, OMR en cache), « rapide » (RAPIDE, ~2 min,
pour le banc d'après fusion), ou un jeu (« reglage », « controle »). Les scans du contrôle ne sont que mesurés.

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


def notes_au_son(P, dossier):
    """{pupitre: taux} : chaque pupitre enregistré contre la meilleure ligne lue à son nom (toutes les parties bout à
    bout), comme campagne.py. None sans enregistrement par pupitre."""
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
        cand = [k for k in L if re.search(C.PUPITRES[pu], k.lower())] or list(L)
        out[pu] = round(float(max((V.score(L[k], notes)[0] for k in cand), default=0.0)), 4)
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

    def homr(png, programme=None):
        c = cache / 'homr' / (png.stem + ('' if programme is None else '-' + Path(programme).stem))
        if not (c / 'fait').exists():
            x = vrai_homr(png, programme)
            c.mkdir(parents=True, exist_ok=True)
            if x is not None:
                shutil.copy(x, c / 'page.musicxml')
            (c / 'fait').write_text('1', encoding='utf-8')
        if not (c / 'page.musicxml').exists():
            return None
        x = png.with_suffix('.musicxml')
        shutil.copy(c / 'page.musicxml', x)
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
        cache = TRAVAIL / 'omr' / nom
        vrai = verite(nom, spec) if spec else None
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
        if Path(scan).resolve().is_relative_to((RACINE / BASE).resolve()):
            r['notes'] = notes_au_son(P, Path(scan).parent)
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
        s = {'jeu': r['jeu'], 'secondes': r.get('secondes'), 'syllabes': None, 'notes': None}
        scans[r['nom']] = s
        if 'erreur' in r:
            s['erreur'] = r['erreur'].strip().splitlines()[-1]
            continue
        t = par_jeu.setdefault(r['jeu'], {'syl': [0, 0], 'voix': []})
        if 'verite' in r:
            s['syllabes'] = {'justes': r['justes'], 'verite': r['verite'], 'taux': taux(r['justes'], r['verite'])}
            t['syl'][0] += r['justes']
            t['syl'][1] += r['verite']
        if r.get('notes'):
            v = r['notes']
            s['notes'] = {'voix': v, 'moyenne': round(sum(v.values()) / len(v), 4)}
            t['voix'] += list(v.values())
    jeux_ = {k: {'syllabes': {'justes': v['syl'][0], 'verite': v['syl'][1], 'taux': taux(*v['syl'])},
                 'notes': {'voix': len(v['voix']),
                           'moyenne': round(sum(v['voix']) / len(v['voix']), 4) if v['voix'] else None}}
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
        print(f"{r['nom']:18s} {r['jeu']:9s} {syl}  {no}  ({r['secondes']} s)")
    for jeu, v in out['jeux'].items():
        sy, no = v['syllabes'], v['notes']
        print(f"{jeu} : syllabes chantées justes, dans l'ordre {sy['justes']} / {sy['verite']} = {sy['taux'] or 0:.1%} ;"
              f" notes au son {no['moyenne'] or 0:.1%} ({no['voix']} voix)")
    print(f"{out['secondes']} s")
    sortie = Path(opts.get('sortie', RACINE / 'livraisons' / 'P' / f'banc_{quoi}.json'))
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
