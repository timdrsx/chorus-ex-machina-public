"""Téléchargement réduit de moitié : poids stockés en float16, remis en float32 au chargement (Cast). Le calcul reste en
float32 (onnxruntime replie les Cast de poids constants à l'ouverture) ; seule la précision des poids change.
Mesure l'écart dû à l'arrondi des poids (même bruit) et le compare à l'écart naturel Python / Python (ecart_python.py).

  navigateur/.outils/Scripts/python.exe -u navigateur/faisabilite/poids_fp16.py <fixture>
Écrit livraisons/04/modeles/{<banque>_acoustic,vocoder}_fp16.onnx (versions « sans hasard »).
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnx import TensorProto, helper, numpy_helper

M = Path('livraisons/04/modeles')
MIN = 1024  # petits tenseurs (constantes de forme, biais) laissés en float32


def en_fp16(src, dst):
    m = onnx.load(str(src))
    casts, garde = [], []
    for t in m.graph.initializer:
        a = numpy_helper.to_array(t)
        if t.data_type == TensorProto.FLOAT and a.size >= MIN:
            garde.append(numpy_helper.from_array(a.astype(np.float16), t.name + '__fp16'))
            casts.append(helper.make_node('Cast', [t.name + '__fp16'], [t.name], to=TensorProto.FLOAT))
        else:
            garde.append(t)
    del m.graph.initializer[:]
    m.graph.initializer.extend(garde)
    noeuds = casts + list(m.graph.node)
    del m.graph.node[:]
    m.graph.node.extend(noeuds)
    onnx.save(m, str(dst))
    return src.stat().st_size / 1e6, dst.stat().st_size / 1e6


def relatif(a, b):
    return float(np.abs(a - b).sum() / np.abs(b).sum())


def main(fixture):
    D = Path('livraisons/04/fixtures') / fixture
    man = json.loads((D / 'manifeste.json').read_text(encoding='utf-8'))
    lit = lambda nom, mm: np.fromfile(D / f'{nom}.bin', dtype=mm['dtype']).reshape(mm['shape'])  # noqa: E731
    res = {}
    for nom in (f"{man['banque']}_acoustic", 'vocoder'):
        res[nom] = dict(zip(('mo_fp32', 'mo_fp16'), (round(x, 1) for x in en_fp16(M / f'{nom}_sans_hasard.onnx',
                                                                                    M / f'{nom}_fp16.onnx'))))
    s32 = {n: ort.InferenceSession(str(M / f'{n}_sans_hasard.onnx'), providers=['CPUExecutionProvider']) for n in res}
    s16 = {n: ort.InferenceSession(str(M / f'{n}_fp16.onnx'), providers=['CPUExecutionProvider']) for n in res}
    ac = f"{man['banque']}_acoustic"
    for i, ph in enumerate(man['phrases']):
        feed = {k: lit(f'p{i}_a_{k}', mm) for k, mm in ph['acoustique'].items()}
        feed.update({mm['nom']: lit(f'p{i}_ba_{j}', mm) for j, mm in enumerate(ph['bruit_acoustique'].values())})
        m32, m16 = (s[ac].run(['mel'], feed)[0] for s in (s32, s16))
        vfeed = {'mel': m32, 'f0': lit(f'p{i}_v_f0', ph['vocodeur_f0'])}
        vfeed.update({mm['nom']: lit(f'p{i}_bv_{j}', mm) for j, mm in enumerate(ph['bruit_vocodeur'].values())})
        o32, o16 = (s['vocoder'].run(['waveform'], vfeed)[0] for s in (s32, s16))
        res.setdefault('phrases', []).append({'mel_relatif': round(relatif(m16, m32), 6),
                                              'onde_relatif': round(relatif(o16, o32), 6)})
    print(json.dumps(res))
    (Path('livraisons/04') / 'poids_fp16.json').write_text(json.dumps(res, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1])
