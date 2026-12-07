"""Couplets superposés : comment la chorale chante-t-elle un passage qui porte N couplets ? (chantier O)

Sur les PDF numériques de la base qui ont des enregistrements de la chorale (banc seulement, jamais une fonction de
l'appli), on compare la durée des enregistrements (en noires, au tempo lu sur la partition) à trois formes :
- « une fois » : la partition jouée une seule fois (ce que fait l'appli sans réglage) : T ;
- « passage » : le passage qui porte les couplets 2 à N joué N fois, le reste une fois : T + (N - 1) P ;
- « tout » : toute la pièce jouée une fois par couplet (« Enchaîner les couplets » de l'appli) : N T.
La forme la plus proche (écart relatif) est retenue si elle est à moins de TOLERANCE ; sinon « autre » (introduction
longue, refrain repris entre les couplets, tempo différent). Seuls les chants dont le tempo est écrit comptent.

    python -X utf8 essais/banc_couplets.py [--controle]     -> essais/banc_couplets.json (hors git)
Le réglage est détaillé chant par chant ; le contrôle n'est que compté (--controle), jamais détaillé.
"""
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import couplets, vectoriel  # noqa: E402
import duree_audio  # noqa: E402
from jeux import jeu  # noqa: E402

AUDIO = ('.mp3', '.m4a', '.wav')
TOLERANCE = 0.15


def evalue(f):
    try:
        m = vectoriel.lire_modele(f)
    except Exception as e:  # noqa: BLE001
        return {'f': f, 'jeu': jeu(f), 'erreur': repr(e)}
    if not m:
        return {'f': f, 'jeu': jeu(f), 'lu': False}
    sans = [g for g in couplets.passages(m)]
    T = float(m['mesures'][-1]['debut'] + m['mesures'][-1]['duree'])
    qpm = m['tempos'][0]['qpm'] if m['tempos'] else None
    audios = [x for x in Path(f).parent.iterdir() if x.suffix.lower() in AUDIO]
    durees = sorted(d for d in (duree_audio.duree(x) for x in audios) if d)
    return {'f': f, 'jeu': jeu(f), 'lu': True, 'T': T, 'qpm': qpm,
            'passages': [{'de': p['de'], 'a': p['a'], 'n': p['n'], 'P': float(p['duree'])} for p in sans],
            'audio_s': durees[len(durees) // 2] if durees else None, 'n_audio': len(durees)}


def tempos_impliques(r):
    """Tempo (noires par minute) qu'aurait l'enregistrement sous chaque forme : {forme: qpm}, ou None. Le tempo écrit
    est rarement lu ; une forme qui demande un tempo invraisemblable (trop rapide pour un chœur) est écartée."""
    if not r.get('lu') or not r['passages'] or not r['audio_s']:
        return None
    n = max(p['n'] for p in r['passages'])
    P = sum(p['P'] * (p['n'] - 1) for p in r['passages'])
    return {k: round(60 * v / r['audio_s'], 1) for k, v in
            {'une fois': r['T'], 'passage': r['T'] + P, 'tout': n * r['T']}.items()}


def forme(r):
    """Forme la plus proche des enregistrements au tempo écrit : (nom, écart relatif, noires par forme, noires
    enregistrées), ou None si le tempo n'est pas lu."""
    if not r.get('lu') or not r['passages'] or not r['qpm'] or not r['audio_s']:
        return None
    noires = r['audio_s'] * r['qpm'] / 60
    n = max(p['n'] for p in r['passages'])
    P = sum(p['P'] * (p['n'] - 1) for p in r['passages'])
    cands = {'une fois': r['T'], 'passage': r['T'] + P, 'tout': n * r['T']}
    nom = min(cands, key=lambda k: abs(noires / cands[k] - 1))
    ecart = noires / cands[nom] - 1
    return (nom if abs(ecart) <= TOLERANCE else 'autre'), round(ecart, 3), {k: round(v) for k, v in cands.items()}, round(noires)


if __name__ == '__main__':
    controle = '--controle' in sys.argv
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    jeux_voulus = ('reglage', 'controle') if controle else ('reglage',)
    fichiers = [x['f'] for x in inv if jeu(x['f']) in jeux_voulus and x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12
                and 'CARNETS' not in x['f']
                and any(y.suffix.lower() in AUDIO for y in Path(x['f']).parent.iterdir())]  # avec enregistrements
    t0 = time.time()
    n = int(os.environ.get('EVAL_COEURS') or 1)
    if n > 1:
        with ProcessPoolExecutor(n) as ex:
            res = list(ex.map(evalue, fichiers))
    else:  # un seul processus (le pool ne démarre pas toujours sur le portable ARM en x64 émulé)
        res = []
        for f in fichiers:
            res.append(evalue(f))
            if len(res) % 25 == 0:
                print(f'{len(res)} / {len(fichiers)} ({time.time() - t0:.0f} s)', flush=True)
    print(f'{len(res)} PDF lus en {time.time() - t0:.0f} s')
    for j in ('reglage', 'controle'):
        rs = [r for r in res if r['jeu'] == j]
        avec = [r for r in rs if r.get('passages')]
        fs = [(r, forme(r)) for r in avec]
        c = Counter(x[0] for _, x in fs if x)
        print(f"{j} : {len(rs)} PDF, {len(avec)} avec un passage à couplets superposés ; formes jugées "
              f"(tempo écrit et enregistrements) : {dict(c)}")
        imp = [tempos_impliques(r) for r in avec]
        imp = [x for x in imp if x]
        if imp:
            import statistics
            print(f"   tempo impliqué (médiane, noires/min) : " + ', '.join(
                f"{k} {statistics.median(x[k] for x in imp):.0f}" for k in imp[0]))
            print(f"   part des chants où le tempo impliqué est entre 50 et 140 : " + ', '.join(
                f"{k} {100 * sum(50 <= x[k] <= 140 for x in imp) / len(imp):.0f} %" for k in imp[0]))
        if j == 'reglage':
            for r in avec:
                print(f"   {tempos_impliques(r)}  {[(p['de'], p['a'], p['n']) for p in r['passages']]}  "
                      f"T {r['T']:.0f}  {r['f'][18:80]}")
            for r, x in fs:
                if x:
                    print(f"   {x[0]:9s} {x[1]:+.2f}  noires enreg. {x[3]} / formes {x[2]}  "
                          f"{[(p['de'], p['a'], p['n']) for p in r['passages']]}  {r['f'][18:90]}")
        if j == 'controle' and not controle:
            break
    Path('essais/banc_couplets.json').write_text(json.dumps(
        [dict(r, forme=forme(r)) for r in res if r['jeu'] == 'reglage' or controle], ensure_ascii=False, indent=1),
        encoding='utf-8')
