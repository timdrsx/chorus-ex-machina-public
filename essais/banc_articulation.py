"""Banc rapide d'intelligibilité des paroles chantées : Whisper reconnaît-il les mots ? Avant / après une modification
du placement des phonèmes (chant.plan_phonemes), sur des chants de la base, jeux réglage et contrôle.

Pour chaque chant (PDF numérique bien lu, avec paroles, langue que Whisper connaît bien) : la ligne la plus chargée en
syllabes, ses 2 phrases les plus longues (3 à 15 s) ; chaque phrase est rendue deux fois (plan_phonemes de la copie de
référence « avant », et celui du dépôt courant « après »), puis écoutée par Whisper medium (faster-whisper, MIT).
Score : part des mots prévus retrouvés dans l'ordre (difflib). Whisper est imparfait sur le chant : seul l'écart
apparié avant / après, sur beaucoup de phrases, a du sens. Le latin est écarté (Whisper le connaît mal).

Usage (depuis la racine du dépôt modifié) :
  python -X utf8 essais/banc_articulation.py N_reglage N_controle --avant=<racine du dépôt de référence>
        [--graine=1] [--travaux=4] [--fils=3] [--sortie=essais/banc_articulation.json]
  python -X utf8 essais/banc_articulation.py resume [essais/banc_articulation.json]
"""
import difflib
import importlib.util
import json
import random
import re
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')

LANGUES = ('en', 'fr', 'de', 'it', 'es')
BASE = Path('base')


def mots(s):
    s = s.lower().replace('’', "'")
    return re.findall(r"[a-zà-öø-ÿœæ]+", s)


def choix(n_reg, n_ctl, graine, racine_base):
    import jeux
    ev = json.load(open(Path(racine_base) / 'essais' / 'eval_vect.json', encoding='utf-8'))
    bons = sorted(x['f'] for x in ev if (x.get('fiab') or 0) >= 0.98 and x.get('paroles')
                  and (Path(racine_base) / x['f']).exists())
    random.Random(graine).shuffle(bons)
    reg = [f for f in bons if jeux.jeu(f) == 'reglage']
    ctl = [f for f in bons if jeux.jeu(f) == 'controle']
    return [(f, 'reglage') for f in reg[:n_reg * 2]] + [(f, 'controle') for f in ctl[:n_ctl * 2]], n_reg, n_ctl


_W = None


def _whisper(fils):
    global _W
    if _W is None:
        from faster_whisper import WhisperModel
        _W = WhisperModel('medium', device='cpu', compute_type='int8', cpu_threads=fils)
    return _W


