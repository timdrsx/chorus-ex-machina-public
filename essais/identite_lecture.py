"""Preuve d'identité : empreinte exacte de tout ce que l'appli tire de chaque PDF numérique de la base.

Une optimisation ne doit pas changer un seul résultat. Les bancs mesurent des taux ; ici, on compare tout, au bit près :
modèle lu, partition, structure, réglages, portées séparées, lignes, instruments, fichiers MusicXML (pupitres, édition),
places des mesures, phonèmes et tâches de synthèse, parties d'une messe comprises.

    python -X utf8 essais/identite_lecture.py avant.json          # avec l'ancien code
    python -X utf8 essais/identite_lecture.py apres.json          # avec le nouveau
    python -X utf8 essais/identite_lecture.py avant.json apres.json   # compare : code 1 au premier écart
Option --n=40 : un échantillon. Aucun détail par fichier du contrôle n'est affiché (compte seulement). ~2 min dans WSL.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from pathlib import Path

for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path[:0] = ['appli', 'essais']


def ecrit(x, h):
    """Toute la valeur, types compris (un float de NumPy n'est pas un float), dans l'empreinte h."""
    if isinstance(x, dict):
        h.update(b'{')
        for k, v in x.items():
            ecrit(k, h)
            ecrit(v, h)
        h.update(b'}')
    elif isinstance(x, (list, tuple)):
        h.update(type(x).__name__.encode())
        for v in x:
            ecrit(v, h)
        h.update(b']')
    elif isinstance(x, (set, frozenset)):
        h.update(('ens' + repr(sorted(map(repr, x)))).encode())
    elif type(x).__module__ == 'numpy' and hasattr(x, 'tobytes'):
        h.update(f'{type(x).__name__}{x.dtype}{x.shape}'.encode() + x.tobytes())
    elif x is None or isinstance(x, (str, int, float, bytes, Fraction)):
        h.update(f'{type(x).__name__}:{x!r};'.encode('utf-8', 'surrogatepass'))
    else:
        h.update(type(x).__name__.encode())
        ecrit({k: getattr(x, k) for k in sorted(getattr(x, '__slots__', None) or vars(x))}, h)


def empreinte(x):
    h = hashlib.sha1()
    ecrit(x, h)
    return h.hexdigest()[:16]


def fichier(f, ident):
    """Texte d'un fichier écrit par l'appli, sans ce qui change à chaque passe (date, identifiants tirés au hasard)."""
    if not f.exists():
        return None
    t = f.read_text(encoding='utf-8').replace(ident, 'ID')
    t = re.sub(r'<encoding-date>[^<]*</encoding-date>', '', t)
    ids = {}
    t = re.sub(r'"([PI][0-9a-f]{32})"', lambda m: ids.setdefault(m[1], f'"id{len(ids)}"'), t)
    return re.sub(r'"cree": "[^"]*"', '', t)


def projet(P, out, nom=''):
    out[nom + 'statut'] = P.etat['statut']
    if P.etat['statut'] != 'pret':
        out[nom + 'erreur'] = str(P.etat.get('erreur'))
        return
    ident = P.etat.get('parent') or P.id
    out[nom + 'partition'] = empreinte(P.partition)
    out[nom + 'lignes'] = empreinte(P.lignes())
    out[nom + 'instruments'] = empreinte(P.instruments())
    out[nom + 'resume'] = empreinte(json.loads(re.sub(r'"cree": "[^"]*"', '"cree": ""', json.dumps(
        P.resume(), default=str).replace(ident, 'ID'))))
    out[nom + 'boites'] = empreinte(P.boites())
    tmap, ts = P.taches(1.0)
    out[nom + 'taches'] = empreinte([tmap.cle(), ts])
    P.edition()
    for f in ('etat.json', 'controle.musicxml', 'edition.musicxml', 'separe.musicxml'):
        out[nom + f] = empreinte(fichier(P.dir / f, ident))
    for k, E in enumerate(P.enfants()):
        projet(E, out, f'{nom}p{k + 1}/')


def un(f):
    from moteur import lecture, projet as mprojet, vectoriel
    out = {}

    def sans_omr(*a, **k):
        raise lecture.ErreurLecture('scan : hors de ce banc')
    lecture.omr = sans_omr
    t = time.perf_counter()
    # processus neuf par PDF : la mesure du temps comprend les chargements (bibliothèques de formes, lexiques), comme
    # au premier PDF lu par l'appli
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):
        try:
            out['modele'] = empreinte(vectoriel.lire_modele(f))
        except Exception as e:  # noqa: BLE001
            out['modele'] = f'{type(e).__name__}: {e}'
        mprojet.RACINE = Path(d)
        P = mprojet.Projet.creer('partition.pdf', Path(f).read_bytes())
        t1 = time.perf_counter()
        P.lire()
        lire = time.perf_counter() - t1
        projet(P, out)
    return {'f': f.replace('\\', '/'), 'secondes': round(time.perf_counter() - t, 2), 'lire': round(lire, 2), 'sorties': out}


def compare(a, b):
    from jeux import jeu
    A, B = ({x['f']: x for x in json.load(open(f, encoding='utf-8'))} for f in (a, b))
    pire = 0
    for j in ('reglage', 'controle'):
        fs = [f for f in A if f in B and jeu(f) == j]
        ecarts = {f: [k for k in {**A[f]['sorties'], **B[f]['sorties']} if A[f]['sorties'].get(k) != B[f]['sorties'].get(k)]
                  for f in fs}
        ecarts = {f: v for f, v in ecarts.items() if v}
        pire += len(ecarts)
        print(f"{j:9s} {len(fs)} PDF, {sum(len(A[f]['sorties']) for f in fs)} sorties comparées, PDF différents : {len(ecarts)} | "
              f"lecture {sum(A[f]['lire'] for f in fs):.0f} -> {sum(B[f]['lire'] for f in fs):.0f} s de calcul")
        if j == 'reglage':
            for f, v in list(ecarts.items())[:15]:
                print('   ', f[-70:], v[:8])
    return 1 if pire or set(A) != set(B) else 0


def main():
    fs = [x for x in sys.argv[1:] if not x.startswith('--')]
    if len(fs) == 2:
        sys.exit(compare(*fs))
    n = next((int(x[4:]) for x in sys.argv if x.startswith('--n=')), 0)
    if os.environ.get('PYTHONHASHSEED') != '0':  # l'ordre d'un ensemble ne doit pas dépendre du tirage
        import subprocess
        sys.exit(subprocess.run([sys.executable, '-X', 'utf8', *sys.argv], env={**os.environ, 'PYTHONHASHSEED': '0'}).returncode)
    inv = [x for x in json.load(open('essais/inventaire.json', encoding='utf-8'))
           if x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12]
    inv.sort(key=lambda x: -x['pages'])
    l = [x['f'].replace('\\', '/') for x in inv]
    if n:
        l = l[::max(1, len(l) // n)][:n]
    t = time.time()
    with ProcessPoolExecutor(int(os.environ.get('EVAL_COEURS') or max(1, (os.cpu_count() or 2) - 1)),
                             max_tasks_per_child=1) as ex:
        res = list(ex.map(un, l))
    json.dump(res, open(fs[0], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f"{len(res)} PDF en {time.time() - t:.0f} s ; lecture {sum(x['lire'] for x in res):.0f} s de calcul")


if __name__ == '__main__':
    main()
