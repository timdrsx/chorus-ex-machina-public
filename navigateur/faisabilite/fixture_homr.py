"""Entrées tirées au hasard (graine fixe) et sorties Python des trois modèles de homr, pour les rejouer dans le
navigateur (homr_essai.html) : segmentation (un carreau 320 x 320), encodeur (une portée), 30 pas du décodeur.

  navigateur/.outils/Scripts/python.exe -X utf8 navigateur/faisabilite/fixture_homr.py
"""
import glob
import json
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

H = 'appli/outils/homr/Lib/site-packages/homr/'
D = Path('livraisons/04/fixtures/homr')
D.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(1)
so = ort.SessionOptions()
so.intra_op_num_threads = 3
man = {}


def ecrit(nom, x):
    x = np.ascontiguousarray(x)
    (D / f'{nom}.bin').write_bytes(x.tobytes())
    return {'dtype': str(x.dtype), 'shape': list(x.shape)}


def session(motif):
    f = glob.glob(H + motif)[0]
    man[motif.split('/')[0] + '_' + motif.split('/')[1][:7]] = f.replace('appli/', '/appli/')
    return ort.InferenceSession(f, so, providers=['CPUExecutionProvider']), f.replace('appli/', '/appli/')


seg, man['segnet'] = session('segmentation/segnet_*.onnx')
x = rng.random((4, 3, 320, 320), dtype=np.float32)
t = time.time()
y = seg.run(None, {'input': x})[0]
man['segnet_python_s'] = round((time.time() - t) / 4, 3)
man['segnet_in'], man['segnet_out'] = ecrit('segnet_in', x), ecrit('segnet_out', y)

enc, man['encodeur'] = session('transformer/encoder_*.onnx')
x = rng.random((1, 1, 256, 1280), dtype=np.float32)
t = time.time()
ctx = enc.run(None, {'input': x})[0]
man['encodeur_python_s'] = round(time.time() - t, 3)
man['encodeur_in'], man['encodeur_out'] = ecrit('encodeur_in', x), ecrit('encodeur_out', ctx)

dec, man['decodeur'] = session('transformer/decoder_*.onnx')
cache = [np.zeros((1, 8, 0, 64), np.float32) for _ in range(32)]
tok = {k: np.array([[1 if k == 'rhythms' else 0]], np.int64) for k in ('rhythms', 'pitchs', 'lifts',
                                                                         'articulations', 'slurs')}
pas = []
t = time.time()
for step in range(30):
    feed = dict(tok, context=ctx if step == 0 else ctx[:, :1], cache_len=np.array([step], np.int64))
    feed.update({f'cache_in{i}': c for i, c in enumerate(cache)})
    out = dec.run(None, feed)
    cache = out[7:]
    choix = [int(o[:, -1, :].argmax()) for o in out[:6]]
    pas.append(choix)
    for k, c in zip(('rhythms', 'pitchs', 'lifts'), choix[:3]):
        tok[k] = np.array([[c]], np.int64)
    tok['articulations'] = np.array([[choix[4]]], np.int64)
    tok['slurs'] = np.array([[choix[5]]], np.int64)
man['decodeur_python_s_par_pas'] = round((time.time() - t) / 30, 4)
man['decodeur_pas'] = pas
(D / 'manifeste.json').write_text(json.dumps(man, indent=1), encoding='utf-8')
print(json.dumps({k: v for k, v in man.items() if 'python' in k}))