def _plan_avant(racine_avant):
    spec = importlib.util.spec_from_file_location('chant_avant', Path(racine_avant) / 'appli' / 'moteur' / 'chant.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.plan_phonemes


def un_chant(job):
    f, jeu, racine_base, racine_avant, fils = job
    import numpy as np
    from scipy.signal import resample_poly
    from moteur import chant, projet
    plans = {'avant': _plan_avant(racine_avant), 'apres': chant.plan_phonemes}
    projet.RACINE = Path(tempfile.mkdtemp(prefix='banc_artic_'))
    t0 = time.time()
    try:
        P = projet.Projet.creer(Path(f).name, (Path(racine_base) / f).read_bytes())
        P.lire()
        if P.etat.get('statut') != 'pret':
            return f, {'jeu': jeu, 'ignore': f"lecture : {P.etat.get('erreur')}"}
        langue = P.etat['reglages']['langues'][0]
        if langue not in LANGUES:
            return f, {'jeu': jeu, 'ignore': f'langue {langue}'}
        tmap, taches = P.taches(1.0)
        t = max(taches, key=lambda x: sum(1 for e in x['evts'] if e.get('texte')))
        # phrases : suites de notes entre deux silences
        phr, cur = [], []
        for i, e in enumerate(t['evts']):
            if e['pitch'] is None:
                if cur:
                    phr.append(cur)
                cur = []
            else:
                cur.append(i)
        if cur:
            phr.append(cur)
        def duree(ix):
            e0, e1 = t['evts'][ix[0]], t['evts'][ix[-1]]
            return tmap(e1['t'] + e1['dur']) - tmap(e0['t'])
        # phrase de plus de 15 s : extraits d'environ 8 s, coupés entre deux notes
        extraits = []
        for ix in phr:
            if duree(ix) <= 15:
                extraits.append(ix)
                continue
            cur = []
            for i in ix:
                cur.append(i)
                if duree(cur) >= 8:
                    extraits.append(cur)
                    cur = []
            if cur:
                extraits.append(cur)
        phr = [ix for ix in extraits if 3 <= duree(ix) <= 15 and sum(1 for i in ix if t['evts'][i].get('texte')) >= 6]
        phr = sorted(phr, key=lambda ix: -sum(1 for i in ix if t['evts'][i].get('texte')))[:2]
        if not phr:
            return f, {'jeu': jeu, 'ignore': 'aucune phrase de 3 à 15 s'}
        bank = chant.Banque(t['banque'], t['style'], threads=fils)
        w = _whisper(fils)
        res = {'jeu': jeu, 'langue': langue, 'ligne': t['nom'], 'phrases': []}
        for ix in phr:
            keep = set(ix)
            evts = [e if i in keep else dict(e, pitch=None) for i, e in enumerate(t['evts'])]
            syl = {i: s for i, s in t['syl'].items() if i in keep}
            prevu = ''.join(t['evts'][i]['texte'] + ('' if t['evts'][i].get('syl') in ('begin', 'middle') else ' ')
                            for i in ix if t['evts'][i].get('texte'))
            A = mots(prevu)
            e0, e1 = t['evts'][ix[0]], t['evts'][ix[-1]]
            a, b = tmap(e0['t']), tmap(e1['t'] + e1['dur'])
            ph = {'prevu': ' '.join(A), 'duree': round(b - a, 2), 'syllabes': len(syl)}
            for nom, plan in plans.items():
                chant.plan_phonemes = plan
                audio = chant.rend_ligne(bank, evts, syl, tmap, t['p'])
                x = audio[int(max(0, a - 0.3) * chant.SR):int((b + 0.5) * chant.SR)].astype(np.float32)
                x = resample_poly(x / (np.abs(x).max() + 1e-9) * 0.9, 16000, chant.SR).astype(np.float32)
                texte = ' '.join(s.text for s in w.transcribe(x, language=langue, beam_size=5)[0])
                B = mots(texte)
                ok = sum(m.size for m in difflib.SequenceMatcher(None, A, B, autojunk=False).get_matching_blocks())
                ph[nom] = {'entendu': texte.strip(), 'ok': ok}
            ph['n'] = len(A)
            res['phrases'].append(ph)
        chant.plan_phonemes = plans['apres']
        res['secondes'] = round(time.time() - t0)
        return f, res
    except Exception as e:  # noqa: BLE001 - un chant qui échoue ne doit pas arrêter le banc
        return f, {'jeu': jeu, 'erreur': repr(e)[:300]}


def resume(chemin):
    R = json.load(open(chemin, encoding='utf-8'))
    for jeu in ('reglage', 'controle'):
        par_langue = {}
        for f, r in R.items():
            if r.get('jeu') != jeu or 'phrases' not in r:
                continue
            for p in r['phrases']:
                s = par_langue.setdefault(r['langue'], [0, 0, 0, 0, 0])
                s[0] += p['avant']['ok']; s[1] += p['apres']['ok']; s[2] += p['n']; s[3] += 1
                s[4] += (p['apres']['ok'] > p['avant']['ok']) - (p['apres']['ok'] < p['avant']['ok'])
        tot = [sum(v[i] for v in par_langue.values()) for i in range(5)]
        chants = sum(1 for r in R.values() if r.get('jeu') == jeu and 'phrases' in r)
        if tot[2]:
            print(f'{jeu} : {chants} chants, {tot[3]} phrases, mots reconnus avant {100 * tot[0] / tot[2]:.1f} % -> '
                  f'après {100 * tot[1] / tot[2]:.1f} % (phrases meilleures - moins bonnes : {tot[4]:+d})')
        for L, v in sorted(par_langue.items()):
            print(f'   {L} : {v[3]} phrases, {100 * v[0] / v[2]:.1f} % -> {100 * v[1] / v[2]:.1f} % ({v[4]:+d})')
    ign = [(f, r.get('ignore') or r.get('erreur')) for f, r in R.items() if 'phrases' not in r]
    print(f'{len(ign)} chants écartés :', ', '.join(sorted({str(x[1])[:30] for x in ign})))


def main():
    if sys.argv[1] == 'resume':
        resume(sys.argv[2] if len(sys.argv) > 2 else 'essais/banc_articulation.json')
        return
    opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    racine_avant = opts['avant']
    racine_base = opts.get('base', racine_avant)
    sortie = opts.get('sortie', 'essais/banc_articulation.json')
    cand, n_reg, n_ctl = choix(int(pos[0]), int(pos[1]), int(opts.get('graine', 1)), racine_base)
    R = json.load(open(sortie, encoding='utf-8')) if Path(sortie).exists() else {}
    voulu = {'reglage': n_reg, 'controle': n_ctl}
    fils = int(opts.get('fils', 3))
    jobs = [(f, j, racine_base, racine_avant, fils) for f, j in cand if f not in R]
    with ProcessPoolExecutor(int(opts.get('travaux', 4))) as ex:
        futs = {}
        attente = list(jobs)

        def bons(j):
            return sum(1 for r in R.values() if r.get('jeu') == j and 'phrases' in r)

        def lance():
            """Lance le prochain chant d'un jeu qui n'a pas encore son compte (chants faits + en cours)."""
            for job in attente:
                if bons(job[1]) + sum(1 for jb in futs.values() if jb[1] == job[1]) < voulu[job[1]]:
                    attente.remove(job)
                    futs[ex.submit(un_chant, job)] = job
                    return True
            return False
        for _ in range(int(opts.get('travaux', 4))):
            lance()
        while futs:
            fu = next(as_completed(futs))
            job = futs.pop(fu)
            f, r = fu.result()
            R[f] = r
            Path(sortie).write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding='utf-8')
            if 'phrases' in r:
                a = sum(p['avant']['ok'] for p in r['phrases']); b = sum(p['apres']['ok'] for p in r['phrases'])
                n = sum(p['n'] for p in r['phrases'])
                print(f"{r['jeu']:8s} {r['langue']} {a}/{n} -> {b}/{n}  {r['secondes']} s  {f}", flush=True)
            else:
                print(f"{r['jeu']:8s} écarté ({r.get('ignore') or r.get('erreur')})  {f}", flush=True)
            lance()
    resume(sortie)


if __name__ == '__main__':
    main()
