"""Petits modèles tirés du modèle acoustique, pour isoler un calcul faux en WebGPU (mini_webgpu.html les rejoue).

  navigateur/.outils/Scripts/python.exe -u navigateur/faisabilite/mini_webgpu.py <fixture> <phrase> <cas>
Cas :
  debut     : les 44 premiers nœuds du modèle (plongements des phonèmes, des durées et des langues) ;
  n0-41     : le sous-graphe qui mène aux sorties des nœuds 0 et 41 (indices séparés par « - ») ;
  gather    : un Gather seul sur la table des phonèmes (indices int64, entrée du graphe) ;
  gather32  : le même avec des indices int32 ;
  matmul    : le MatMul [1, n, 1] x [1, 384] des durées.
Écrit livraisons/04/fixtures/<fixture>/mini_<cas>.{onnx,json} et les sorties Python (processeur).
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnx import TensorProto, helper, numpy_helper

fix, phrase, cas = sys.argv[1], int(sys.argv[2]), sys.argv[3]
D = Path('livraisons/04/fixtures') / fix
man = json.loads((D / 'manifeste.json').read_text(encoding='utf-8'))
ph = man['phrases'][phrase]
src = Path('livraisons/04/modeles') / f"{man['banque']}_acoustic_sans_hasard.onnx"


def lit(nom, mm):
    return np.fromfile(D / f'{nom}.bin', dtype=mm['dtype']).reshape(mm['shape'])


acoustique = {k: lit(f'p{phrase}_a_{k}', mm) for k, mm in ph['acoustique'].items()}
m = onnx.load(str(src))
poids = {t.name: numpy_helper.to_array(t) for t in m.graph.initializer}
if cas == 'debut' or cas.startswith('n'):
    noeuds = list(m.graph.node)
    idx = (0, 30, 43) if cas == 'debut' else [int(x) for x in cas[1:].split('-')]
    modele = onnx.utils.Extractor(m).extract_model(['tokens', 'durations', 'languages'],
                                                   [noeuds[i].output[0] for i in idx])
    utiles = {i.name for i in modele.graph.input}
    feed = {k: acoustique[k] for k in ('tokens', 'durations', 'languages') if k in utiles}
elif cas in ('gather', 'gather32'):
    t = TensorProto.INT64 if cas == 'gather' else TensorProto.INT32
    w = numpy_helper.from_array(poids['fs2.txt_embed.weight'], 'w')
    g = helper.make_graph([helper.make_node('Gather', ['w', 'tokens'], ['y'])], 'g',
                          [helper.make_tensor_value_info('tokens', t, [1, None])],
                          [helper.make_tensor_value_info('y', TensorProto.FLOAT, None)], [w])
    modele = helper.make_model(g, opset_imports=[helper.make_opsetid('', 15)])
    feed = {'tokens': acoustique['tokens'].astype(np.int64 if cas == 'gather' else np.int32)}
elif cas == 'matmul':
    w = numpy_helper.from_array(poids['onnx::MatMul_2185'], 'w')
    g = helper.make_graph([helper.make_node('MatMul', ['x', 'w'], ['y'])], 'g',
                          [helper.make_tensor_value_info('x', TensorProto.FLOAT, [1, None, 1])],
                          [helper.make_tensor_value_info('y', TensorProto.FLOAT, None)], [w])
    modele = helper.make_model(g, opset_imports=[helper.make_opsetid('', 15)])
    n = acoustique['tokens'].shape[1]
    feed = {'x': np.linspace(0.5, 3, n, dtype=np.float32).reshape(1, n, 1)}
else:
    raise SystemExit(f'cas inconnu : {cas}')
modele.ir_version = min(modele.ir_version, 8)
onnx.save(modele, str(D / f'mini_{cas}.onnx'))
s = ort.InferenceSession(str(D / f'mini_{cas}.onnx'), providers=['CPUExecutionProvider'])
out = dict(zip([o.name for o in s.get_outputs()], s.run(None, feed)))
desc = {'modele': f'/livraisons/fixtures/{fix}/mini_{cas}.onnx', 'entrees': {}, 'sorties': {}}
for k, v in feed.items():
    (D / f'mini_{cas}_in_{k}.bin').write_bytes(np.ascontiguousarray(v).tobytes())
    desc['entrees'][k] = {'dtype': str(v.dtype), 'shape': list(v.shape), 'fichier': f'mini_{cas}_in_{k}'}
for j, (k, v) in enumerate(out.items()):
    (D / f'mini_{cas}_out_{j}.bin').write_bytes(np.ascontiguousarray(v).tobytes())
    desc['sorties'][k] = {'dtype': str(v.dtype), 'shape': list(v.shape), 'fichier': f'mini_{cas}_out_{j}'}
(D / f'mini_{cas}.json').write_text(json.dumps(desc, indent=1), encoding='utf-8')
print(cas, {k: v['shape'] for k, v in desc['sorties'].items()})
