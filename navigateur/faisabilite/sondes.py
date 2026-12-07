"""Cherche quel calcul du modèle acoustique diffère en WebGPU : copie du modèle « sans hasard » qui rend aussi des
tenseurs intermédiaires (sondes), leurs valeurs Python (processeur) sur une phrase de fixture, puis sondes.html les
recalcule dans le navigateur et compare.

  navigateur/.outils/Scripts/python.exe -u navigateur/faisabilite/sondes.py <fixture> <phrase> [indices de nœuds...]
Sans indices : quelques jalons (fin d'encodeur, condition, aux_mel, départ et fin de la diffusion).
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnx import helper

fix, phrase = sys.argv[1], int(sys.argv[2])
D = Path('livraisons/04/fixtures') / fix
man = json.loads((D / 'manifeste.json').read_text(encoding='utf-8'))
src = Path('livraisons/04/modeles') / f"{man['banque']}_acoustic_sans_hasard.onnx"
m = onnx.load(str(src))
types = {v.name: v.type.tensor_type.elem_type for v in onnx.shape_inference.infer_shapes(m).graph.value_info}
noeuds = list(m.graph.node)
idx = [int(x) for x in sys.argv[3:]] or [41, 685, 691, 739, 746, 772, 916, 930, 935]
noms = []
for i in idx:
    o = noeuds[i].output[0]
    if o not in [x.name for x in m.graph.output]:
        m.graph.output.append(helper.make_tensor_value_info(o, types.get(o, 1), None))
    noms.append(o)
dest = Path('livraisons/04/modeles') / f"{man['banque']}_acoustic_sondes.onnx"
onnx.save(m, str(dest))
ph = man['phrases'][phrase]


def lit(nom, mm):
    return np.fromfile(D / f'{nom}.bin', dtype=mm['dtype']).reshape(mm['shape'])


feed = {k: lit(f'p{phrase}_a_{k}', mm) for k, mm in ph['acoustique'].items()}
for j, mm in enumerate(ph['bruit_acoustique'].values()):
    feed[mm['nom']] = lit(f'p{phrase}_ba_{j}', mm)
s = ort.InferenceSession(str(dest), providers=['CPUExecutionProvider'])
sorties = [o.name for o in s.get_outputs()]
vals = dict(zip(sorties, s.run(None, feed)))
out = {'modele': '/livraisons/modeles/' + dest.name, 'phrase': phrase, 'sondes': []}
for i, n in zip(idx, noms):
    v = np.ascontiguousarray(vals[n])
    f = f'sonde_{i}'
    (D / f'{f}.bin').write_bytes(v.tobytes())
    out['sondes'].append({'noeud': i, 'op': noeuds[i].op_type, 'nom': n, 'fichier': f, 'dtype': str(v.dtype),
                          'shape': list(v.shape)})
(D / 'sondes.json').write_text(json.dumps(out, indent=1), encoding='utf-8')
print([(x['noeud'], x['op'], x['dtype'], x['shape']) for x in out['sondes']])
