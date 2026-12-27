"""Greffe dans le modèle acoustique une méthode de calcul plus précise (chantier 31) : mêmes poids, mêmes entrées, autre boucle.

  python -X utf8 essais/greffe_solveur.py <acoustic.onnx> <sortie.onnx> [puissance 0.5]     (paquet onnx : navigateur/.outils)

La boucle d'origine avance par Euler à pas égaux. Ici : pas de plus en plus fins vers la fin (racine carrée) et vitesse corrigée
par celle du pas d'avant (Adams-Bashforth d'ordre 2), sans calcul de plus par passe. « steps » reste le nombre de passes.
"""
import sys

import numpy as np
import onnx
from onnx import TensorProto as TP, helper as H, numpy_helper


def tous(g):
    yield g
    for n in g.node:
        for a in n.attribute:
            if a.HasField('g'):
                yield from tous(a.g)


def greffe(m, temps='/diffusion/Add_4_output_0', debut='/diffusion/Max_output_0', boucle='/diffusion/Loop', puissance=.5):
    g = next(g for g in tous(m.graph) if any(n.op_type == 'Loop' and n.name == boucle for n in g.node))
    k = next(i for i, n in enumerate(g.node) if n.name == boucle)
    L = g.node[k]
    c = L.attribute[0].g
    P = 'solveur/'
    const = lambda nom, v, t: H.make_node('Constant', [], [P + nom], name=P + nom, value=numpy_helper.from_array(np.array(v, t), P + nom))  # noqa: E731
    nd = lambda op, e, s, **a: H.make_node(op, [x if x.startswith('/') else P + x for x in e], [P + s], name=P + s, **a)  # noqa: E731
    i64, f32 = np.int64, np.float32
    avant = [const('m1', [-1], i64), const('z', [0], i64), const('u', [1], i64), const('grand', [2 ** 31], i64), const('un', [1], f32),
             const('nul', [0], f32), const('deux', [2], f32),
             nd('Reshape', ['m1x', 'm1'], 't'), nd('Reshape', [debut, 'm1'], 'd'), nd('Concat', ['t', 'un'], 'te', axis=0),
             nd('Sub', ['un', 'd'], 'r'), nd('Sub', ['te', 'd'], 'p'), nd('Div', ['p', 'r'], 'q'), nd('Max', ['q', 'nul'], 'q0'), const('e', [puissance], f32), nd('Pow', ['q0', 'e'], 'q1'),
             nd('Mul', ['q1', 'r'], 'q2'), nd('Add', ['q2', 'd'], 'b'),
             nd('Slice', ['b', 'z', 'm1'], 's'), nd('Slice', ['b', 'u', 'grand'], 'f'), nd('Sub', ['f', 's'], 'h'),
             nd('Slice', ['h', 'z', 'm1'], 'ha'), nd('Slice', ['h', 'u', 'grand'], 'hb'), nd('Mul', ['ha', 'deux'], 'ha2'), nd('Div', ['hb', 'ha2'], 'cb'),
             nd('Concat', ['nul', 'cb'], 'c', axis=0), nd('Sub', [L.input[2], L.input[2]], 'v0')]
    avant[7].input[0] = temps
    x = c.input[2].name
    idx = c.input[0].name
    gat = next(n for n in c.node if n.op_type == 'Gather' and n.input[0] == temps)
    mul = next(n for n in c.node if n.name.endswith('/Mul_4') and '/velocity_fn/' not in n.name)
    add = next(n for n in c.node if mul.output[0] in n.input)
    v = mul.input[0]
    gat.input[0] = P + 's2'
    avant.append(nd('Unsqueeze', ['s', 'u'], 's2'))
    corps = [n for n in c.node if n.name not in (mul.name, add.name)]
    i = next(n for n in range(len(corps)) if corps[n].op_type == 'Identity')
    corps[i:i] = [H.make_node('Gather', [P + 'h', idx], [P + 'hi'], axis=0), H.make_node('Gather', [P + 'c', idx], [P + 'ci'], axis=0),
                  H.make_node('Sub', [v, P + 'va'], [P + 'dv']), H.make_node('Mul', [P + 'dv', P + 'ci'], [P + 'cv']),
                  H.make_node('Add', [v, P + 'cv'], [P + 'vc']), H.make_node('Mul', [P + 'vc', P + 'hi'], [P + 'dx']),
                  H.make_node('Add', [x, P + 'dx'], list(add.output)), H.make_node('Identity', [v], [P + 'vs'])]
    del c.node[:]
    c.node.extend(corps)
    c.input.append(H.make_tensor_value_info(P + 'va', TP.FLOAT, None))
    c.output.append(H.make_tensor_value_info(P + 'vs', TP.FLOAT, None))
    L.input.append(P + 'v0')
    L.output.append(P + 'vf')
    noeuds = list(g.node)
    noeuds[k:k] = avant
    del g.node[:]
    g.node.extend(noeuds)
    return m


if __name__ == '__main__':
    onnx.save(greffe(onnx.load(sys.argv[1]), puissance=float(sys.argv[3]) if len(sys.argv) > 3 else .5), sys.argv[2])
