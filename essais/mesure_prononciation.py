"""Mesure avant / après du chantier I sur un échantillon stratifié fixe de la base (réglage et contrôle).

La base chantée (audio de controle_chant.py) n'est pas sur le portable, et la rechanter en entier prendrait des
jours en x64 émulé. On tire donc, une fois pour toutes (graine fixe), des phrases de la base par jeu (réglage hors
chants appris par l'oreille, contrôle) et par langue (fr, la, en, autres) ; chacune est chantée deux fois :
  - avant : règles du chantier I coupées (voix de main) ;
  - après : code de la branche.
Chaque rendu est jugé sur les sons qu'on lui a demandés, par le juge d'avant (table jeton -> son d'avant, sans
voyelles voisines) et par le juge d'après. Résultat par jeu et par langue : score moyen et syllabes faibles.
Le contrôle n'est affiché qu'en résumé (jamais phrase par phrase) ; rien n'y est réglé.

Usage (depuis la racine) :
  python -X utf8 essais/mesure_prononciation.py rend N [--jeux=reglage,controle] [--fils=4]   N phrases par jeu et langue
  python -X utf8 essais/mesure_prononciation.py resume
Sortie : livraisons/I/mesure/ (audio et mesures ; reprenable).
"""
import contextlib
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant, paroles, projet  # noqa: E402
import abime_paroles as ap  # noqa: E402
import banc_juge as bj  # noqa: E402
import controle_paroles as cp  # noqa: E402
import jeux  # noqa: E402
import oreille_chant as oc  # noqa: E402

DOSSIER = Path('livraisons/I/mesure')
LANGUES = ('fr', 'la', 'en', 'autres')
# règles du chantier I (module, drapeau) : coupées pour le rendu « avant »
REGLES = [(paroles, 'SUBSTITUTIONS', {})]


@contextlib.contextmanager
def regles(on):
    avant = [getattr(m, a) for m, a, _ in REGLES]
    if not on:
        for m, a, sans in REGLES:
            setattr(m, a, sans)
    try:
        yield
    finally:
        for (m, a, _), v in zip(REGLES, avant):
            setattr(m, a, v)


@contextlib.contextmanager
def juge(nouveau):
    a, v = cp.API_ANCIEN, cp.VOISINES
    if not nouveau:
        cp.API_ANCIEN, cp.VOISINES = True, {}
    try:
        yield
    finally:
        cp.API_ANCIEN, cp.VOISINES = a, v


def langue_de(lang, ph, syl):
    L = [lang.get(i, '?') for i in ph if i in syl]
    m = max(set(L), key=L.count)
    if L.count(m) < bj.PART_LANGUE * len(L):
        return None
    return m if m in ('fr', 'la', 'en') else 'autres'


