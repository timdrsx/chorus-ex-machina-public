"""Contrôle d'écoute du chantier A, par échantillon : des phrases dont paroles.py (cette branche) change les sons sont
chantées deux fois par le chant.py de la branche, avec les sons d'avant (--avant de banc_prononciation : ni phrase
d'un bloc, ni recollage, ni arbitre, ni enchaînement) et avec ceux d'après, puis jugées par l'oreille de
controle_paroles.py (sonde mel). Chaque rendu est jugé sur les sons qu'on lui a demandés : l'écart (après - avant)
dit si la voix chante les nouveaux sons aussi nettement que les anciens. Il ne dit pas que les nouveaux sons sont
justes (c'est le rôle des pièges de tests/test_prononciation.py) ; un recul signale des sons que la voix rend mal.

Échantillon : lignes du corpus (essais/corpus_prononciation.py) du jeu demandé, hors chants appris par l'oreille ;
une phrase changée par ligne (4 syllabes ou plus, 15 s au plus), tirées au hasard (graine fixe). Les PDF tirés sont
relus par l'appli (projets dans livraisons/A/projets) pour avoir les temps, les voix et leurs réglages.

Usage (depuis la racine) :
  python -X utf8 essais/ecoute_prononciation.py reglage|controle N [--graine=1] [--fils=4] [--sortie=f.json]
  python -X utf8 essais/ecoute_prononciation.py resume f.json
Reprenable : les phrases déjà jugées dans --sortie (défaut livraisons/A/ecoute_<jeu>.json) ne sont pas refaites.
Durée : une à deux minutes par phrase sur le portable ARM (deux rendus et deux écoutes).
"""
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant, paroles, projet  # noqa: E402
import abime_paroles as ap  # noqa: E402
import banc_prononciation as bp  # noqa: E402
import controle_paroles as cp  # noqa: E402
import oreille_chant as oc  # noqa: E402

RACINE = Path('livraisons/A/projets')


def format_syl(out):
    return {i: (tuple(t), n, tuple(sorted(v))) for i, (t, n, v) in out.items()}


def changees(corpus, jeu, exclus):
    """[(pdf, ligne, indices d'évènements des syllabes changées)] pour le jeu."""
    out = []
    for f, r in sorted(corpus.items()):
        if r.get('jeu') != jeu or 'lignes' not in r or f in exclus:
            continue
        reg = {'langues': r['langues']}
        Pa, Pb = paroles.Prononciation(dict(reg, **bp.AVANT)), paroles.Prononciation(reg)
        for nom, evts in r['lignes'].items():
            ev = [{'pitch': None} if e is None else {'pitch': 60, **e} for e in evts]
            a, b = Pa.ligne(ev)[0], Pb.ligne(ev)[0]
            ch = sorted(i for i in b if a.get(i, (None,))[0] != b[i][0])
            if ch:
                out.append((f, nom, ch))
    return out


def projet_de(f, memo):
    if f in memo:
        try:
            return projet.Projet(memo[f])
        except KeyError:
            pass
    P = projet.Projet.creer(Path(f).name, Path(f).read_bytes())
    P.lire()
    memo[f] = P.id
    return P


