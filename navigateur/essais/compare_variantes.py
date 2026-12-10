"""Deux rendus navigateur d'un même projet sont-ils identiques au bit près ? (chantier 07b : remède à la mémoire du
processus GPU, qui ne doit pas toucher au son)

  python -X utf8 navigateur/essais/compare_variantes.py <projet> <variante A> <variante B>
Compare les lignes brutes (.f32) déposées dans livraisons/04/synthese/<projet>/<variante>/ : écart maximal et
nombre d'échantillons différents. Code 1 si une ligne diffère ou manque.
"""
import sys
from pathlib import Path

import numpy as np

SYNTH = Path(__file__).resolve().parents[2] / 'livraisons' / '04' / 'synthese'


def main(projet, a, b):
    da, db = SYNTH / projet / a, SYNTH / projet / b
    fa = sorted(f.name for f in da.glob('*.f32'))
    ok = bool(fa) and fa == sorted(f.name for f in db.glob('*.f32'))
    for f in fa:
        x = np.fromfile(da / f, np.float32)
        y = np.fromfile(db / f, np.float32) if (db / f).exists() else np.zeros(0, np.float32)
        if x.shape != y.shape:
            print(f'{f} : longueurs {x.size} / {y.size}')
            ok = False
            continue
        n = int(np.sum(x != y))
        print(f'{f} : {x.size} échantillons, {n} différents, écart max {float(np.max(np.abs(x - y))) if n else 0:.3g}')
        ok &= n == 0
    print('identiques' if ok else 'DIFFÉRENTS')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:4]))
