"""Compare les rendus d'un projet (livraisons/04/synthese/<projet>/<variante>/) : navigateur contre Python.

  - phonèmes : syllabes de chaque ligne (paroles.Prononciation) et entrées du modèle acoustique de chaque phrase
    (phonèmes, langues, durées en trames), identiques ou non ;
  - courbe de hauteur : f0 donnée au modèle, écart maximal en Hz et écart moyen en cents. Depuis le chantier voix 1,
    la hauteur sort du modèle de hauteur de la voix, qui tire du bruit : elle n'est identique qu'à même bruit
    (navigateur / meme_bruit) ; contre l'appli, l'étalon est l'écart python2 / python ;
  - audio, ligne par ligne : écart relatif de l'onde (somme |a - b| / somme |b|) et écart moyen du spectre en dB
    (bins à moins de 60 dB du maximum) ; l'étalon est l'écart entre deux rendus Python (python / python2) ;
  - controle_chant : notes justes / jugées et défauts, par variante.

  .venv/Scripts/python.exe -X utf8 navigateur/essais/compare_synthese.py <projet> [variante ...]
Variantes par défaut : python python2 meme_bruit navigateur_webgpu navigateur_wasm (celles qui existent) ; on peut
en nommer d'autres (dossiers de livraisons/04/synthese/<projet>/).
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
sys.path.insert(0, 'navigateur/essais')
import controle_chant as CC  # noqa: E402
from moteur import projet  # noqa: E402
from rendu_python import nom_fichier  # noqa: E402

SYNTH = Path('livraisons/04/synthese')
REFS = ('python', 'python2', 'meme_bruit')


def paires(variantes):
    """python2 / python, meme_bruit / python, puis chaque variante du navigateur contre python et meme_bruit."""
    out = [('python2', 'python'), ('meme_bruit', 'python')]
    for v in variantes:
        if v not in REFS:
            out += [(v, 'python'), (v, 'meme_bruit')]
    return out


def charge(dossier, ligne):
    f = dossier / f'{nom_fichier(ligne)}.npy'
    return np.load(f) if f.exists() else np.fromfile(dossier / f'{nom_fichier(ligne)}.f32', dtype=np.float32)


def spectre_db(x):
    n, hop = 2048, 512
    w = np.hanning(n).astype(np.float32)
    k = 1 + max(0, (len(x) - n) // hop)
    trames = np.lib.stride_tricks.as_strided(x, (k, n), (x.strides[0] * hop, x.strides[0]))
    return 20 * np.log10(np.abs(np.fft.rfft(trames * w, axis=1)) + 1e-6)


def ecarts_audio(a, b):
    n = min(len(a), len(b))
    a, b = a[:n].astype(np.float64), b[:n].astype(np.float64)
    sa, sb = spectre_db(a.astype(np.float32)), spectre_db(b.astype(np.float32))
    m = np.maximum(sa, sb) > max(sa.max(), sb.max()) - 60
    return {'onde_relatif': round(float(np.abs(a - b).sum() / max(np.abs(b).sum(), 1e-12)), 6),
            'spectre_db': round(float(np.abs(sa - sb)[m].mean()), 3)}


def compare_entrees(ja, jb):
    pa, pb = ja['phrases'], jb['phrases']
    memes_ph = sum(1 for x, y in zip(pa, pb) if (x['tokens'], x['languages'], x['durations'])
                   == (y['tokens'], y['languages'], y['durations']))
    f0_max = max((float(np.abs(np.array(x['f0']) - np.array(y['f0'])).max()) if len(x['f0']) == len(y['f0'])
                  else float('inf') for x, y in zip(pa, pb)), default=0.0)
    cents = [np.abs(1200 * np.log2(np.array(x['f0']) / np.array(y['f0']))) for x, y in zip(pa, pb)
             if len(x['f0']) == len(y['f0'])]
    return {'syllabes_identiques': ja['syl'] == jb['syl'], 'phrases': f'{memes_ph}/{len(pa)}' if len(pa) == len(pb)
            else f'{memes_ph}/{len(pa)} contre {len(pb)}', 'f0_ecart_max_hz': f0_max,
            'f0_identiques': sum(1 for x, y in zip(pa, pb) if x['f0_sha'] == y['f0_sha']),
            'f0_ecart_cents_moyen': round(float(np.concatenate(cents).mean()), 4) if cents else None}


def main(ident, variantes):
    projet.RACINE = Path('livraisons/04/projets').resolve()
    P = projet.Projet(ident)
    tmap, taches = P.taches(1.0)
    D = SYNTH / ident
    variantes = [v for v in variantes if (D / v / 'journal.json').exists()]
    jour = {v: json.loads((D / v / 'journal.json').read_text(encoding='utf-8')) for v in variantes}
    out = {'projet': ident, 'variantes': variantes, 'lignes': [t['nom'] for t in taches],
           'secondes': {v: jour[v].get('secondes') for v in variantes}, 'entrees': {}, 'audio': {}, 'controle': {}}
    ref = 'python' if 'python' in variantes else variantes[0]
    for v in variantes:
        if v != ref:
            out['entrees'][f'{v} / {ref}'] = compare_entrees(jour[v], jour[ref])
        if v not in REFS and 'meme_bruit' in variantes:
            out['entrees'][f'{v} / meme_bruit'] = compare_entrees(jour[v], jour['meme_bruit'])
    for a, b in paires(variantes):
        if a in variantes and b in variantes:
            par = {t['nom']: ecarts_audio(charge(D / a, t['nom']), charge(D / b, t['nom'])) for t in taches}
            out['audio'][f'{a} / {b}'] = {'lignes': par,
                                          'onde_relatif_moyen': round(float(np.mean([x['onde_relatif'] for x in par.values()])), 6),
                                          'spectre_db_moyen': round(float(np.mean([x['spectre_db'] for x in par.values()])), 3)}
    for v in variantes:
        res = {t['nom']: CC.controle_ligne(charge(D / v, t['nom']), t['evts'], tmap, t['p']['transpose']) for t in taches}
        out['controle'][v] = CC.resume(res)
    (D / 'comparaison.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    return out


if __name__ == '__main__':
    o = main(sys.argv[1], sys.argv[2:] or ['python', 'python2', 'meme_bruit', 'navigateur_webgpu', 'navigateur_wasm'])
    print(json.dumps({k: o[k] for k in ('projet', 'secondes', 'entrees')}, ensure_ascii=False))
    for k, v in o['audio'].items():
        print(f"{k:32s} onde {v['onde_relatif_moyen']:.6f}  spectre {v['spectre_db_moyen']:.3f} dB")
    for k, v in o['controle'].items():
        print(f"{k:20s} {v['justes']}/{v['notes_jugees']} justes, défauts {v['defauts']}, décalage {v['decalage_max']} s")
