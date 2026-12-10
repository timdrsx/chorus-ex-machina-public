"""Banc des pupitres d'un scan lu par homr seul, page à page (chantier 07, pupitres des scans).

Faux scans de plusieurs pages (essais/banc_scans.json, banc_scans_controle.json) lus comme sur le site : homr sur
chaque page (avec la place des notes, pageNNN.positions.json), noms des pupitres lus dans la marge
(lecture._noms_page), pages mises bout à bout (lecture._assemble), parties regroupées, structure de l'étape 2
(lignes.structure_auto). Vérité : les pupitres chantés du PDF numérique (lecteur vectoriel, même structure_auto).

Mesure : pupitres de la vérité (Soprano, Alto, Ténor, Basse : motifs de campagne.PUPITRES) retrouvés par le nom d'une
portée chantée lue, et pupitres lus qui ne sont pas dans la vérité. --rang assemble les pages par rang (comme avant
le chantier) pour comparer.

Usage : python -X utf8 essais/banc_pupitres_homr.py prepare [controle] [-j=3]   (homr : ~1 min par page)
        python -X utf8 essais/banc_pupitres_homr.py mesure [controle] [--rang] [--detail] [--sortie=f.json]
Le contrôle n'est que mesuré (règles du projet) ; --detail n'est permis qu'au réglage.
Cache : livraisons/07p/faux/<jeu>/<rang>/ (omr/homr/pageNNN.*, noms.json, verite.json).
"""
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
os.environ.setdefault('CHORUS_SCANS', 'homr')
sys.path.insert(0, os.environ.get('CHORUS_APPLI') or str(RACINE / 'appli'))
sys.path.insert(0, str(ICI))
os.chdir(RACINE)
from moteur import lecture, lignes  # noqa: E402

import campagne as C  # noqa: E402

CACHE = RACINE / 'livraisons' / '07p' / 'faux'
BANCS = {'reglage': ICI / 'banc_scans.json', 'controle': ICI / 'banc_scans_controle.json'}


def chants(jeu):
    R = json.loads(BANCS[jeu].read_text(encoding='utf-8'))
    out = []
    for rang, r in enumerate(R):
        pages = [p for p in r['pages'] if 'xml' in p['lecteurs'].get('homr', {})]
        if len(pages) > 1:
            out.append((rang, r, pages))
    return out


def pupitres(partition):
    """Pupitres (motifs de campagne.PUPITRES) des portées chantées de structure_auto."""
    out = set()
    for s in lignes.structure_auto(partition):
        if not s['chante']:
            continue
        for pu in s['pupitres']:
            p = C.pupitre_audio(pu['nom'])
            if p:
                out.add(p)
    return sorted(out)


def prepare_chant(args):
    rang, r, pages, jeu = args
    d = CACHE / jeu / f'{rang:03d}'
    if (d / 'noms.json').exists() and (d / 'verite.json').exists():
        return 0
    try:
        out = d / 'omr'
        shutil.rmtree(d, ignore_errors=True)
        (out / 'homr').mkdir(parents=True)
        for k, p in enumerate(pages, 1):
            png = Path(p['lecteurs']['homr']['xml']).with_suffix('.png')
            shutil.copy(RACINE / png, out / 'homr' / f'page{k:03d}.png')
        lecture._homr_seul(out, len(pages))
        noms = {k: {f'{v},{n}': nom for (v, n), nom in lecture._noms_page(out, k).items()}
                for k in range(1, len(pages) + 1)}
        (d / 'noms.json').write_text(json.dumps(noms, ensure_ascii=False), encoding='utf-8')
        with tempfile.TemporaryDirectory() as t:
            verite = pupitres(lecture.lire(RACINE / r['f'], Path(t)))
        (d / 'verite.json').write_text(json.dumps({'f': r['f'], 'pupitres': verite}, ensure_ascii=False),
                                       encoding='utf-8')
        return len(pages)
    except Exception:  # noqa: BLE001
        (d / 'erreur.txt').parent.mkdir(parents=True, exist_ok=True)
        (d / 'erreur.txt').write_text(traceback.format_exc(), encoding='utf-8')
        return 0


