"""Écoute A/B d'une règle de prononciation (chantier I) sur les phrases du banc du juge.

Les phrases de banc_juge.py (réglage, chants « validation », jamais apprises par l'oreille) ont déjà deux rendus
sains (sain, sain_bis) faits avec le code d'avant la règle. Pour une règle, chaque phrase qu'elle change (sons ou
temps) est rechantée avec la règle, puis jugée sur les sons qu'on lui a demandés (comme ecoute_prononciation.py).
On compare :
  écart de la règle = score(après) - score(sain) ;
  écart du hasard   = score(sain_bis) - score(sain), sur les mêmes phrases (variation d'un tirage à l'autre).
La règle aide si son écart moyen dépasse nettement celui du hasard (erreur type donnée). Syllabes faibles avant /
après, par langue, et détail par syllabe changée.

Usage (depuis la racine) :
  python -X utf8 essais/ecoute_regles.py <règle> [--langues=fr,la,en] [--fils=4]
  python -X utf8 essais/ecoute_regles.py <règle> --cible=N [--langues=..] [--graine=1]   N phrases changées par la
        règle et par langue, chantées sans et avec elle (livraisons/I/regles/<règle>_cible/)
  python -X utf8 essais/ecoute_regles.py <dossier> --resume
Les rendus « après » sont gardés dans livraisons/I/regles/<règle>/ (reprenable).
"""
import contextlib
import json
import pickle
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant, paroles, projet  # noqa: E402
import banc_juge as bj  # noqa: E402
import controle_paroles as cp  # noqa: E402
import oreille_chant as oc  # noqa: E402

SORTIE = Path('livraisons/I/regles')


@contextlib.contextmanager
def attribut(module, nom, valeur):
    avant = getattr(module, nom)
    setattr(module, nom, valeur)
    try:
        yield
    finally:
        setattr(module, nom, avant)


def regle(nom):
    """(sans, avec) : fabriques de contextes."""
    defs = {
        'uw_it': (paroles, 'SUBSTITUTIONS', {}, {'en/uw': 'it/u'}),
        'uw_fr': (paroles, 'SUBSTITUTIONS', {}, {'en/uw': 'fr/ou'}),
        'uw_uh': (paroles, 'SUBSTITUTIONS', {}, {'en/uw': 'en/uh'}),
        'u_latin': (paroles, 'SUBSTITUTIONS', {'en/uw': 'fr/ou'}, {'en/uw': 'fr/ou', 'it/u': 'fr/ou'}),
    }
    module, attr, a, b = defs[nom]
    return (lambda: attribut(module, attr, a)), (lambda: attribut(module, attr, b))


def plan(evts, syl, tmap, p, ph):
    """Phonèmes et temps de la phrase ph (comparaison avant / après)."""
    t_debut = tmap(evts[min(ph)]['t'])
    for gap, notes in chant.phrases(evts, tmap, p.get('transpose', 0), syl):
        if abs(notes[0]['t0'] - t_debut) < 1e-6:
            return [(a, round(b, 4), round(c, 4)) for a, b, c in chant.plan_phonemes(notes, gap, p['respirations'])]
    return None


