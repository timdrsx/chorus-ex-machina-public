"""Vocodeur par morceaux pour les phrases longues (mémoire bornée), validé contre le vocodeur d'un bloc.

La source sinusoïdale du vocodeur (l_sin_gen) accumule la phase trame après trame (CumSum) : un morceau qui part
de la trame s doit partir de la phase où le bloc entier en est à s. On la calcule comme le modèle (avance par
trame f0 * 512 / 44100, ramenée dans [-0,5 ; 0,5[, cumulée, modulo 1), et on la donne au morceau par l'entrée de
phase de départ des harmoniques (vocoder.onnx sans ScatterND : prepare_modeles.py). Chaque morceau garde une marge
de part et d'autre (champ de vision des convolutions) dont on jette la sortie. synthese.mjs fait la même chose.

  navigateur/.outils/Scripts/python.exe -u navigateur/essais/vocodeur_morceaux.py [coeur] [marges...]
Compare, sur les premières phrases des fixtures (2 942 et 492 trames), le vocodeur d'un bloc au vocodeur par
morceaux ; l'étalon est l'écart naturel d'un tirage de bruit à l'autre (ecart_python.py : 0,0037 – 0,0041).
Pas de phrase plus longue : le vocodeur d'un bloc y dépasse le budget mémoire (≈ 0,4 Mo par trame en natif).
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

PHASES = '/generator/m_source/l_sin_gen/RandomUniform_output_0'
BRUIT = '/generator/m_source/l_sin_gen/RandomNormalLike_output_0'
HOP, SR = 512, 44100


def phases_depart(f0):
    """Phase (en tours) de la fondamentale au début de chaque trame, calculée comme l_sin_gen (float32)."""
    avance = (f0.astype(np.float32) / np.float32(SR)) * np.float32(HOP)
    w = np.fmod(avance + np.float32(0.5), np.float32(1)) - np.float32(0.5)
    cum = np.fmod(np.cumsum(w, dtype=np.float32), np.float32(1))
    return np.concatenate([[np.float32(0)], cum[:-1]]).astype(np.float32)


def par_morceaux(run, mel, f0, phases, bruit, coeur=1024, marge=32):
    """run(feed) -> onde [1, n*512]. mel [1,T,128], f0 [1,T], phases [1,1,9] (fondamentale à 0), bruit [1,T*512,9]."""
    T = f0.shape[1]
    depart = phases_depart(f0[0])
    h = np.arange(1, 10, dtype=np.float64)
    out = np.zeros((1, T * HOP), np.float32)
    for a in range(0, T, coeur):
        b = min(T, a + coeur)
        s, e = max(0, a - marge), min(T, b + marge)
        ph = np.mod(phases.astype(np.float64) + h * float(depart[s]), 1.0).astype(np.float32)
        y = run({'mel': mel[:, s:e], 'f0': f0[:, s:e], PHASES: ph, BRUIT: bruit[:, s * HOP:e * HOP]})
        out[:, a * HOP:b * HOP] = y[:, (a - s) * HOP:(b - s) * HOP]
    return out


def relatif(a, b):
    return float(np.abs(a - b).sum() / np.abs(b).sum())


if __name__ == '__main__':
    coeur = int(sys.argv[1]) if len(sys.argv) > 1 else 1024
    marges = [int(x) for x in sys.argv[2:]] or [0, 8, 16, 32, 64]
    so = ort.SessionOptions()
    so.intra_op_num_threads = 3
    s = ort.InferenceSession('livraisons/04/modeles/web/vocoder.onnx', so, providers=['CPUExecutionProvider'])
    run = lambda feed: s.run(['waveform'], feed)[0]  # noqa: E731
    rng = np.random.default_rng(7)
    cas = []
    for fix in ('laissez', 'locus'):
        D = Path('livraisons/04/fixtures') / fix
        man = json.loads((D / 'manifeste.json').read_text(encoding='utf-8'))
        for i, ph in enumerate(man['phrases'][:1]):
            lit = lambda n, m: np.fromfile(D / f'{n}.bin', dtype=m['dtype']).reshape(m['shape'])  # noqa: E731
            cas.append((f'{fix} p{i}', lit(f'p{i}_mel', ph['mel']), lit(f'p{i}_v_f0', ph['vocodeur_f0'])))
    res = []
    for nom, mel, f0 in cas:
        T = f0.shape[1]
        phases = rng.random((1, 1, 9), dtype=np.float32)
        phases[0, 0, 0] = 0
        bruit = rng.standard_normal((1, T * HOP, 9), dtype=np.float32)
        entier = run({'mel': mel, 'f0': f0, PHASES: phases, BRUIT: bruit})
        for marge in marges:
            y = par_morceaux(run, mel, f0, phases, bruit, coeur, marge)
            r = {'phrase': nom, 'trames': T, 'coeur': coeur, 'marge': marge, 'relatif': round(relatif(y, entier), 7),
                 'max': round(float(np.abs(y - entier).max()), 6)}
            res.append(r)
            print(json.dumps(r, ensure_ascii=False), flush=True)
    Path('livraisons/04/vocodeur_morceaux.json').write_text(json.dumps(res, ensure_ascii=False, indent=1),
                                                            encoding='utf-8')
