"""Banc du découpage en parties (module parties) sur les PDF numériques de la base.

Deux mesures, sur toute la base (réglage et contrôle) :
- messes complètes (VERITE, toutes du réglage) : parties trouvées contre la vérité (nom et page de début) ;
- toutes les autres pièces : un découpage trouvé est une fausse coupure (une pièce d'un seul tenant).
Les carnets (recueils de chants) ne comptent ni d'un côté ni de l'autre.

    python -X utf8 essais/banc_parties.py [N]     -> essais/banc_parties.json (hors git)
"""
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor

for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path.insert(0, 'appli')
from moteur import parties, vectoriel as V  # noqa: E402

sys.path.insert(0, 'essais')
from jeux import jeu  # noqa: E402

# messes complètes de la base (réglage) : [(nom, page où la partie commence)], relevé sur les pages
VERITE = {}  # à remplir avec ses propres fichiers


def evalue(f):
    try:
        m = V.lire_modele(f)
        if not m:
            return {'f': f, 'jeu': jeu(f), 'lu': False}
        t = parties.titres_pdf(f, m)
        page = {x['orig']: x['page'] for x in m['mesures']}
        trouve = [(p['nom'], page[p['de']]) for p in parties.detecte(m, t)]
        return {'f': f, 'jeu': jeu(f), 'lu': True, 'parties': trouve, 'titres': len(t)}
    except Exception as e:  # noqa: BLE001
        return {'f': f, 'jeu': jeu(f), 'lu': False, 'erreur': f'{type(e).__name__}: {e}',
                'trace': traceback.format_exc()[-400:]}


if __name__ == '__main__':
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    fichiers = [x['f'] for x in inv if x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12]
    for x in inv:  # les messes complètes, même longues
        if os.path.basename(x['f']) in VERITE and x['f'] not in fichiers:
            fichiers.append(x['f'])
    if len(sys.argv) > 1:
        fichiers = fichiers[:int(sys.argv[1])]
    if os.environ.get('CHORUS_ECHANTILLON'):  # un fichier sur k (échantillon fixe, essais/apres_fusion.py), messes gardées
        k = int(os.environ['CHORUS_ECHANTILLON'])
        fichiers = [f for i, f in enumerate(fichiers) if i % k == 0 or os.path.basename(f) in VERITE]
    t0 = time.time()
    with ProcessPoolExecutor(int(os.environ.get('EVAL_COEURS') or max(1, (os.cpu_count() or 2) - 1)),
                             max_tasks_per_child=1) as ex:
        res = list(ex.map(evalue, fichiers, chunksize=1))
    json.dump(res, open(os.environ.get('CHORUS_SORTIE') or 'essais/banc_parties.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    bilan = {}
    for r in res:
        nom = os.path.basename(r['f'])
        if 'carnet' in r['f'].lower() or not r['lu']:
            continue
        b = bilan.setdefault(r['jeu'], {'pieces': 0, 'fausses': [], 'messes': 0, 'parties': 0, 'justes': 0})
        if nom in VERITE:
            v = VERITE[nom]
            got = [tuple(x) for x in r['parties']]
            b['messes'] += 1
            b['parties'] += len(v)
            b['justes'] += sum(1 for x in v if x in got)
            print(f"{nom} : {sum(1 for x in v if x in got)}/{len(v)} justes, {len(got) - sum(1 for x in got if x in v)} "
                  f"en trop\n   vérité {v}\n   trouvé {got}")
        else:
            b['pieces'] += 1
            if r['parties']:
                b['fausses'].append((r['f'], r['parties']))
    for j, b in sorted(bilan.items()):
        print(f"{j} : messes {b['justes']}/{b['parties']} parties justes ; "
              f"pièces d'un seul tenant découpées à tort : {len(b['fausses'])}/{b['pieces']}")
        for f, p in b['fausses']:
            print('   ', f if j == 'reglage' else '(contrôle : fichier non montré)', p if j == 'reglage' else '')
    print(f'{time.time() - t0:.0f} s')