def par_rang():
    """Témoin : l'assemblage d'avant, portées alignées par rang et chœur serré non réparti."""
    aligne = lecture._aligne_pages
    lecture._aligne_pages = lambda lignes, page: aligne([None] * len(lignes), [None] * len(page))
    lecture._entrees_page = lambda cles, noms_lignes: [(k, 0, 1, c) for k, c in enumerate(cles)]


def mesure_chant(args):
    rang, jeu, temoin = args
    if temoin:
        par_rang()
    d = CACHE / jeu / f'{rang:03d}'
    if not (d / 'verite.json').exists():
        return None
    noms = {int(k): {tuple(int(x) for x in c.split(',')): n for c, n in v.items()}
            for k, v in json.loads((d / 'noms.json').read_text(encoding='utf-8')).items()}
    lus = [(k, d / 'omr' / 'homr' / f'page{k:03d}.musicxml') for k in sorted(noms)]
    lus = [(k, x) for k, x in lus if x.exists() and lecture._lit_omr(x) is not None]
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        lu = lecture.regroupe_parties(lecture._assemble(lus, t / 'homr_seul.musicxml', noms=noms), t / 'lu.musicxml')
        lus_p = pupitres(lecture.lire_musicxml(lu, 'PDF (reconnaissance optique)'))
    v = json.loads((d / 'verite.json').read_text(encoding='utf-8'))
    nommes = sum(1 for k in noms for _ in noms[k].values())
    return {'rang': rang, 'f': v['f'], 'verite': v['pupitres'], 'lus': lus_p, 'pages': len(lus), 'portees_nommees': nommes}


if __name__ == '__main__':
    quoi = sys.argv[1] if len(sys.argv) > 1 else 'mesure'
    jeu = 'controle' if 'controle' in sys.argv[2:] else 'reglage'
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], '1') for a in sys.argv[2:] if a.startswith('--'))
    j = int(next((a[3:] for a in sys.argv[2:] if a.startswith('-j=')), '3'))
    t0 = time.time()
    if quoi == 'prepare':
        L = chants(jeu)
        with ProcessPoolExecutor(j) as ex:
            n = sum(ex.map(prepare_chant, [(rang, r, p, jeu) for rang, r, p in L]))
        print(f'{jeu} : {len(L)} chants, {n} pages lues ({time.time() - t0:.0f} s)')
        sys.exit(0)
    if opts.get('detail') and jeu == 'controle':
        sys.exit('--detail : réglage seulement (on ne regarde pas les fichiers du contrôle un par un)')
    with ProcessPoolExecutor(j) as ex:
        res = [x for x in ex.map(mesure_chant, [(rang, jeu, bool(opts.get('rang'))) for rang, _, _ in chants(jeu)]) if x]
    tv = sum(len(x['verite']) for x in res)
    tr = sum(len(set(x['verite']) & set(x['lus'])) for x in res)
    trop = sum(len(set(x['lus']) - set(x['verite'])) for x in res)
    complets = sum(1 for x in res if set(x['verite']) <= set(x['lus']))
    if opts.get('detail'):
        for x in res:
            if set(x['verite']) != set(x['lus']):
                print(f"{x['rang']:3d} {x['f'][:60]:60s} vérité {x['verite']} lus {x['lus']}")
    print(f"{jeu}{' (par rang)' if opts.get('rang') else ''} : {len(res)} chants ; pupitres de la vérité retrouvés "
          f"par leur nom {tr} / {tv} ; chants complets {complets} / {len(res)} ; pupitres lus en trop {trop} "
          f"({time.time() - t0:.0f} s)")
    if opts.get('sortie'):
        Path(opts['sortie']).write_text(json.dumps({'jeu': jeu, 'rang': bool(opts.get('rang')), 'retrouves': tr,
                                                    'verite': tv, 'trop': trop, 'complets': complets,
                                                    'chants': res}, ensure_ascii=False, indent=1), encoding='utf-8')
