"""Entrées, sorties, opérateurs et types de poids d'un modèle ONNX (pour juger s'il passe dans onnxruntime-web).

  navigateur/.outils/Scripts/python.exe -u navigateur/faisabilite/inspecte_onnx.py <modèle.onnx> ...
"""
import collections
import os
import sys

import onnx


def parcourt(g, c):
    for n in g.node:
        c[(n.domain or 'ai.onnx', n.op_type)] += 1
        for a in n.attribute:
            if a.g and a.g.node:
                parcourt(a.g, c)
            for gg in a.graphs:
                parcourt(gg, c)


for f in sys.argv[1:]:
    m = onnx.load(f, load_external_data=False)
    print('==', os.path.basename(f), 'opset', [(o.domain, o.version) for o in m.opset_import])
    for i in m.graph.input:
        print('  entrée', i.name, i.type.tensor_type.elem_type,
              [d.dim_param or d.dim_value for d in i.type.tensor_type.shape.dim])
    for o in m.graph.output:
        print('  sortie', o.name, o.type.tensor_type.elem_type,
              [d.dim_param or d.dim_value for d in o.type.tensor_type.shape.dim])
    c = collections.Counter()
    parcourt(m.graph, c)
    print('  opérateurs', ', '.join(f'{d}:{k}={v}' if d != 'ai.onnx' else f'{k}={v}' for (d, k), v in sorted(c.items())))
    poids = collections.Counter(onnx.TensorProto.DataType.Name(t.data_type) for t in m.graph.initializer)
    print('  poids', dict(poids))