def ecoute(nom, langues=('fr', 'la', 'en'), fils=4):
    sans, avec = regle(nom)
    projet.RACINE = bj.RACINE.resolve()
    memo = json.loads((bj.RACINE / 'projets.json').read_text(encoding='utf-8'))
    oreille = oc.Oreille('mel')
    d = SORTIE / nom
    d.mkdir(parents=True, exist_ok=True)
    f_res = d / 'resultats.json'
    res = json.loads(f_res.read_text(encoding='utf-8')) if f_res.exists() else {}
    banques, t0, projets = {}, time.time(), {}
    for f in sorted(bj.DOSSIER.glob('*.pkl')):
        rec = pickle.loads(f.read_bytes())
        if rec['langue'] not in langues or f.stem in res:
            continue
        pid = memo.get(rec['fichier'])
        if pid not in projets:
            projets.clear()
            P = projet.Projet(pid)
            projets[pid] = (P, *P.taches(1.0))
        P, tmap, taches = projets[pid]
        x = next((t for t in taches if t['nom'] == rec['ligne']), None)
        if x is None:
            continue
        reg, ph = P.etat['reglages'], rec['phrase']
        with sans():
            syl_a, rap_a = paroles.Prononciation(reg).ligne(x['evts'])
            plan_a = plan(x['evts'], syl_a, tmap, x['p'], ph)
        with avec():
            syl_b, rap_b = paroles.Prononciation(reg).ligne(x['evts'])
            plan_b = plan(x['evts'], syl_b, tmap, x['p'], ph)
        syl_a = {i: (tuple(t), n, tuple(sorted(v))) for i, (t, n, v) in syl_a.items()}
        syl_b = {i: (tuple(t), n, tuple(sorted(v))) for i, (t, n, v) in syl_b.items()}
        ancien = {i: (tuple(t), n, tuple(sorted(v))) for i, (t, n, v) in rec['syl'].items()}
        if any(syl_a.get(i) != ancien[i] for i in ancien):
            res[f.stem] = {'saute': 'sons sans la règle différents du rendu sain (code changé depuis)'}
            continue
        if plan_a == plan_b:
            res[f.stem] = {'saute': 'phrase inchangée'}
            continue
        cle_b = (x['banque'], x['style'])
        if cle_b not in banques:
            banques.clear()
            banques[cle_b] = chant.Banque(*cle_b, fils)
        fa = d / f'{f.stem}.npy'
        if fa.exists():
            a16 = np.load(fa)
        else:
            with avec():
                a = cp.rend_phrase_seule(banques[cle_b], x['evts'], syl_b, tmap, x['p'], ph)
            a16 = (np.clip(resample_poly(a.astype(np.float64), 160, 441), -1, 1) * 32767).astype(np.int16)
            np.save(fa, a16)
        lang_a = {i: r['langue'] for r in rap_a for i in r['idx']}
        lang_b = {i: r['langue'] for r in rap_b for i in r['idx']}
        out = {'langue': rec['langue']}
        for cote, audio, syl, lang, regle_on in (
                ('sain', np.load(bj.DOSSIER / 'audio' / rec['variantes']['sain']['audio']), syl_a, lang_a, sans),
                ('sain_bis', np.load(bj.DOSSIER / 'audio' / rec['variantes']['sain_bis']['audio']), syl_a, lang_a,
                 sans),
                ('apres', a16, syl_b, lang_b, avec)):
            with regle_on():
                m = cp.mesure_ligne(oreille, audio, cp.SR, x['evts'], syl, tmap, reg, x['p']['respirations'], lang,
                                    garder=set(ph))
            out[cote] = {'score': m['score'], 'faibles': m['faibles'], 'n': m['n'],
                         'syllabes': {s['i']: [s['score'], s['texte'], ' '.join(q[0] for q in s['phones'])]
                                      for s in m['syllabes']}}
        out['changees'] = sorted(i for i in ph if i in syl_b and (syl_b[i] != syl_a.get(i)))
        res[f.stem] = out
        f_res.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
        print(f"{f.stem} ({time.time() - t0:.0f} s) écart {out['apres']['score'] - out['sain']['score']:+.3f} "
              f"(hasard {out['sain_bis']['score'] - out['sain']['score']:+.3f})", flush=True)
    f_res.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
    return resume(res)


