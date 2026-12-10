"""Banc rapide de la lecture des scans par homr seul (site public, sans Audiveris), sur les faux scans.

Même compte qu'eval_arbitre.py avec le seul lecteur homr (notes justes, hauteur et durée, hauteur et durée moins
notes en trop), mais les lectures (vérité du PDF, MusicXML de homr relu) sont gardées en cache : un essai de règle
prend quelques secondes au lieu de 12 minutes.

Usage (depuis la racine) :
  python -X utf8 essais/banc_homr_seul.py prepare [reglage|controle]   # une fois (~3 min en parallèle)
  python -X utf8 essais/banc_homr_seul.py mesure [reglage|controle] [regle=0|1,...] [--detail]
     règles : interrupteurs de REGLES (nom=0 pour en couper une) ; --detail : chant par chant
  python -X utf8 essais/banc_homr_seul.py diag [reglage]               # d'où viennent les pertes (réglage seul)
  python -X utf8 essais/banc_homr_seul.py ajoute reglage homr509       # lectures d'un autre homr (livraisons/07q/
                                                                       #   lectures/homr509, par lectures/lit.sh)
  ... mesure reglage --lecteur=homr509 --communes=homr,homr509          # à pages égales
  ... mesure reglage --lecteurs=audiveris,homr617p [--poids=marge:0.5]   # arbitre de l'appli à plusieurs lecteurs

Réglage : essais/banc_scans.json (80 chants) ; contrôle : essais/banc_scans_controle.json (ne sert qu'à mesurer).
Cache : livraisons/07q/cache_<jeu>.pkl (hors git).
"""
import json
import os
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(ICI))
CACHE = RACINE / 'livraisons' / '07q'
BANCS = {'reglage': ICI / 'banc_scans.json', 'controle': ICI / 'banc_scans_controle.json'}


def _un_chant(arg):
    import banc_scans as B  # noqa: F401
    from moteur import lecture, vectoriel
    i, r = arg
    out = []
    try:
        ref = vectoriel.lire_modele(r['f'])
    except Exception:  # noqa: BLE001
        return out
    for p in r['pages']:
        lus = {}
        for k in ('homr', 'audiveris'):
            x = p['lecteurs'].get(k, {}).get('xml')
            if x and Path(x).exists():
                try:
                    lus[k] = lecture.lire_musicxml(Path(x), 'omr', reprises=False)
                except Exception:  # noqa: BLE001
                    lus[k] = None
        mes = set(p['mesures'])
        refp = {'portees': [dict(q, notes=[n for n in q['notes'] if n['mesure'] in mes]) for q in ref['portees']],
                'mesures': [m for m in ref['mesures'] if m['n'] in mes]}
        out.append({'chant': i, 'f': r['f'], 'page': p['page'], 'dpi': p.get('dpi'), 'mesures': sorted(mes),
                    'notes': p['notes'], 'ref': refp, 'lus': lus,
                    'png': str(Path(p['lecteurs']['homr']['xml']).parent / 'scan.png') if 'xml' in p['lecteurs'].get('homr', {}) else None})
    return out


def prepare(jeu):
    R = json.load(open(BANCS[jeu], encoding='utf-8'))
    pages = []
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 4) - 2)) as ex:
        for res in ex.map(_un_chant, list(enumerate(R))):
            pages += res
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(CACHE / f'cache_{jeu}.pkl', 'wb') as f:
        pickle.dump(pages, f)
    print(len(pages), 'pages en cache')


def _nettoie(png):
    """Page nettoyée comme dans l'appli (lecture.omr écrit out/pageNNN.png par nettoyage.nettoie), en cache."""
    import cv2
    import numpy as np
    from moteur import nettoyage
    c = CACHE / 'encre' / (Path(png).parent.parent.parent.name + '_' + Path(png).parent.parent.name + '.png')
    if not c.exists():
        gris = cv2.imdecode(np.fromfile(png, np.uint8), cv2.IMREAD_GRAYSCALE)
        c.parent.mkdir(parents=True, exist_ok=True)
        cv2.imencode('.png', nettoyage.nettoie(gris)[0])[1].tofile(str(c))
    return str(c)


def encres(jeu):
    """Pages nettoyées de tout le jeu, en parallèle (une fois)."""
    pngs = [p['png'] for p in charge(jeu) if p['png']]
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 4) - 2)) as ex:
        list(ex.map(_nettoie, pngs))


def encre(p):
    import cv2
    import numpy as np
    if not p['png']:
        return None
    return cv2.imdecode(np.fromfile(_nettoie(p['png']), np.uint8), cv2.IMREAD_GRAYSCALE) < 128


def charge(jeu):
    with open(CACHE / f'cache_{jeu}.pkl', 'rb') as f:
        return pickle.load(f)


REGLES = {'huit': True}  # règles d'image de lecture._cles_image, chacune coupable (nom=0)
LECTEUR = 'homr'  # lecteur mesuré : homr (0.7.0, modèle 396) ou un autre ajouté par « ajoute » (homr509, homr617)
LECTEURS = ()  # --lecteurs=audiveris,homr617p : arbitre à plusieurs lecteurs (le premier garde la page sauf écart net)
POIDS = {}  # --poids=marge=0.5,... : réglages de l'arbitre à essayer
LECTURES = CACHE / 'lectures'  # lectures des autres homr : LECTURES/<lecteur>/<rang>/p<page>/scan.musicxml


def _relit(arg):
    from moteur import lecture
    x = arg
    try:
        return lecture.lire_musicxml(Path(x), 'omr', reprises=False)
    except Exception:  # noqa: BLE001
        return None