def rend(n, jeux_=('reglage', 'controle'), graine=1, fils=4):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    projet.RACINE = bj.RACINE.resolve()
    memo_f = bj.RACINE / 'projets.json'
    memo = json.loads(memo_f.read_text(encoding='utf-8'))
    appris = oc.Oreille('mel').chants
    f_res = DOSSIER / 'mesures.json'
    res = json.loads(f_res.read_text(encoding='utf-8')) if f_res.exists() else {}
    corpus = json.loads(bj.CORPUS_BASE.read_text(encoding='utf-8'))
    oreille = oc.Oreille('mel')
    banques, t0 = {}, time.time()
    for jeu in jeux_:
        rng = random.Random(f'{graine}:{jeu}')
        fichiers = sorted(f for f, r in corpus.items() if 'lignes' in r and jeux.jeu(f) == jeu and f not in appris)
        rng.shuffle(fichiers)
        compte = {L: sum(1 for r in res.values() if r['jeu'] == jeu and r['langue'] == L) for L in LANGUES}
        for f in fichiers:
            if all(compte[L] >= n for L in LANGUES):
                break
            if any(r['fichier'] == f for r in res.values()):
                continue
            try:
                P = bj.projet_de(f, memo)
                memo_f.write_text(json.dumps(memo, ensure_ascii=False, indent=0), encoding='utf-8')
                tmap, taches = P.taches(1.0)
            except Exception as e:  # noqa: BLE001
                print('ERREUR de lecture', type(e).__name__, flush=True)
                continue
            reg = P.etat['reglages']
            rng.shuffle(taches)
            pris = 0
            for x in taches:
                if pris >= bj.PAR_FICHIER:
                    break
                with regles(False):
                    syl_a, rap_a = paroles.Prononciation(reg).ligne(x['evts'])
                syl_b, rap_b = paroles.Prononciation(reg).ligne(x['evts'])
                lang_a = {i: r['langue'] for r in rap_a for i in r['idx']}
                lang_b = {i: r['langue'] for r in rap_b for i in r['idx']}
                cand = [(ph, langue_de(lang_a, ph, syl_a)) for ph in ap.phrases_candidates(x['evts'], syl_a, tmap)]
                cand = [(ph, L) for ph, L in cand if L and compte[L] < n]
                if not cand:
                    continue
                ph, L = rng.choice(cand)
                cle_b = (x['banque'], x['style'])
                if cle_b not in banques:
                    banques.clear()
                    banques[cle_b] = chant.Banque(*cle_b, fils)
                cle = f'{jeu}_{len(res):04d}'
                out = {'fichier': f, 'ligne': x['nom'], 'jeu': jeu, 'langue': L}
                for cote, syl, lang, on in (('avant', syl_a, lang_a, False), ('apres', syl_b, lang_b, True)):
                    with regles(on):
                        a = cp.rend_phrase_seule(banques[cle_b], x['evts'], syl, tmap, x['p'], ph)
                        a16 = (np.clip(resample_poly(a.astype(np.float64), 160, 441), -1, 1) * 32767).astype(np.int16)
                        np.save(DOSSIER / f'{cle}_{cote}.npy', a16)
                        for nouveau in (False, True):
                            with juge(nouveau):
                                m = cp.mesure_ligne(oreille, a16, cp.SR, x['evts'], syl, tmap, reg,
                                                    x['p']['respirations'], lang, garder=set(ph))
                            out[f"{cote}_{'nouveau' if nouveau else 'ancien'}"] = {
                                's': [s_['score'] for s_ in m['syllabes']],
                                'langues': [s_['langue'] for s_ in m['syllabes']]}
                res[cle] = out
                compte[L] += 1
                pris += 1
                f_res.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
                print(f"{jeu} {L} {compte[L]}/{n} ({time.time() - t0:.0f} s)", flush=True)
    resume(res)


def resume(res, seuil=cp.SEUIL):
    out = {}
    for jeu in ('reglage', 'controle'):
        for L in LANGUES + ('tout',):
            g = [r for r in res.values() if r['jeu'] == jeu and (L == 'tout' or r['langue'] == L)]
            if not g:
                continue
            o = {'phrases': len(g)}
            for k in ('avant_ancien', 'apres_ancien', 'avant_nouveau', 'apres_nouveau'):
                s = np.array([x for r in g for x in r[k]['s']])
                o[k] = {'syllabes': len(s), 'score': round(float(s.mean()), 4),
                        'faibles': round(float(np.mean(s < seuil)), 4)}
            e = np.array([np.mean(r['apres_nouveau']['s']) - np.mean(r['avant_nouveau']['s']) for r in g
                          if r['apres_nouveau']['s'] and r['avant_nouveau']['s']])
            o['ecart_phrase'] = round(float(e.mean()), 4)
            o['erreur_type'] = round(float(e.std(ddof=1) / np.sqrt(len(e))), 4) if len(e) > 1 else None
            out[f'{jeu}/{L}'] = o
            print(f"{jeu:8s} {L:6s} {len(g):3d} phr. | juge ancien : avant {o['avant_ancien']['score']:.3f} "
                  f"({o['avant_ancien']['faibles']:.1%}) après {o['apres_ancien']['score']:.3f} "
                  f"({o['apres_ancien']['faibles']:.1%}) | juge nouveau : avant {o['avant_nouveau']['score']:.3f} "
                  f"({o['avant_nouveau']['faibles']:.1%}) après {o['apres_nouveau']['score']:.3f} "
                  f"({o['apres_nouveau']['faibles']:.1%}) | écart {o['ecart_phrase']:+.4f} ± {o['erreur_type'] or 0:.4f}")
    (DOSSIER / 'resume.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    return out


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    if pos[0] == 'rend':
        rend(int(pos[1]), tuple(opts.get('jeux', 'reglage,controle').split(',')), int(opts.get('graine', 1)),
             int(opts.get('fils', 4)))
    else:
        resume(json.loads((DOSSIER / 'mesures.json').read_text(encoding='utf-8')))