def cible(nom, langues=('fr', 'la', 'en'), n=30, graine=1, fils=4):
    """Mode ciblé : phrases du réglage (chants « validation », 80 % des syllabes dans la langue) que la règle change,
    chantées sans et avec la règle (un tirage chacune) et jugées chacune sur ses propres sons."""
    import random
    import abime_paroles as ap
    sans, avec = regle(nom)
    projet.RACINE = bj.RACINE.resolve()
    memo_f = bj.RACINE / 'projets.json'
    memo = json.loads(memo_f.read_text(encoding='utf-8'))
    oreille = oc.Oreille('mel')
    d = SORTIE / f'{nom}_cible'
    d.mkdir(parents=True, exist_ok=True)
    f_res = d / 'resultats.json'
    res = json.loads(f_res.read_text(encoding='utf-8')) if f_res.exists() else {}
    banques, t0 = {}, time.time()
    for L in langues:
        rng = random.Random(f'{graine}:{nom}:{L}')
        fichiers = bj.candidats(L)
        rng.shuffle(fichiers)
        k = sum(1 for r in res.values() if r.get('langue') == L)
        for f in fichiers:
            if k >= n:
                break
            if any(c.startswith(f + '|') for c in res):
                continue
            try:
                P = bj.projet_de(f, memo)
                memo_f.write_text(json.dumps(memo, ensure_ascii=False, indent=0), encoding='utf-8')
                tmap, taches = P.taches(1.0)
            except Exception as e:  # noqa: BLE001
                print(Path(f).name, 'ERREUR', type(e).__name__, e, flush=True)
                continue
            reg = P.etat['reglages']
            rng.shuffle(taches)
            pris = 0
            for x in taches:
                if pris >= bj.PAR_FICHIER or k >= n:
                    break
                with sans():
                    syl_a, rap_a = paroles.Prononciation(reg).ligne(x['evts'])
                with avec():
                    syl_b, rap_b = paroles.Prononciation(reg).ligne(x['evts'])
                lang_a = {i: r['langue'] for r in rap_a for i in r['idx']}
                lang_b = {i: r['langue'] for r in rap_b for i in r['idx']}
                cand = []
                for ph in ap.phrases_candidates(x['evts'], syl_a, tmap):
                    if np.mean([lang_a.get(i) == L for i in ph if i in syl_a]) < bj.PART_LANGUE:
                        continue
                    with sans():
                        pa = plan(x['evts'], syl_a, tmap, x['p'], ph)
                    with avec():
                        pb = plan(x['evts'], syl_b, tmap, x['p'], ph)
                    if pa != pb:
                        cand.append(ph)
                if not cand:
                    continue
                ph = rng.choice(cand)
                cle_b = (x['banque'], x['style'])
                if cle_b not in banques:
                    banques.clear()
                    banques[cle_b] = chant.Banque(*cle_b, fils)
                out = {'langue': L}
                for cote, syl, lang, ctx in (('sain', syl_a, lang_a, sans), ('apres', syl_b, lang_b, avec)):
                    with ctx():
                        a = cp.rend_phrase_seule(banques[cle_b], x['evts'], syl, tmap, x['p'], ph)
                        a16 = (np.clip(resample_poly(a.astype(np.float64), 160, 441), -1, 1) * 32767).astype(np.int16)
                        m = cp.mesure_ligne(oreille, a16, cp.SR, x['evts'], syl, tmap, reg, x['p']['respirations'],
                                            lang, garder=set(ph))
                    out[cote] = {'score': m['score'], 'faibles': m['faibles'], 'n': m['n'],
                                 'syllabes': {s_['i']: [s_['score'], s_['texte'], ' '.join(q[0] for q in s_['phones'])]
                                              for s_ in m['syllabes']}}
                out['changees'] = sorted(i for i in ph if i in syl_b and syl_b[i] != syl_a.get(i))
                res[f'{f}|{x["nom"]}'] = out
                k += 1
                pris += 1
                f_res.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
                if out['apres']['score'] is not None and out['sain']['score'] is not None:
                    print(f"{L} {k}/{n} ({time.time() - t0:.0f} s) écart "
                          f"{out['apres']['score'] - out['sain']['score']:+.3f}", flush=True)
    return resume(res)