def ajoute(lecteur, jeu):
    """Lectures d'un autre homr (lit.sh, dans LECTURES/<lecteur>) ajoutées au cache du jeu."""
    pages = charge(jeu)
    fichiers = [LECTURES / lecteur / f"{p['chant']:03d}" / f"p{p['page']}" / 'scan.musicxml' for p in pages]
    a_lire = [str(x) for x in fichiers if x.exists() and x.stat().st_size]
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 4) - 2)) as ex:
        lus = dict(zip(a_lire, ex.map(_relit, a_lire)))
    for p, x in zip(pages, fichiers):
        if str(x) in lus:
            p['lus'][lecteur] = lus[str(x)]
    with open(CACHE / f'cache_{jeu}.pkl', 'wb') as f:
        pickle.dump(pages, f)
    print(lecteur, ':', len(lus), 'pages lues sur', len(pages))


def lit_page(p, post=None):
    """Lecture homr seul de la page après l'arbitre à un lecteur (comme lecture._homr_seul) ; post : règle à
    essayer en plus (fonction modèle -> modèle)."""
    from moteur import arbitre, cles_image
    if LECTEURS:
        lus = {k: p['lus'].get(k) for k in LECTEURS if p['lus'].get(k)}
        if 'homr' in lus and REGLES['huit'] and not any(k == 'audiveris' for k in lus):
            e = encre(p)
            if e is not None:
                lus['homr'] = cles_image.octavie(lus['homr'], e)[0]
        poids = dict(arbitre.POIDS_3 if len(lus) > 2 else arbitre.POIDS, **POIDS)
        M, _ = arbitre.fusionne(lus, poids) if lus else (None, None)
        return post(M) if M is not None and post else M
    m = p['lus'].get(LECTEUR)
    if not m:
        return None
    if REGLES['huit']:
        e = encre(p)
        if e is not None:
            m = cles_image.octavie(m, e)[0]
    M, _ = arbitre.fusionne({'homr': m})
    if M is not None and post:
        M = post(M)
    return M


def compte(p, M):
    import banc_scans as B
    from eval_arbitre import complet, rythme, utile
    cp = B.compare_page(p['ref'], set(p['mesures']), M) if M else []
    return utile(cp), rythme(cp), complet(cp), cp


def mesure(jeu, post=None, detail=False, communes=()):
    """communes : autres lecteurs ; on ne compte alors que les pages lues par tous (comparaison à pages égales)."""
    pages = [p for p in charge(jeu) if all(k in p['lus'] for k in communes)]
    s = [0, 0, 0, 0]
    par_chant = {}
    for p in pages:
        M = lit_page(p, post)
        u, r, c, _ = compte(p, M)
        s[0] += p['notes']
        s[1] += u
        s[2] += r
        s[3] += c
        pc = par_chant.setdefault(p['chant'], [0, 0])
        pc[0] += p['notes']
        pc[1] += c
    n = max(1, s[0])
    print(f'{jeu}: {s[0]} notes | justes {s[1] / n:.2%} | hauteur et durée {s[2] / n:.2%} | '
          f'moins en trop {s[3] / n:.2%}')
    if detail:
        for k, (a, b) in sorted(par_chant.items()):
            print(f'  {k:3d} {b / max(1, a):7.2%} ({a})')
    return s, par_chant


def diag(jeu='reglage'):
    """Pertes de la mesure stricte, par cause : note de la vérité non retrouvée (hauteur), durée fausse, en trop ;
    et ce qu'Audiveris retrouvait là où homr perd."""
    assert jeu == 'reglage', 'diagnostic sur le réglage seulement'
    pages = charge(jeu)
    tot = {'notes': 0, 'manquees': 0, 'duree': 0, 'en_trop': 0, 'portees_vides': 0, 'notes_portees_vides': 0}
    for p in pages:
        M = lit_page(p)
        _, _, _, cp = compte(p, M)
        tot['notes'] += p['notes']
        for x in cp:
            tot['manquees'] += x['notes'] - x['hauteur']
            tot['duree'] += x['hauteur'] - x['rythme']
            tot['en_trop'] += x['en_trop']
            if x['lue'] is None:
                tot['portees_vides'] += 1
                tot['notes_portees_vides'] += x['notes']
    n = tot['notes']
    print({k: (v, f'{v / n:.1%}') for k, v in tot.items()})


if __name__ == '__main__':
    cmd = sys.argv[1]
    jeu = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith('-') and '=' not in sys.argv[2] else 'reglage'
    if cmd == 'prepare':
        prepare(jeu)
        encres(jeu)
    elif cmd == 'mesure':
        communes = ()
        for a in sys.argv[2:]:
            if a.startswith('--lecteur='):
                LECTEUR = a.split('=', 1)[1]
            elif a.startswith('--lecteurs='):
                LECTEURS = tuple(a.split('=', 1)[1].split(','))
            elif a.startswith('--poids='):
                POIDS.update({k: float(v) for k, v in (x.split(':') for x in a.split('=', 1)[1].split(','))})
            elif a.startswith('--communes='):
                communes = tuple(a.split('=', 1)[1].split(','))
            elif '=' in a:
                k, v = a.split('=')
                REGLES[k] = bool(int(v))
        mesure(jeu, detail='--detail' in sys.argv, communes=communes)
    elif cmd == 'ajoute':
        ajoute(sys.argv[3], jeu)
    elif cmd == 'diag':
        diag(jeu)
