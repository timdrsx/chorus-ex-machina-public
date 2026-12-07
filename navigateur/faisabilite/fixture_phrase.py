"""Fixe les entrées et sorties exactes des modèles DiffSinger (Python, onnxruntime processeur) pour quelques
phrases d'un projet réel, afin de les rejouer dans le navigateur (onnx_essai.html) et de comparer.

Pour chaque phrase : les entrées du modèle acoustique telles que chant.rend_phrase les construit, puis
  - le bruit tiré par le modèle « témoin » et le mel qu'il en tire (modele_sans_hasard.py) ;
  - le mel du modèle « sans hasard » nourri de ce même bruit (doit être identique au témoin) ;
  - la même chose pour le vocodeur ;
  - un second rendu du modèle d'origine (autre bruit) : l'écart naturel d'un rendu à l'autre.

Usage (depuis la racine) :
  .venv/Scripts/python.exe -X utf8 navigateur/faisabilite/fixture_phrase.py "<PDF ou identifiant de projet>" <nom> [nb]
Écrit livraisons/04/fixtures/<nom>/ : manifeste.json + un fichier binaire brut par tableau.
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

sys.path.insert(0, 'appli')
from moteur import chant, projet  # noqa: E402

SORTIE = Path('livraisons/04')
MODELES = SORTIE / 'modeles'


def ecrit(dossier, nom, x):
    x = np.ascontiguousarray(x)
    (dossier / f'{nom}.bin').write_bytes(x.tobytes())
    return {'dtype': str(x.dtype), 'shape': list(x.shape)}


class Capture:
    """Remplace une session onnxruntime : enregistre chaque appel (entrées, sorties)."""

    def __init__(self, session):
        self.s, self.appels = session, []

    def get_inputs(self):
        return self.s.get_inputs()

    def run(self, noms, feed):
        out = self.s.run(noms, feed)
        self.appels.append((dict(feed), dict(zip(noms, out))))
        return out


def sessions(nom):
    so = ort.SessionOptions()
    so.intra_op_num_threads = 3
    t = ort.InferenceSession(str(MODELES / f'{nom}_temoin.onnx'), so, providers=['CPUExecutionProvider'])
    s = ort.InferenceSession(str(MODELES / f'{nom}_sans_hasard.onnx'), so, providers=['CPUExecutionProvider'])
    return t, s


def sans_hasard(temoin, sh, feed, sortie):
    """Bruit du témoin, puis sortie du modèle sans hasard nourri de ce bruit."""
    noms = [o.name for o in temoin.get_outputs()]
    out = dict(zip(noms, temoin.run(None, feed)))
    bruit = {k: v for k, v in out.items() if k != sortie}
    y = sh.run([sortie], dict(feed, **bruit))[0]
    return out[sortie], bruit, y


def projet_de(source):
    projet.RACINE = (SORTIE / 'projets').resolve()
    projet.RACINE.mkdir(parents=True, exist_ok=True)
    if (projet.RACINE / source).exists():
        return projet.Projet(source)
    P = projet.Projet.creer(Path(source).name, Path(source).read_bytes())
    P.lire()
    return P


def main(source, nom, nb):
    P = projet_de(source)
    tmap, taches = P.taches(1.0)
    t = taches[0]
    bank = chant.Banque(t['banque'], t['style'], 3)
    bank.acoustic, bank.vocoder = Capture(bank.acoustic), Capture(bank.vocoder)
    ac_t, ac_s = sessions(f"{t['banque']}_acoustic")
    vo_t, vo_s = sessions('vocoder')
    phs = chant.phrases(t['evts'], tmap, t['p']['transpose'], t['syl'])[:nb]
    d = SORTIE / 'fixtures' / nom
    d.mkdir(parents=True, exist_ok=True)
    man = {'source': source, 'projet': P.id, 'ligne': t['nom'], 'banque': t['banque'], 'style': t['style'],
           'phrases': []}
    for i, (gap, notes) in enumerate(phs):
        chant.rend_phrase(bank, notes, gap, t['p'])
        (fa, sa), (fv, sv) = bank.acoustic.appels[-1], bank.vocoder.appels[-1]
        mel_t, bruit_a, mel_s = sans_hasard(ac_t, ac_s, fa, 'mel')
        fv = {'mel': mel_s, 'f0': fv['f0']}
        onde_t, bruit_v, onde_s = sans_hasard(vo_t, vo_s, fv, 'waveform')
        ph = {'acoustique': {k: ecrit(d, f'p{i}_a_{k}', v) for k, v in fa.items()},
              'bruit_acoustique': {k: ecrit(d, f'p{i}_ba_{j}', v) | {'nom': k}
                                   for j, (k, v) in enumerate(bruit_a.items())},
              'mel': ecrit(d, f'p{i}_mel', mel_s),
              'mel_autre_bruit': ecrit(d, f'p{i}_mel_bis', sa['mel']),
              'vocodeur_f0': ecrit(d, f'p{i}_v_f0', fv['f0']),
              'bruit_vocodeur': {k: ecrit(d, f'p{i}_bv_{j}', v) | {'nom': k}
                                 for j, (k, v) in enumerate(bruit_v.items())},
              'onde': ecrit(d, f'p{i}_onde', onde_s),
              'controle_python': {'mel_temoin_vs_sans_hasard': float(np.abs(mel_t - mel_s).max()),
                                  'onde_temoin_vs_sans_hasard': float(np.abs(onde_t - onde_s).max()),
                                  'mel_autre_bruit_ecart_moyen': float(np.abs(sa['mel'] - mel_s).mean())}}
        man['phrases'].append(ph)
        print(f"phrase {i}: {fa['tokens'].shape[1]} phonèmes, {fa['f0'].shape[1]} trames, {ph['controle_python']}")
    (d / 'manifeste.json').write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 3)
