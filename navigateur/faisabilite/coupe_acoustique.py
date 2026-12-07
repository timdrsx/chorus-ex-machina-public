"""Coupe le modèle acoustique « sans hasard » en deux, pour contourner un défaut d'onnxruntime-web en WebGPU.

En WebGPU, la partie d'entrée du modèle (fs2 : plongements des phonèmes, langues, durées ; beaucoup de petits calculs
int64) est fausse : un tenseur d'indices calculé dans le graphe est remplacé par un autre de même forme (mini_webgpu.py,
cas n0-38-39 ; le défaut reste avec des indices int32, sans Gather, sans optimisation, en 1.23, 1.27 et 1.31).
La diffusion, elle, ne dépend que de « condition », depth, steps et du bruit, et fait presque tout le calcul.
  - <banque>_acoustic_avant.onnx : toutes les entrées -> condition (à faire tourner en WASM, rapide) ;
  - <banque>_acoustic_diffusion.onnx : condition, depth, steps, bruit -> mel (en WebGPU).
Vérifie en Python que les deux parties enchaînées rendent le même mel que le modèle entier.

  navigateur/.outils/Scripts/python.exe -u navigateur/faisabilite/coupe_acoustique.py llane [fixture phrase]
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnx import TensorProto, helper

M = Path('livraisons/04/modeles')


def noms_lus(n):
    """Tenseurs lus par un nœud, y compris ceux du graphe extérieur lus dans ses sous-graphes (If, Loop)."""
    lus = [x for x in n.input if x]
    for a in n.attribute:
        for g in ([a.g] if a.g.node else []) + list(a.graphs):
            locaux = {i.name for i in g.input} | {t.name for t in g.initializer} | {o for k in g.node for o in k.output}
            lus += [x for k in g.node for x in noms_lus(k) if x not in locaux]
    return lus


def extrait(m, entrees, sorties):
    """Sous-modèle des nœuds qui mènent à `sorties` depuis `entrees` (onnx.utils.Extractor oublie ce que les
    sous-graphes lisent dans le graphe extérieur)."""
    prod = {o: i for i, n in enumerate(m.graph.node) for o in n.output}
    garde, vus, pile = set(), set(entrees), list(sorties)
    while pile:
        t = pile.pop()
        if t in vus:
            continue
        vus.add(t)
        if t in prod and prod[t] not in garde:
            garde.add(prod[t])
            pile += noms_lus(m.graph.node[prod[t]])
    types = {v.name: v for v in list(m.graph.input) + list(m.graph.output) + list(m.graph.value_info)}
    noeuds = [n for i, n in enumerate(m.graph.node) if i in garde]
    g = helper.make_graph(
        noeuds, 'coupe',
        [types.get(e) or helper.make_tensor_value_info(e, TensorProto.FLOAT, None) for e in entrees],
        [types.get(s) or helper.make_tensor_value_info(s, TensorProto.FLOAT, None) for s in sorties],
        [t for t in m.graph.initializer if t.name in vus])
    r = helper.make_model(g, opset_imports=m.opset_import)
    r.ir_version = m.ir_version
    return r


def coupe(src, avant_dst, diffusion_dst):
    """Écrit les deux parties du modèle acoustique « sans hasard » src."""
    m = onnx.load(str(src))
    entrees = [i.name for i in m.graph.input]
    bruit_diff = [e for e in entrees if e.startswith('/diffusion/')]
    avant = [e for e in entrees if e not in bruit_diff + ['depth', 'steps']]
    m = onnx.shape_inference.infer_shapes(m)
    onnx.save(extrait(m, avant, ['condition']), str(avant_dst))
    onnx.save(extrait(m, ['condition', 'depth', 'steps'] + bruit_diff, ['mel']), str(diffusion_dst))
    return avant, bruit_diff


def main():
    banque = sys.argv[1]
    src = M / f'{banque}_acoustic_sans_hasard.onnx'
    avant, bruit_diff = coupe(src, M / f'{banque}_acoustic_avant.onnx', M / f'{banque}_acoustic_diffusion.onnx')
    print('avant :', avant, '| diffusion :', ['condition', 'depth', 'steps'] + bruit_diff)

    if len(sys.argv) > 3:
        D = Path('livraisons/04/fixtures') / sys.argv[2]
        phrase = int(sys.argv[3])
        ph = json.loads((D / 'manifeste.json').read_text(encoding='utf-8'))['phrases'][phrase]
        lit = lambda nom, mm: np.fromfile(D / f'{nom}.bin', dtype=mm['dtype']).reshape(mm['shape'])  # noqa: E731
        feed = {k: lit(f'p{phrase}_a_{k}', mm) for k, mm in ph['acoustique'].items()}
        feed.update({mm['nom']: lit(f'p{phrase}_ba_{j}', mm) for j, mm in enumerate(ph['bruit_acoustique'].values())})
        s = lambda f: ort.InferenceSession(str(M / f), providers=['CPUExecutionProvider'])  # noqa: E731
        cond = s(f'{banque}_acoustic_avant.onnx').run(['condition'], {k: feed[k] for k in avant})[0]
        mel = s(f'{banque}_acoustic_diffusion.onnx').run(
            ['mel'], dict({k: feed[k] for k in ['depth', 'steps'] + bruit_diff}, condition=cond))[0]
        ref = s(src.name).run(['mel'], feed)[0]
        print('écart coupé / entier :', float(np.abs(mel - ref).max()))


if __name__ == '__main__':
    main()