def resume(res):
    res = json.loads(json.dumps(res, ensure_ascii=False))  # clés des syllabes en texte, comme relues
    ok = {k: r for k, r in res.items() if 'apres' in r and r['apres']['score'] is not None
          and r['sain']['score'] is not None}
    for r in ok.values():  # mode ciblé : pas de second tirage sain, le hasard n'est pas mesuré
        if 'sain_bis' not in r or r['sain_bis']['score'] is None:
            r['sain_bis'] = r['sain']
    out = {}
    for L in sorted({r['langue'] for r in ok.values()}) + ['tout']:
        g = [r for r in ok.values() if L == 'tout' or r['langue'] == L]
        e = np.array([r['apres']['score'] - r['sain']['score'] for r in g])
        h = np.array([r['sain_bis']['score'] - r['sain']['score'] for r in g])
        fa = {c: sum(r[c]['faibles'] for r in g) / max(1, sum(r[c]['n'] for r in g)) for c in ('sain', 'sain_bis',
                                                                                             'apres')}
        se = lambda v: float(v.std(ddof=1) / np.sqrt(len(v))) if len(v) > 1 else None  # noqa: E731
        out[L] = {'phrases': len(g), 'ecart': round(float(e.mean()), 4), 'erreur_type': se(e),
                  'ecart_hasard': round(float(h.mean()), 4), 'erreur_type_hasard': se(h),
                  'difference': round(float((e - h).mean()), 4), 'erreur_type_difference': se(e - h),
                  'faibles_sain': round(fa['sain'], 4), 'faibles_sain_bis': round(fa['sain_bis'], 4),
                  'faibles_apres': round(fa['apres'], 4)}
        # syllabes changées par la règle (sons) : écart de la syllabe, règle contre hasard
        es, hs = [], []
        for r in g:
            for i in r.get('changees', []):
                k = str(i)
                if k in r['apres']['syllabes'] and k in r['sain']['syllabes'] and k in r['sain_bis']['syllabes']:
                    es.append(r['apres']['syllabes'][k][0] - r['sain']['syllabes'][k][0])
                    hs.append(r['sain_bis']['syllabes'][k][0] - r['sain']['syllabes'][k][0])
        if es:
            es, hs = np.array(es), np.array(hs)
            out[L].update(syllabes_changees=len(es), ecart_syllabes=round(float(es.mean()), 4),
                          erreur_type_syllabes=se(es), hasard_syllabes=round(float(hs.mean()), 4),
                          erreur_type_hasard_syllabes=se(hs))
        o = out[L]
        if es is not None and len(es):
            print(f"      {len(es)} syllabes changées : règle {o['ecart_syllabes']:+.4f} ± "
                  f"{o['erreur_type_syllabes'] or 0:.4f}, hasard {o['hasard_syllabes']:+.4f} ± "
                  f"{o['erreur_type_hasard_syllabes'] or 0:.4f}")
        print(f"{L:5s} {o['phrases']:3d} phrases : règle {o['ecart']:+.4f} ± {o['erreur_type'] or 0:.4f}, hasard "
              f"{o['ecart_hasard']:+.4f} ± {o['erreur_type_hasard'] or 0:.4f} ; faibles {o['faibles_sain']:.1%} / "
              f"{o['faibles_sain_bis']:.1%} -> {o['faibles_apres']:.1%}")
    print(f"sautées : {sum(1 for r in res.values() if 'saute' in r)}")
    return out


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    if 'resume' in opts:
        resume(json.loads((SORTIE / pos[0] / 'resultats.json').read_text(encoding='utf-8')))
    elif 'cible' in opts:
        cible(pos[0], tuple(opts.get('langues', 'fr,la,en').split(',')), int(opts['cible']),
              int(opts.get('graine', 1)), int(opts.get('fils', 4)))
    else:
        ecoute(pos[0], tuple(opts.get('langues', 'fr,la,en').split(',')), int(opts.get('fils', 4)))
