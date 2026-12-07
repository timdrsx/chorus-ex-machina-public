"""Lecture vectorielle de tous les PDF numériques de la base : fiabilité (mesures justes) par logiciel."""
import json
import os
import sys
import time
import traceback
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F

# un PDF par cœur : chaque processus calcule sur un seul fil (sinon numpy en lance un par cœur dans chacun)
for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path.insert(0, 'appli')
from moteur import vectoriel as V  # noqa: E402

sys.path.insert(0, 'essais')
from jeux import jeu  # noqa: E402


def evalue(x):
    t = time.time()
    info = _evalue(x)
    info['secondes'] = round(time.time() - t, 1)
    return info


def _evalue(x):
    try:
        m = V.lire_modele(x['f'])
        f = V.fiabilite(m) if m else None
        return {'f': x['f'], 'genre': x['genre'], 'jeu': jeu(x['f']), 'fiab': f, 'mesures': len(m['mesures']) if m else 0,
                'portees': len(m['portees']) if m else 0,
                # têtes présentes sur les pages mais absentes de la lecture : musique perdue sans alerte
                'perdues': 1 - sum(len(p['notes']) for p in m['portees']) / max(1, m['tetes_vues']) if m else None,
                # mesures (hors première et dernière) dont la durée lue contredit le chiffrage : invisibles dans fiab
                'hors_chiffrage': sum(1 for x_ in m['mesures'][1:-1] if F(x_['duree']) != F(4 * x_['ts'][0], x_['ts'][1]))
                if m and m['mesures'] and 'ts' in m['mesures'][0] else None,
                'paroles': sum(1 for p in m['portees'] for n in p['notes'] if n['paroles']) if m else 0,
                # changements de tempo progressifs tirés des « rit. », « accel. » écrits (module agogique)
                'rampes': [[str(t['t']), t['qpm'], t.get('qpm_fin')] for t in m['tempos'] if t.get('progressif')]
                if m else [],
                # tempos écrits lus (« ♩ = 90 », chantier N ; banc_tempo.py les compare au texte du PDF)
                'tempos': [[str(t['t']), t['qpm']] for t in m['tempos'] if not t.get('deduit')] if m else []}
    except Exception as e:  # noqa: BLE001
        return {'f': x['f'], 'genre': x['genre'], 'jeu': jeu(x['f']), 'fiab': None, 'erreur': f'{type(e).__name__}: {e}',
                'trace': traceback.format_exc()[-400:]}


if __name__ == '__main__':
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    fichiers = [x for x in inv if x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12]
    if len(sys.argv) > 1:
        fichiers = fichiers[:int(sys.argv[1])]
    t0 = time.time()
    # un PDF par processus, sur tous les cœurs ; les gros d'abord pour ne pas finir sur un seul
    ordre = sorted(range(len(fichiers)), key=lambda i: -fichiers[i]['pages'])
    # EVAL_COEURS : moins de processus sur une machine partagée (chacun peut prendre plusieurs centaines de Mo) ;
    # un processus neuf par PDF : après un PDF en contours, un processus réutilisé mourait parfois à la tâche suivante
    # (BrokenProcessPool, WinError 6 dans le sémaphore de sa file)
    with ProcessPoolExecutor(int(os.environ.get('EVAL_COEURS') or max(1, (os.cpu_count() or 2) - 1)),
                             max_tasks_per_child=1) as ex:
        lus = dict(zip(ordre, ex.map(evalue, [fichiers[i] for i in ordre], chunksize=1)))
    res = [lus[i] for i in range(len(fichiers))]
    par = defaultdict(list)
    for info in res:
        par[info['genre']].append(info)
    json.dump(res, open(os.environ.get('CHORUS_SORTIE') or 'essais/eval_vect.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'{len(res)} PDF en {time.time() - t0:.0f} s')
    for g, l in sorted(par.items()):
        fs = [i['fiab'] for i in l if i['fiab'] is not None]
        err = sum(1 for i in l if 'erreur' in i)
        nul = sum(1 for i in l if i['fiab'] is None and 'erreur' not in i)
        print(f'{g:28s} {len(l):3d} PDF | erreurs {err:2d} | illisibles {nul:2d} | ≥98% {sum(f >= 0.98 for f in fs):3d} | '
              f'90-98% {sum(0.9 <= f < 0.98 for f in fs):3d} | 70-90% {sum(0.7 <= f < 0.9 for f in fs):3d} | <70% {sum(f < 0.7 for f in fs):3d}')
    for j in ('reglage', 'controle'):
        l = [i for i in res if i['jeu'] == j]
        fs = [i['fiab'] for i in l if i['fiab'] is not None]
        print(f"jeu {j:9s} {len(l):3d} PDF | illisibles {len(l) - len(fs):2d} | ≥98% {sum(f >= 0.98 for f in fs):3d} "
              f"({sum(f >= 0.98 for f in fs) / max(1, len(l)):.0%}) | lus sans paroles "
              f"{sum(1 for i in l if i['fiab'] is not None and not i.get('paroles'))}")
    lp = sorted((i for i in res if (i.get('perdues') or 0) > 0.05), key=lambda i: -i['perdues'])
    print(f'PDF ayant perdu plus de 5 % de leurs têtes : {len(lp)}')