def juge(jeu, n, graine=1, fils=4, sortie=None):
    projet.RACINE = RACINE.resolve()
    RACINE.mkdir(parents=True, exist_ok=True)
    memo_f = RACINE / 'projets.json'
    memo = json.loads(memo_f.read_text(encoding='utf-8')) if memo_f.exists() else {}
    sortie = Path(sortie or f'livraisons/A/ecoute_{jeu}.json')
    fait = json.loads(sortie.read_text(encoding='utf-8')) if sortie.exists() else {}
    oreille = oc.Oreille('mel')
    corpus = json.loads(bp.CORPUS.read_text(encoding='utf-8'))
    cand = changees(corpus, jeu, oreille.chants)
    rng = random.Random(graine)
    rng.shuffle(cand)
    print(f'{len(cand)} lignes changées dans le jeu {jeu} ; échantillon de {n}', flush=True)
    banques, t0, pris = {}, time.time(), 0
    for f, nom, ch in cand:
        if pris >= n:
            break
        cle = f'{f}|{nom}'
        if cle in fait:
            pris += 'erreur' not in fait[cle]
            continue
        try:
            P = projet_de(f, memo)
            memo_f.write_text(json.dumps(memo, ensure_ascii=False, indent=0), encoding='utf-8')
            tmap, taches = P.taches(1.0)
            x = next((t for t in taches if t['nom'] == nom), None)
            if x is None:
                continue
            reg = P.etat['reglages']
            out_a, rap_a = paroles.Prononciation(dict(reg, **bp.AVANT)).ligne(x['evts'])
            out_b, rap_b = paroles.Prononciation(reg).ligne(x['evts'])
            syl_a, syl_b = format_syl(out_a), format_syl(out_b)
            ch = {i for i in syl_b if syl_a.get(i, (None,))[0] != syl_b[i][0]}
            phr = [ph for ph in ap.phrases_candidates(x['evts'], syl_b, tmap) if ch & set(ph)]
            if not phr:
                continue
            ph = rng.choice(phr)
            cle_b = (x['banque'], x['style'])
            if cle_b not in banques:
                banques.clear()
                banques[cle_b] = chant.Banque(*cle_b, fils)
            res = {'fichier': f, 'ligne': nom}
            for cote, syl, rap in (('avant', syl_a, rap_a), ('apres', syl_b, rap_b)):
                langues = {i: r['langue'] for r in rap for i in r['idx']}
                audio = cp.rend_phrase_seule(banques[cle_b], x['evts'], syl, tmap, x['p'], ph)
                m = cp.mesure_ligne(oreille, audio, chant.SR, x['evts'], syl, tmap, reg, x['p']['respirations'],
                                    langues, garder=set(ph))
                res[cote] = {'score': m['score'], 'faibles': m['faibles'], 'n': m['n']}
                if jeu == 'reglage':  # détail par syllabe, pour le diagnostic (jamais pour le contrôle)
                    res[cote]['syllabes'] = [[s_['i'], s_['score'], ' '.join(p_[0] for p_ in s_['phones'])]
                                             for s_ in m['syllabes']]
                if cote == 'apres':
                    L = [langues.get(i, '?') for i in ph if i in syl]
                    res['langue'] = max(set(L), key=L.count)
                    res['changees'] = len(ch & set(ph))
                    res['texte'] = ' '.join(x['evts'][i].get('texte') or '' for i in ph)
            if res['avant']['score'] is None or res['apres']['score'] is None:
                continue
            res['ecart'] = round(res['apres']['score'] - res['avant']['score'], 4)
        except Exception as e:  # noqa: BLE001
            print(Path(f).name, nom, 'ERREUR', type(e).__name__, e, flush=True)
            res = {'erreur': f'{type(e).__name__}: {e}'}
        fait[cle] = res
        pris += 'erreur' not in res
        tmp = sortie.with_suffix('.tmp')
        tmp.write_text(json.dumps(fait, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(sortie)
        if 'ecart' in res:
            montre = jeu == 'reglage'
            print(f"{pris}/{n} ({time.time() - t0:.0f} s) {res['langue']} écart {res['ecart']:+.3f}"
                  + (f" : {res['texte'][:60]}" if montre else ''), flush=True)
    resume(fait)


def resume(fait):
    res = [r for r in fait.values() if 'ecart' in r]
    if not res:
        print('rien de jugé')
        return
    out = {}
    for L in sorted({r['langue'] for r in res}) + ['tout']:
        g = [r for r in res if L == 'tout' or r['langue'] == L]
        e = np.array([r['ecart'] for r in g])
        fa = {c: sum(r[c]['faibles'] for r in g) / max(1, sum(r[c]['n'] for r in g)) for c in ('avant', 'apres')}
        out[L] = {'phrases': len(g), 'score_avant': round(float(np.mean([r['avant']['score'] for r in g])), 4),
                  'score_apres': round(float(np.mean([r['apres']['score'] for r in g])), 4),
                  'faibles_avant': round(fa['avant'], 4), 'faibles_apres': round(fa['apres'], 4),
                  'ecart': round(float(e.mean()), 4),
                  'erreur_type': round(float(e.std(ddof=1) / np.sqrt(len(e))), 4) if len(e) > 1 else None,
                  'sous_bruit': int(sum(e < -cp.BRUIT_PHRASE)), 'au_dessus_bruit': int(sum(e > cp.BRUIT_PHRASE))}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    if pos[0] == 'resume':
        resume(json.loads(Path(pos[1]).read_text(encoding='utf-8')))
    else:
        juge(pos[0], int(pos[1]), int(opts.get('graine', 1)), int(opts.get('fils', 4)), opts.get('sortie'))
