"""Ce qu'une règle de lecture des accolades, des noms de pupitres ou des tessitures change sur les PDF numériques de la
base : pour chaque PDF, fiabilité, notes, portées et pistes proposées, dans deux versions du moteur.

    python -X utf8 essais/compare_noms_pdf.py <appli d'avant> <appli d'après> [sortie.json]   # ~2 x eval_vect.py
    python -X utf8 essais/compare_noms_pdf.py <sortie.json> <appli d'après>                  # « avant » déjà lu

Réglage : PDF par PDF. Contrôle : totaux seulement (règle 2 du projet)."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

UN = r"""
import sys, json, hashlib
sys.path.insert(0, sys.argv[1])
from moteur import vectoriel as V, lignes as L
for f in sys.stdin.read().splitlines():
    try:
        m = V.lire_modele(f)
        if not m:
            r = None
        else:
            s = L.structure_auto(m)
            n = sorted((str(x['t']), x['pitch'], str(x['dur'])) for p in m['portees'] for x in p['notes'])
            r = {'fiab': V.fiabilite(m), 'notes': len(n), 'empreinte': hashlib.md5(repr(n).encode()).hexdigest(),
                 'mesures': len(m['mesures']), 'paroles': sum(1 for p in m['portees'] for x in p['notes'] if x['paroles']),
                 'portees': [[p['nom'], p['cle'], bool(p.get('accolade')), len(p['notes'])] for p in m['portees']],
                 'pistes': [x for e in s if e['chante'] for x in L.lignes_de(e)]}
    except Exception as e:
        r = {'erreur': f'{type(e).__name__}: {e}'}
    print('@@' + json.dumps([f, r]), flush=True)
"""


def lit(appli, fichiers, coeurs):
    def lot(k):
        env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
        r = subprocess.run([sys.executable, '-X', 'utf8', '-c', UN, appli], input='\n'.join(fichiers[k::4 * coeurs]),
                           capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)
        return [json.loads(x[2:]) for x in r.stdout.splitlines() if x.startswith('@@')]
    with ThreadPoolExecutor(coeurs) as ex:
        return dict(x for y in ex.map(lot, range(4 * coeurs)) for x in y)


def main():
    sys.path.insert(0, 'essais')
    from jeux import jeu
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    fichiers = [x['f'] for x in inv if x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12]
    n = max(1, (os.cpu_count() or 2) - 1)
    # (un .json : l'« avant » d'une comparaison déjà faite, pour ne relire que la nouvelle version)
    a, b = (json.load(open(x, encoding='utf-8'))[0] if x.endswith('.json') else lit(x, fichiers, n) for x in sys.argv[1:3])
    if len(sys.argv) > 3:
        json.dump([a, b], open(sys.argv[3], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('PDF lus :', len(a), len(b), 'sur', len(fichiers))
    for j in ('reglage', 'controle'):
        fs = [f for f in fichiers if jeu(f) == j]
        g = lambda d, f, c: (d.get(f) or {}).get(c) or 0  # noqa: E731
        print(f"{j} : ≥ 98 % {sum(g(a, f, 'fiab') >= .98 for f in fs)} -> {sum(g(b, f, 'fiab') >= .98 for f in fs)}, "
              f"paroles {sum(g(a, f, 'paroles') for f in fs)} -> {sum(g(b, f, 'paroles') for f in fs)}, "
              f"notes changées {sum(g(a, f, 'empreinte') != g(b, f, 'empreinte') for f in fs)}, "
              f"pistes changées {sum(g(a, f, 'pistes') != g(b, f, 'pistes') for f in fs)}, "
              f"erreurs {sum('erreur' in (a.get(f) or {}) for f in fs)} -> {sum('erreur' in (b.get(f) or {}) for f in fs)}")
        if j == 'controle':
            continue
        for f in fs:
            x, y = a.get(f) or {}, b.get(f) or {}
            if x != y:
                print('\n' + f[-80:])
                for c in ('erreur', 'fiab', 'notes', 'mesures', 'paroles', 'pistes', 'portees'):
                    if x.get(c) != y.get(c):
                        print(f'   {c} : {x.get(c)}\n      -> {y.get(c)}')


if __name__ == '__main__':
    main()
