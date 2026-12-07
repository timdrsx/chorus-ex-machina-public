"""Empreinte d'une lecture vectorielle : les chiffres de essais/eval_vect.py plus une empreinte des notes lues.

Sert à comparer la lecture native (CPython) et la lecture dans le navigateur (Pyodide) : même fiabilité, mêmes
notes. Les nombres à virgule sont arrondis (1e-3) avant l'empreinte : seule la musique compte, pas le dernier bit.

Natif (depuis la racine, 3 processus) :
  .venv/Scripts/python.exe -X utf8 navigateur/faisabilite/lecture_empreinte.py livraisons/04/lecture_natif.json
"""
import hashlib
import json
import os
import sys
import time
from fractions import Fraction as F

for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
import eval_vect  # noqa: E402
from moteur import vectoriel as V  # noqa: E402


def canon(x):
    if isinstance(x, float):
        return round(x, 3)
    if isinstance(x, F):
        return str(x)
    if isinstance(x, dict):
        return {str(k): canon(v) for k, v in sorted(x.items(), key=lambda kv: str(kv[0]))}
    if isinstance(x, (list, tuple)):
        return [canon(v) for v in x]
    if isinstance(x, (set, frozenset)):
        return sorted(canon(v) for v in x)
    if hasattr(x, 'item'):  # valeur numpy
        return canon(x.item())
    return x


def sha(x):
    return hashlib.sha1(json.dumps(canon(x), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def empreinte(x):
    t = time.time()
    info = eval_vect._evalue(x)
    try:
        m = V.lire_modele(x['f'])
        if m:
            info['sha_notes'] = sha([[(n['t'], n['dur'], n['pitch'], n.get('paroles')) for n in p['notes']]
                                     for p in m['portees']])
            info['sha_tout'] = sha({'mesures': [{k: v for k, v in mm.items() if k not in ('ytop',)}
                                                for mm in m['mesures']],
                                    'portees': m['portees'], 'tempos': m['tempos'], 'alertes': m['alertes']})
            info['notes'] = sum(len(p['notes']) for p in m['portees'])
    except Exception as e:  # noqa: BLE001
        info['erreur_empreinte'] = f'{type(e).__name__}: {e}'
    info['secondes'] = round(time.time() - t, 1)
    return info


def fichiers():
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    return [x for x in inv if x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12]


if __name__ == '__main__':
    from concurrent.futures import ProcessPoolExecutor
    fs = fichiers()
    t0 = time.time()
    with ProcessPoolExecutor(int(os.environ.get('PROCESSUS', '3'))) as ex:
        res = list(ex.map(empreinte, fs, chunksize=1))
    os.makedirs(os.path.dirname(sys.argv[1]), exist_ok=True)
    json.dump(res, open(sys.argv[1], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'{len(res)} PDF en {time.time() - t0:.0f} s')
