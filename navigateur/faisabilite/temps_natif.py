"""Temps du Python natif (onnxruntime processeur) sur les phrases d'une fixture, pour comparer au navigateur.

  .venv/Scripts/python.exe -X utf8 navigateur/faisabilite/temps_natif.py laissez [fils ...]
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

D = Path('livraisons/04/fixtures') / sys.argv[1]
man = json.loads((D / 'manifeste.json').read_text(encoding='utf-8'))


def lit(nom, m):
    return np.fromfile(D / f'{nom}.bin', dtype=m['dtype']).reshape(m['shape'])


for fils in map(int, sys.argv[2:] or ['3']):
    so = ort.SessionOptions()
    so.intra_op_num_threads = fils
    ac = ort.InferenceSession(f"outil/voix/{man['banque']}/files/acoustic.onnx", so, providers=['CPUExecutionProvider'])
    vo = ort.InferenceSession(f"outil/voix/{man['banque']}/tgm_hifigan/tgm_hifigan_v110.onnx", so,
                              providers=['CPUExecutionProvider'])
    for i, ph in enumerate(man['phrases']):
        feed = {k: lit(f'p{i}_a_{k}', m) for k, m in ph['acoustique'].items()}
        t = time.time()
        mel = ac.run(['mel'], feed)[0]
        ta = time.time() - t
        t = time.time()
        vo.run(['waveform'], {'mel': mel, 'f0': lit(f'p{i}_v_f0', ph['vocodeur_f0'])})
        tv = time.time() - t
        sec = ph['acoustique']['f0']['shape'][1] * 512 / 44100
        print(json.dumps({'fils': fils, 'phrase': i, 'secondes_audio': round(sec, 2), 'acoustique_s': round(ta, 2),
                          'vocodeur_s': round(tv, 2), 'temps_reel': round((ta + tv) / sec, 3)}))
