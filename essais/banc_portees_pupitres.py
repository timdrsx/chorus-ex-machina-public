"""Une portée par pupitre (`lignes.separe`) : les pistes doivent rester celles de la partition telle que lue.

    python -X utf8 essais/banc_portees_pupitres.py [n_fichiers]

Lit les PDF numériques de la base (un par processus), sépare les portées, et compare les pistes d'avant et d'après :
part des attaques (instant, hauteur, syllabe) retrouvées, mesures où elles diffèrent. Les fichiers qui s'écartent ne
sont nommés que pour le réglage. Les partitions lues sont gardées dans livraisons/portees_pupitres (~4 min la première fois,
quelques secondes ensuite ; relues quand un module du lecteur change). Vérifie aussi qu'aucune portée chantée n'a deux pupitres et qu'aucun pupitre n'a deux
portées."""
import hashlib
import json
import os
import pickle
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from jeux import jeu  # noqa: E402

from moteur import lignes, vectoriel  # noqa: E402


CACHE = Path('livraisons/portees_pupitres')
LECTEUR = ('vectoriel', 'texte_pdf', 'formes', 'lettres', 'etiquettes', 'texte_contours', 'pdf_vectoriel', 'fredonne',
           'voix_paroles')


def lit(f):
    h = hashlib.sha256(f.encode())
    for m in LECTEUR:
        h.update(Path(f'appli/moteur/{m}.py').read_bytes())
    c = CACHE / f'{h.hexdigest()[:24]}.pkl'
    if not c.exists():
        c.parent.mkdir(parents=True, exist_ok=True)
        c.write_bytes(pickle.dumps(vectoriel.lire_modele(f)))
    return pickle.loads(c.read_bytes())


def attaques(L):
    return Counter((k, e['t'], e['pitch'], e.get('texte'), e['mesure']) for k, x in L.items() for e in x['evts']
                   if e['pitch'] is not None)


def durees(L):
    return Counter((k, e['t'], e['pitch'], e['dur'], e['mesure']) for k, x in L.items() for e in x['evts']
                   if e['pitch'] is not None)


def compare(f):
    r = {'f': f, 'jeu': jeu(f)}
    try:
        part = lit(f)
        if not part or not any(p['notes'] for p in part['portees']):
            return dict(r, vide=True)
        avant = lignes.structure_auto(part)
        neuve, st = lignes.separe(part)
        r['separee'] = neuve is not part
        A, B = lignes.toutes(part, avant), lignes.toutes(neuve, st)
        noms = [pu['nom'] for s in st if s['chante'] for pu in s['pupitres']]
        r['une_par_pupitre'] = len(noms) == len(set(noms)) == sum(1 for s in st if s['chante'])
        r['noms'] = sorted(A) == sorted(B)
        a, b, da, db = attaques(A), attaques(B), durees(A), durees(B)
        r['notes'], r['perdues'], r['ajoutees'] = sum(a.values()), sum((a - b).values()), sum((b - a).values())
        r['durees'] = sum((da - db).values())
        r['mesures'] = sorted({x[4] for x in (a - b) + (b - a)})
        r['ex'] = [str(x) for x in list((a - b))[:4]] + ['->'] + [str(x) for x in list((b - a))[:4]]
    except Exception as e:  # noqa: BLE001
        import traceback
        r['erreur'] = traceback.format_exc()[-500:] or str(e)
    return r


if __name__ == '__main__':
    t0 = time.time()
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    fichiers = [x for x in inv if x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12]
    fichiers = [x['f'] for x in sorted(fichiers, key=lambda x: -x['pages'])][:int(sys.argv[1]) if len(sys.argv) > 1 else None]
    with ProcessPoolExecutor(int(os.environ.get('EVAL_COEURS', os.cpu_count()))) as ex:
        R = list(ex.map(compare, fichiers, chunksize=2))
    for j in ('reglage', 'controle'):
        rs = [r for r in R if r['jeu'] == j]
        s = [r for r in rs if r.get('separee')]
        n = sum(r['notes'] for r in s) or 1
        p = sum(r['perdues'] for r in s)
        print(f"{j} : {len(rs)} PDF, {len(s)} séparés, {sum('erreur' in r for r in rs)} erreurs ; attaques de pistes "
              f"identiques {100 * (1 - p / n):.2f} % ({p} perdues, {sum(r['ajoutees'] for r in s)} ajoutées sur {n}), "
              f"durées changées {sum(r['durees'] for r in s)}, PDF aux pistes identiques "
              f"{sum(not r['perdues'] and not r['ajoutees'] for r in s)}/{len(s)}, "
              f"portées à revoir {sum(not r['une_par_pupitre'] or not r['noms'] for r in s)}")
    json.dump([r if r['jeu'] == 'reglage' else {k: v for k, v in r.items() if k not in ('ex', 'mesures', 'f')} for r in R],
              open('essais/banc_portees_pupitres.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for r in sorted((r for r in R if r['jeu'] == 'reglage'), key=lambda r: -r.get('perdues', 0))[:14]:
        if r.get('perdues') or r.get('ajoutees') or 'erreur' in r:
            print(r['f'][-60:], r.get('perdues'), r.get('ajoutees'), r.get('notes'), r.get('mesures', [])[:8],
                  r.get('erreur') or r['ex'])
    print(f'{time.time() - t0:.0f} s')
