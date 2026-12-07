"""Écart naturel Python / Python des modèles DiffSinger : la même phrase rendue deux fois, avec deux tirages de bruit.

onnxruntime (processeur) tire le bruit de RandomNormalLike / RandomUniform(Like) avec une graine prise une fois par
processus : deux sessions du même modèle dans le même processus tirent le même bruit au même appel (d'où l'écart nul
de fixture_phrase.py). Le vrai écart d'un rendu à l'autre se voit donc en rejouant la phrase dans la même session
(second tirage). C'est l'étalon auquel comparer l'écart navigateur / Python.

  .venv/Scripts/python.exe -X utf8 navigateur/faisabilite/ecart_python.py locus [tirages]
Mêmes mesures qu'onnx_essai.html : écart relatif = somme |a - b| / somme |b|.
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

D = Path('livraisons/04/fixtures') / sys.argv[1]
TIRAGES = int(sys.argv[2]) if len(sys.argv) > 2 else 3
man = json.loads((D / 'manifeste.json').read_text(encoding='utf-8'))


def lit(nom, m):
    return np.fromfile(D / f'{nom}.bin', dtype=m['dtype']).reshape(m['shape'])


def relatif(a, b):
    return float(np.abs(a - b).sum() / np.abs(b).sum())


so = ort.SessionOptions()
so.intra_op_num_threads = 3
ac = ort.InferenceSession(f"outil/voix/{man['banque']}/files/acoustic.onnx", so, providers=['CPUExecutionProvider'])
vo = ort.InferenceSession(f"outil/voix/{man['banque']}/tgm_hifigan/tgm_hifigan_v110.onnx", so,
                          providers=['CPUExecutionProvider'])
res = []
for i, ph in enumerate(man['phrases']):
    feed = {k: lit(f'p{i}_a_{k}', m) for k, m in ph['acoustique'].items()}
    mels = [ac.run(['mel'], feed)[0] for _ in range(TIRAGES)]
    f0 = lit(f'p{i}_v_f0', ph['vocodeur_f0'])
    mel = lit(f'p{i}_mel', ph['mel'])
    ondes = [vo.run(['waveform'], {'mel': mel, 'f0': f0})[0] for _ in range(TIRAGES)]
    r = {'phrase': i,
         'mel_relatif': [round(relatif(mels[k], mels[0]), 4) for k in range(1, TIRAGES)],
         'mel_max': [round(float(np.abs(mels[k] - mels[0]).max()), 3) for k in range(1, TIRAGES)],
         'onde_relatif': [round(relatif(ondes[k], ondes[0]), 5) for k in range(1, TIRAGES)]}
    res.append(r)
    print(json.dumps(r))
Path('livraisons/04/ecart_python.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
