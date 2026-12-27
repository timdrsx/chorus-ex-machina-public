"""Modèles « légers » du site pour iPhone (rapport 29), tirés des modèles déjà préparés (prepare_modeles.py) :
  <nom>_leger.graphe : le même graphe, sans ses poids (données externes, en float32, sans les nœuds Cast qui les
    convertissaient) ;
  <nom>_leger.json : où prendre chaque poids float16 dans <nom>.onnx, et où le poser en float32.
onnxruntime copie un modèle ordinaire dans sa mémoire WebAssembly, y pose ses poids float16, puis les convertit
(« constant folding ») : trois copies dans une mémoire qui ne rétrécit jamais. Ici la page convertit les poids elle-même
(synthese.mjs, ouvreLeger) et onnxruntime les prend directement, sur la carte graphique le cas échéant. Mêmes calculs.

  albus_diffusion_rapide.graphe : la diffusion en méthode rapide (essais/greffe_solveur.py, rapport 31), sur les mêmes poids et la
    même table : 0,3 Mo de plus à télécharger, pas un second modèle.

  navigateur/.outils/Scripts/python.exe -X utf8 navigateur/essais/prepare_legers.py [dossier des modèles] [--controle]
--controle : sortie de chaque modèle léger comparée à l'ordinaire (onnxruntime natif, entrées au hasard)."""
import json
import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'essais'))
from greffe_solveur import greffe  # noqa: E402

DOSSIER = Path(next((a for a in sys.argv[1:] if not a.startswith('--')), 'livraisons/04/modeles/web'))
NOMS = ['albus_avant', 'albus_diffusion', 'linguistique', 'hauteur', 'vocoder']
PETIT = 1024  # octets : en dessous, le poids reste dans le graphe


def graphes(g):
    yield g
    for n in g.node:
        for a in n.attribute:
            if a.HasField('g'):
                yield from graphes(a.g)


def allege(nom, rapide=False):
    octets = (DOSSIER / f'{nom}.onnx').read_bytes()
    m = onnx.load_from_string(octets)
    if rapide:
        m = greffe(m)
    table, place = [], 0
    tous = list(graphes(m.graph))
    usages = {}
    for g in tous:
        for n in g.node:
            for x in n.input:
                usages.setdefault(x, []).append(n)
    sorties = {o.name for g in tous for o in g.output}
    for g in tous:
        for i in list(g.initializer):
            u = usages.get(i.name, [])
            if i.data_type != TensorProto.FLOAT16 or not u or i.name in sorties or len(u) != 1 or u[0].op_type != 'Cast' \
                    or helper.get_attribute_value(u[0].attribute[0]) != TensorProto.FLOAT or u[0].output[0] in sorties:
                continue
            x = np.frombuffer(i.raw_data, np.float16)
            neuf = TensorProto(name=u[0].output[0], data_type=TensorProto.FLOAT, dims=i.dims)
            if len(i.raw_data) < PETIT:
                neuf.raw_data = x.astype(np.float32).tobytes()
            else:
                ou = octets.find(i.raw_data)
                assert ou >= 0
                neuf.data_location = TensorProto.EXTERNAL
                for k, v in (('location', f'{nom}.poids'), ('offset', place), ('length', 4 * len(x))):
                    neuf.external_data.add(key=k, value=str(v))
                table.append([ou, len(x), place])
                place += -(-4 * len(x) // 4096) * 4096
            for h in tous:  # le Cast peut être dans un sous-graphe
                if u[0] in h.node:
                    h.node.remove(u[0])
                    break
            g.initializer.remove(i)
            g.initializer.append(neuf)
    b = m.SerializeToString()
    if rapide:
        assert json.loads((DOSSIER / f'{nom}_leger.json').read_text())['poids'] == table  # la table de l'ordinaire sert aux deux
        (DOSSIER / f'{nom}_rapide.graphe').write_bytes(b)
        print(f'{nom} rapide : graphe {len(b) / 1e6:.2f} Mo')
        return
    (DOSSIER / f'{nom}_leger.graphe').write_bytes(b)
    (DOSSIER / f'{nom}_leger.json').write_text(json.dumps({'fichier': f'{nom}.poids', 'taille': place, 'poids': table}))
    print(f'{nom} : graphe {len(b) / 1e6:.2f} Mo, {len(table)} poids, {place / 1e6:.0f} Mo en float32')


def poids(nom):
    """Ce que fait la page : les poids en float32, à leur place."""
    t = json.loads((DOSSIER / f'{nom}_leger.json').read_text())
    src = (DOSSIER / f'{nom}.onnx').read_bytes()
    out = np.zeros(t['taille'] // 4, np.float32)
    for ou, n, place in t['poids']:
        out[place // 4:place // 4 + n] = np.frombuffer(src, np.float16, n, ou)
    return t['fichier'], out.tobytes()


def entrees(s, T=200, N=20):
    rng = np.random.default_rng(1)
    durs = np.full((1, N), T // N, np.int64)
    d = {'tokens': rng.integers(1, 40, (1, N)), 'languages': np.ones((1, N), np.int64), 'durations': durs, 'ph_dur': durs,
         'f0': np.full((1, T), 220, np.float32), 'tension': np.zeros((1, T), np.float32), 'gender': np.zeros((1, T), np.float32),
         'velocity': np.ones((1, T), np.float32), 'spk_embed': rng.standard_normal((1, T, 384)).astype(np.float32),
         'condition': rng.standard_normal((1, T, 384)).astype(np.float32), 'depth': np.array(1, np.float32), 'steps': np.array(4),
         'encoder_out': rng.standard_normal((1, N, 384)).astype(np.float32), 'note_midi': np.full((1, 4), 57, np.float32),
         'note_dur': np.full((1, 4), T // 4, np.int64), 'pitch': np.full((1, T), 57, np.float32), 'expr': np.ones((1, T), np.float32),
         'retake': np.ones((1, T), bool), 'mel': rng.standard_normal((1, T, 128)).astype(np.float32) - 4,
         '/fs2/RandomUniformLike_output_0': rng.random((1, 1), np.float32),
         '/diffusion/RandomNormalLike_output_0': rng.standard_normal((1, 1, 128, T)).astype(np.float32),
         '/RandomUniformLike_output_0': rng.random((1, N), np.float32),
         '/pitch_predictor/RandomNormalLike_output_0': rng.standard_normal((1, 1, 64, T)).astype(np.float32),
         '/generator/m_source/l_sin_gen/RandomUniform_output_0': rng.random((1, 1, 9), np.float32),
         '/generator/m_source/l_sin_gen/RandomNormalLike_output_0': rng.standard_normal((1, T * 512, 9)).astype(np.float32)}
    return {i.name: d[i.name] for i in s.get_inputs()}


if __name__ == '__main__':
    for nom in NOMS:
        allege(nom)
    allege('albus_diffusion', rapide=True)
    if '--controle' in sys.argv:
        import onnxruntime as ort
        for nom in NOMS:
            a = ort.InferenceSession(str(DOSSIER / f'{nom}.onnx'), providers=['CPUExecutionProvider'])
            o = ort.SessionOptions()
            f, b = poids(nom)
            o.add_external_initializers_from_files_in_memory([f], [b], [len(b)])
            s = ort.InferenceSession((DOSSIER / f'{nom}_leger.graphe').read_bytes(), o, providers=['CPUExecutionProvider'])
            e = entrees(a)
            x, y = a.run(None, e)[0], s.run(None, e)[0]
            print(f'{nom} : {"identique" if np.array_equal(x, y) else f"ÉCART {np.abs(x - y).max():.2e}"} (amplitude {np.abs(x).max():.2f})')
