"""Contrôle d'écoute du chantier B (langue des paroles), par échantillon.

Pour des phrases de la base dont la langue change entre paroles.py de référence (révision git, défaut main)
et la branche (langue.py) : la phrase est chantée deux fois par le MÊME chant.py (celui du dépôt courant, même voix,
mêmes réglages), avec les syllabes de l'ancien choix de langue puis avec celles du nouveau ; chaque rendu est jugé
par l'oreille de controle_paroles.py (mesure_ligne) contre ses propres sons prévus. Même calcul de part et d'autre.

Ce que cela mesure : la voix chante-t-elle mieux ou moins bien les sons demandés ? Comme controle_paroles.py, ce
juge ne dit pas si la langue choisie est la bonne (une langue fausse, chantée fidèlement, a un bon score) : c'est le
rôle de banc_langue.py.

Usage (depuis la racine) :
  python -X utf8 essais/ecoute_langue.py reglage 50 [--revision=main] [--sortie=livraisons/B/ecoute_reglage.json]
  python -X utf8 essais/ecoute_langue.py controle 25 ...      (mesure finale : seul le résumé est affiché)
Reprenable : les phrases déjà jugées dans la sortie sont gardées.
"""
import json
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
import banc_langue as bl  # noqa: E402
import controle_paroles as cp  # noqa: E402
from moteur import chant, langue as mlangue, paroles, projet  # noqa: E402

RACINE = Path('livraisons/B/ecoute_projets')


def syl_de(out):
    return {i: (tuple(t), n, tuple(sorted(v))) for i, (t, n, v) in out.items()}


def candidats(jeu, chants_appris, revision, graine):
    """[(fichier, ligne, nombre de syllabes changées)] tirés au sort dans les PDF du jeu, d'après lignes.json."""
    import diff_paroles
    anc = diff_paroles.module_de(revision)
    tout = json.loads(bl.SORTIE.read_text(encoding='utf-8'))
    out = []
    for f, r in tout.items():
        if r.get('origine') != 'base' or r['jeu'] != jeu or 'lignes' not in r or f in chants_appris:
            continue
        lignes = {k: bl._evts(v) for k, v in r['lignes'].items()}
        a, _ = bl.langues_de(anc, lignes)
        n, _ = bl.langues_de(paroles, lignes, mlangue)
        for nom in lignes:
            ch = sum(1 for (L, i), v in a.items() if L == nom and n.get((L, i)) != v)
            if ch:
                out.append((f, nom, ch))
    random.Random(graine).shuffle(out)
    return out, anc


def phrase_changee(x, syl_a, syl_n, tmap, ancien_l, nouv_l):
    """Phrases candidates (4 syllabes ou plus, 15 s au plus) dont au moins une syllabe change de langue."""
    import abime_paroles as ap
    return [ph for ph in ap.phrases_candidates(x['evts'], x['syl'], tmap)
            if any(ancien_l.get(i) != nouv_l.get(i) for i in ph if i in syl_n)]


def main(jeu='reglage', n=50, revision='HEAD', sortie=None, graine=1, par_ligne=1, par_chant=3):
    import oreille_chant as oc
    sortie = Path(sortie or f'livraisons/B/ecoute_{jeu}.json')
    res = json.loads(sortie.read_text(encoding='utf-8')) if sortie.exists() else []
    faits = {(r['fichier'], r['ligne'], tuple(r['phrase'])) for r in res}
    oreille = oc.Oreille('mel', 2)
    cands, anc = candidats(jeu, oreille.chants, revision, graine)
    print(len(cands), 'lignes candidates', flush=True)
    RACINE.mkdir(parents=True, exist_ok=True)
    projet.RACINE = RACINE.resolve()
    index_f = RACINE / 'index.json'
    index = json.loads(index_f.read_text(encoding='utf-8')) if index_f.exists() else {}
    rng = random.Random(graine)
    banques, t0 = {}, time.time()
    par_f = Counter(r['fichier'] for r in res)
    for f, nom, _ in cands:
        if len(res) >= n:
            break
        if par_f[f] >= par_chant:
            continue
        if f not in index:
            P = projet.Projet.creer(f'{len(index):03d}.pdf', Path(f).read_bytes())
            P.lire()
            index[f] = P.id
            index_f.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding='utf-8')
        P = projet.Projet(index[f])
        if P.etat.get('statut') != 'pret':
            continue
        tmap, taches = P.taches(1.0)
        x = next((t for t in taches if t['nom'] == nom), None)
        if x is None:
            continue
        reg = P.etat['reglages']
        # ancien choix : langues de la pièce par l'ancien devine_langues, puis ligne voix par voix (sans annotation)
        evts_a = [{k: v for k, v in e.items() if k != 'langue'} for e in x['evts']]
        ph_a = bl.phrases_app({k: [{kk: vv for kk, vv in e.items() if kk != 'langue'} for e in L['evts']]
                               for k, L in P.lignes().items()}, anc)
        reg_a = dict(reg, langues=anc.devine_langues(ph_a) if ph_a else ['la'])
        out_a, rap_a = anc.Prononciation(reg_a).ligne(evts_a)
        syl_a = syl_de(out_a)
        lang_a = {i: r['langue'] for r in rap_a for i in r['idx']}
        _, rap_n = paroles.Prononciation(reg).ligne(x['evts'])
        lang_n = {i: r['langue'] for r in rap_n for i in r['idx']}
        phs = [ph for ph in phrase_changee(x, syl_a, x['syl'], tmap, lang_a, lang_n)
               if (f, nom, tuple(ph)) not in faits]
        if not phs:
            continue
        cle_b = (x['banque'], x['style'])
        if cle_b not in banques:
            banques.clear()
            banques[cle_b] = chant.Banque(*cle_b, 2)
        for ph in rng.sample(phs, min(par_ligne, len(phs))):
            mes = {}
            for nom_v, syl, lang, rg in (('avant', syl_a, lang_a, reg_a), ('apres', x['syl'], lang_n, reg)):
                if not all(i in syl for i in ph if x['evts'][i].get('texte')):
                    break
                t1 = time.time()
                audio = cp.rend_phrase_seule(banques[cle_b], x['evts'], syl, tmap, x['p'], ph)
                m = cp.mesure_ligne(oreille, audio, chant.SR, x['evts'], syl, tmap, rg, x['p']['respirations'],
                                    langues=lang, garder=set(ph))
                mes[nom_v] = (m, time.time() - t1)
            if len(mes) < 2 or mes['avant'][0]['score'] is None or mes['apres'][0]['score'] is None:
                continue
            chg = [i for i in ph if i in lang_n and lang_a.get(i) != lang_n.get(i)]
            paire = Counter((lang_a.get(i), lang_n[i]) for i in chg).most_common(1)[0][0]

            def chg_score(m, chg=chg):
                s = [y['score'] for y in m['syllabes'] if y['i'] in chg]
                return round(float(np.mean(s)), 4) if s else None
            a, b = mes['avant'][0], mes['apres'][0]
            res.append({'fichier': f, 'ligne': nom, 'phrase': list(ph), 'avant_langue': paire[0],
                        'apres_langue': paire[1], 'n_changees': len(chg),
                        'avant': a['score'], 'apres': b['score'], 'ecart': round(b['score'] - a['score'], 4),
                        'avant_faibles': a['faibles'], 'apres_faibles': b['faibles'], 'n': b['n'],
                        'avant_changees': chg_score(a), 'apres_changees': chg_score(b),
                        'rendu_s': round(mes['avant'][1] + mes['apres'][1], 1),
                        'texte': ' '.join(x['evts'][i].get('texte', '') for i in ph)[:120] if jeu == 'reglage'
                        else None})
            par_f[f] += 1
            sortie.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
            print(f"{len(res)}/{n} phrases ({time.time() - t0:.0f} s)"
                  + (f" {paire[0]}->{paire[1]} écart {res[-1]['ecart']:+.3f}" if jeu == 'reglage' else ''),
                  flush=True)
    resume(res, jeu)


def resume(res, jeu):
    def bloc(rs):
        e = np.array([r['ecart'] for r in rs])
        ec = [r['apres_changees'] - r['avant_changees'] for r in rs
              if r['apres_changees'] is not None and r['avant_changees'] is not None]
        n = sum(r['n'] for r in rs)
        return {'phrases': len(rs), 'avant': round(float(np.mean([r['avant'] for r in rs])), 4),
                'apres': round(float(np.mean([r['apres'] for r in rs])), 4),
                'ecart': round(float(e.mean()), 4),
                'erreur_type': round(float(e.std(ddof=1) / np.sqrt(len(e))), 4) if len(e) > 1 else None,
                'ecart_syllabes_changees': round(float(np.mean(ec)), 4) if ec else None,
                'faibles_avant': f"{sum(r['avant_faibles'] for r in rs)}/{n}",
                'faibles_apres': f"{sum(r['apres_faibles'] for r in rs)}/{n}",
                'phrases_sous_bruit': round(float(np.mean(e < -cp.BRUIT_PHRASE)), 3),
                'phrases_au_dessus_bruit': round(float(np.mean(e > cp.BRUIT_PHRASE)), 3)}
    if not res:
        print('aucune phrase')
        return
    out = {'jeu': jeu, 'tout': bloc(res), 'par_langue_apres': {}, 'par_changement': {}}
    for L in sorted({r['apres_langue'] for r in res}):
        out['par_langue_apres'][L] = bloc([r for r in res if r['apres_langue'] == L])
    for k in sorted({(r['avant_langue'], r['apres_langue']) for r in res}, key=str):
        rs = [r for r in res if (r['avant_langue'], r['apres_langue']) == k]
        if len(rs) >= 2:
            out['par_changement'][f'{k[0]}->{k[1]}'] = bloc(rs)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    if pos and pos[0] == 'resume':
        resume(json.loads(Path(pos[1]).read_text(encoding='utf-8')), pos[2] if len(pos) > 2 else 'reglage')
    else:
        main(pos[0] if pos else 'reglage', int(pos[1]) if len(pos) > 1 else 50, opts.get('revision', 'main'),
             opts.get('sortie'))
