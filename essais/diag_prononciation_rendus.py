"""Syllabes faibles des rendus de banc_naturel.py rangées par cause (chantier voix 4, réglage seulement).

Même mesure que banc_paroles_rendus.py (controle_paroles.mesure_ligne : score de chaque son prévu sur les temps du
plan du rendu jugé), mais gardée son par son, avec ce qu'il faut pour attribuer une cause :

  fredonne   : note sans paroles fredonnée bouche fermée (« m » jugé comme une voyelle) : pas un défaut de diction ;
  voilee     : note grave d'Albus (midi < 42 après transposition), où la voix est voilée (controle_chant) ;
  courte     : voyelle chantée moins de COURTE_VOYELLE s (notes brèves, consonnes voisines qui la grignotent) ;
  souffle    : première syllabe d'une phrase précédée d'une respiration, consonne d'attaque faible ;
  transition : consonne d'attaque faible sur un saut de hauteur d'au moins SAUT demi-tons depuis la note d'avant ;
  grappe     : deux consonnes ou plus en attaque ou en finale, dont une faible ;
  attaque    : consonne d'attaque faible (seule) ;
  finale     : consonne finale faible (seule) ;
  voix       : voyelle faible d'un jeton que la voix rend mal partout (taux de faibles ≥ 1,5 fois celui de la langue) ;
  voyelle    : voyelle faible sans autre cause ;
  autre      : aucun son faible repéré (score bas par cumul).

Chaque syllabe faible reçoit toutes ses causes et une principale (la première de la liste). On donne aussi le déficit
(1 - score) moyen par tranche de durée de voyelle, de saut de hauteur et par position du son, pour voir où se perd la
prononciation au-delà du seuil.

Usage : python -X utf8 essais/diag_prononciation_rendus.py <rendu> [--jeu=reglage] [--exemples=6] [--sortie=f.json]
        python -X utf8 essais/diag_prononciation_rendus.py compare <rendu A> <rendu B> [--jeu=reglage|controle]
            écart B - A apparié par ligne (IC 95 % par tirage des lignes) sur des sous-ensembles de sons : consonnes
            d'attaque selon le saut de hauteur, en début de phrase, consonnes finales, voyelles brèves ; au contrôle,
            seuls les totaux par sous-ensemble sont donnés (jamais ligne par ligne).
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(RACINE / 'essais'))

SEUIL = 0.25
COURTE_VOYELLE = 0.15
SAUT = 3
GRAVE_ALBUS = 42
CAUSES = ('fredonne', 'voilee', 'courte', 'souffle', 'transition', 'grappe', 'attaque', 'finale', 'voix', 'voyelle', 'autre')


def mesure_detail(dossier, jeu='reglage'):
    """{id: [syllabe]} ; syllabe = mesure de controle_paroles + temps des sons du plan, saut, souffle, banque."""
    import banc_naturel as B
    import controle_paroles as CP
    import oreille_chant as oc
    from moteur import chant
    dossier = Path(dossier)
    f = dossier / f'diag_{jeu}.json'
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    oreille = oc.Oreille(CP.OREILLE, 4)
    meta = json.loads((dossier / 'rendu.json').read_text(encoding='utf-8'))
    out = {}
    for x in B.echantillon(jeu):
        if x['id'] not in meta['lignes']:
            continue
        p = dict(x['p'], **meta['reglages'])
        audio, sr = B.lit_wav(dossier / f"{x['id']}.wav")
        tm = B._Decale(x['tmap'], meta['lignes'][x['id']]['decalage'])
        langues = {i: x['langue'] for i in x['syl']}
        plan = CP.plan_ligne(x['evts'], x['syl'], tm, chant.respiration(p), p=p)
        r = CP.mesure_ligne(oreille, audio, sr, x['evts'], x['syl'], tm, {}, chant.respiration(p), langues, p=p)
        info = {}
        for ph in plan:
            for k, s in enumerate(ph['syllabes']):
                if s['i'] is None:
                    continue
                prec = next((e for e in reversed(x['evts'][:s['i']]) if e['pitch'] is not None), None)
                info[s['i']] = {'premiere': k == 0, 'gap': ph.get('gap'),
                                'saut': None if prec is None else abs(x['evts'][s['i']]['pitch'] - prec['pitch']),
                                'temps': [(round(d, 3), round(e, 3)) for _, d, e, _ in s['phones']],
                                'noyau_k': next(j for j, q in enumerate(s['phones']) if q[3])}
        syls = []
        for s in r['syllabes']:
            s = dict(s, **info.get(s['i'], {}), banque=x['banque'],
                     midi=x['evts'][s['i']]['pitch'] + p.get('transpose', 0))
            syls.append(s)
        out[x['id']] = syls
        if jeu == 'reglage':
            print(x['id'], r['score'], f"{r['faibles']}/{r['n']} faibles", flush=True)
    f.write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    return out


def _souffle(s):
    return bool(s.get('premiere'))


def causes(s, taux_jeton, taux_langue):
    """Causes d'une syllabe faible, la principale d'abord."""
    out = []
    k = s['noyau_k']
    jet, tps, ph = s['jetons'], s['temps'], s['phones']
    # phones de la mesure : sans les sons muets ; on les rattache aux jetons par l'ordre et la nature (avant / après
    # le noyau)
    av = [p for p in ph[:next((j for j, p in enumerate(ph) if p[2]), len(ph))]]
    ap = [p for p in ph[next((j for j, p in enumerate(ph) if p[2]), len(ph)) + 1:]]
    vo = next((p for p in ph if p[2]), None)
    dv = tps[k][1] - tps[k][0]
    att_f = [p for p in av if p[1] < SEUIL]
    fin_f = [p for p in ap if p[1] < SEUIL]
    if not s['texte'] and s['jetons'] == ['fr/m']:
        out.append('fredonne')
    if s['banque'] == 'albus' and s['midi'] < GRAVE_ALBUS:
        out.append('voilee')
    if dv < COURTE_VOYELLE:
        out.append('courte')
    if att_f and _souffle(s):
        out.append('souffle')
    if att_f and s.get('saut') is not None and s['saut'] >= SAUT:
        out.append('transition')
    if (len(av) >= 2 and att_f) or (len(ap) >= 2 and fin_f):
        out.append('grappe')
    if att_f:
        out.append('attaque')
    if fin_f:
        out.append('finale')
    if vo is not None and vo[1] < SEUIL:
        if taux_jeton.get(s['noyau'], 0) >= 1.5 * taux_langue.get(s['langue'], 1):
            out.append('voix')
        out.append('voyelle')
    return list(dict.fromkeys(out)) or ['autre']


def analyse(res, exemples=6):
    S = [s for syls in res.values() for s in syls]
    par_jeton, par_langue = collections.defaultdict(list), collections.defaultdict(list)
    for s in S:
        par_jeton[s['noyau']].append(s['score'] < SEUIL)
        par_langue[s['langue']].append(s['score'] < SEUIL)
    taux_jeton = {j: float(np.mean(v)) for j, v in par_jeton.items() if len(v) >= 10}
    taux_langue = {L: float(np.mean(v)) for L, v in par_langue.items()}
    out = {'syllabes': len(S), 'score': round(float(np.mean([s['score'] for s in S])), 4)}
    for L in ('fr', 'la', 'en', 'tout'):
        g = [s for s in S if L == 'tout' or s['langue'] == L]
        fa = [s for s in g if s['score'] < SEUIL]
        toutes, princ, ex = collections.Counter(), collections.Counter(), collections.defaultdict(list)
        for s in fa:
            c = causes(s, taux_jeton, taux_langue)
            toutes.update(c)
            princ[c[0]] += 1
            if len(ex[c[0]]) < exemples:
                ex[c[0]].append(f"{s['texte']} ({' '.join(f'{p[0]}:{p[1]:.2f}' for p in s['phones'])}; "
                                f"voy {s['temps'][s['noyau_k']][1] - s['temps'][s['noyau_k']][0]:.2f} s, "
                                f"midi {s['midi']}, saut {s.get('saut')}, {s['banque']})")
        out[L] = {'syllabes': len(g), 'score': round(float(np.mean([s['score'] for s in g])), 4) if g else None,
                  'faibles': len(fa), 'principale': {c: princ[c] for c in CAUSES if princ[c]},
                  'toutes': {c: toutes[c] for c in CAUSES if toutes[c]}, 'exemples': dict(ex)}
        print(f'== {L} : {len(fa)} faibles sur {len(g)} syllabes ({len(fa) / max(1, len(g)):.1%}), '
              f'score {out[L]["score"]}')
        for c in CAUSES:
            if toutes[c]:
                print(f'   {c:11s} principale {princ[c]:4d} ({princ[c] / max(1, len(fa)):5.1%})   '
                      f'toutes {toutes[c]:4d} ({toutes[c] / max(1, len(fa)):5.1%})')
        if L == 'tout':
            for c in CAUSES:
                for e in ex.get(c, []):
                    print(f'      {c}: {e}')
    out['tranches'] = tranches(S)
    out['jetons'] = {j: {'n': len(par_jeton[j]), 'faibles': round(v, 3)}
                     for j, v in sorted(taux_jeton.items(), key=lambda x: -x[1])}
    return out


def _tab(nom, lignes):
    print(f'-- {nom}')
    for lab, v in lignes:
        if v:
            print(f'   {lab:22s} n={len(v):5d}  score {np.mean(v):.3f}  faibles {np.mean(np.array(v) < SEUIL):5.1%}')
    return {lab: {'n': len(v), 'score': round(float(np.mean(v)), 4), 'faibles': round(float(np.mean(np.array(v) <
                                                                                                    SEUIL)), 4)}
            for lab, v in lignes if v}


def tranches(S):
    """Scores par tranche : durée de voyelle, saut de hauteur, position du son, banque et registre."""
    out = {}
    bins = [(0, .1), (.1, .15), (.15, .2), (.2, .3), (.3, .5), (.5, 1), (1, 99)]
    dv = lambda s: s['temps'][s['noyau_k']][1] - s['temps'][s['noyau_k']][0]  # noqa: E731
    out['voyelle_duree_syllabe'] = _tab('syllabe selon la durée de sa voyelle (s)', [
        (f'{a}-{b}', [s['score'] for s in S if a <= dv(s) < b]) for a, b in bins])
    vo = [(dv(s), p[1]) for s in S for p in s['phones'] if p[2]]
    out['voyelle_duree_son'] = _tab('voyelle seule selon sa durée (s)', [
        (f'{a}-{b}', [v for d, v in vo if a <= d < b]) for a, b in bins])
    cons = []
    for s in S:
        k = next((j for j, p in enumerate(s['phones']) if p[2]), None)
        if k is None:
            continue
        for j, p in enumerate(s['phones']):
            if j != k:
                cons.append(('attaque' if j < k else 'finale', p[3], p[1], s, p[0]))
    out['consonne_position'] = _tab('consonnes selon la position', [
        (pos, [v for q, _, v, _, _ in cons if q == pos]) for pos in ('attaque', 'finale')])
    cb = [(0, .03), (.03, .05), (.05, .07), (.07, .1), (.1, 99)]
    for pos in ('attaque', 'finale'):
        out[f'{pos}_duree'] = _tab(f'consonnes {pos} selon leur durée (s)', [
            (f'{a}-{b}', [v for q, d, v, _, _ in cons if q == pos and a <= d < b]) for a, b in cb])
    out['attaque_saut'] = _tab('consonnes d\'attaque selon le saut de hauteur (demi-tons)', [
        (lab, [v for q, _, v, s, _ in cons if q == 'attaque' and s.get('saut') is not None and f(s['saut'])])
        for lab, f in (('0', lambda x: x == 0), ('1-2', lambda x: 1 <= x <= 2), ('3-4', lambda x: 3 <= x <= 4),
                       ('5+', lambda x: x >= 5))])
    out['attaque_phrase'] = _tab('consonnes d\'attaque : début de phrase ou non', [
        ('début de phrase', [v for q, _, v, s, _ in cons if q == 'attaque' and s.get('premiere')]),
        ('dans la phrase', [v for q, _, v, s, _ in cons if q == 'attaque' and not s.get('premiere')])])
    out['registre'] = _tab('syllabes selon la banque et la hauteur', [
        (lab, [s['score'] for s in S if f(s)]) for lab, f in (
            ('albus < 42', lambda s: s['banque'] == 'albus' and s['midi'] < 42),
            ('albus 42-47', lambda s: s['banque'] == 'albus' and 42 <= s['midi'] < 48),
            ('albus >= 48', lambda s: s['banque'] == 'albus' and s['midi'] >= 48),
            ('llane < 60', lambda s: s['banque'] == 'llane' and s['midi'] < 60),
            ('llane 60-71', lambda s: s['banque'] == 'llane' and 60 <= s['midi'] < 72),
            ('llane >= 72', lambda s: s['banque'] == 'llane' and s['midi'] >= 72))])
    par_son = collections.defaultdict(list)
    for q, _, v, s, api in cons:
        par_son[(q, api)].append(v)
    out['consonnes_sons'] = _tab('consonnes les plus faibles (≥ 15 occurrences)', sorted(
        [(f'{q} {a}', v) for (q, a), v in par_son.items() if len(v) >= 15], key=lambda x: np.mean(x[1]))[:14])
    return out


SOUS_ENSEMBLES = {
    'attaque saut 0': lambda q, s: q == 'a' and s.get('saut') == 0 and not s.get('premiere'),
    'attaque saut 1-2': lambda q, s: q == 'a' and s.get('saut') in (1, 2) and not s.get('premiere'),
    'attaque saut 3+': lambda q, s: q == 'a' and (s.get('saut') or 0) >= 3 and not s.get('premiere'),
    'attaque début de phrase': lambda q, s: q == 'a' and s.get('premiere'),
    'finale': lambda q, s: q == 'f',
    'voyelle brève (< 0,2 s)': lambda q, s: q == 'v' and s['temps'][s['noyau_k']][1] - s['temps'][s['noyau_k']][0]
    < 0.2,
    'voyelle': lambda q, s: q == 'v',
}


def _sons(syls):
    """[(clé, position a/v/f, score, syllabe)] ; clé = (i, rang du son) pour apparier deux rendus."""
    out = []
    for s in syls:
        k = next((j for j, p in enumerate(s['phones']) if p[2]), None)
        if k is None:
            continue
        for j, p in enumerate(s['phones']):
            out.append(((s['i'], j), 'v' if j == k else 'a' if j < k else 'f', p[1], s))
    return out


def compare(a, b, jeu='reglage', tirages=1000):
    """Écart B - A sur chaque sous-ensemble de sons, apparié son par son, IC par tirage des lignes."""
    ra, rb = mesure_detail(a, jeu), mesure_detail(b, jeu)
    ids = [i for i in ra if i in rb]
    par = {}
    for i in ids:
        sa = {c: (q, v, s) for c, q, v, s in _sons(ra[i])}
        sb = {c: v for c, _, v, _ in _sons(rb[i])}
        for nom, f in SOUS_ENSEMBLES.items():
            d = [(sa[c][1], sb[c]) for c in sa if c in sb and f(sa[c][0], sa[c][2])]
            par.setdefault(nom, {})[i] = d
    rng = np.random.default_rng(0)
    out = {}
    for nom, lignes in par.items():
        tous = [x for v in lignes.values() for x in v]
        if not tous:
            continue
        A, B_ = np.mean([x for x, _ in tous]), np.mean([y for _, y in tous])
        boot = []
        for _ in range(tirages):
            k = [ids[j] for j in rng.integers(0, len(ids), len(ids))]
            t = [x for i in k for x in lignes.get(i, [])]
            if t:
                boot.append(np.mean([y - x for x, y in t]))
        lo, hi = np.percentile(boot, [2.5, 97.5])
        out[nom] = {'n': len(tous), 'A': round(float(A), 4), 'B': round(float(B_), 4), 'B-A': round(float(B_ - A), 4),
                    'ic95': [round(float(lo), 4), round(float(hi), 4)],
                    'verdict': 'B mieux' if lo > 0 else 'B moins bien' if hi < 0 else 'pas sûr'}
        print(f"{nom:26s} n={len(tous):5d}  {A:.3f} -> {B_:.3f}  {B_ - A:+.4f}  IC [{lo:+.4f} ; {hi:+.4f}]  "
              f"{out[nom]['verdict']}")
    return out


def main(argv):
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], True) for a in argv[1:] if a.startswith('--'))
    pos = [a for a in argv[1:] if not a.startswith('--')]
    jeu = opts.get('jeu', 'reglage')
    if pos[0] == 'compare':
        out = compare(pos[1], pos[2], jeu)
        if 'sortie' in opts:
            Path(opts['sortie']).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
        return
    if jeu != 'reglage':
        sys.exit('diagnostic : réglage seulement (le contrôle ne se regarde pas syllabe par syllabe)')
    out = analyse(mesure_detail(pos[0], jeu), int(opts.get('exemples', 6)))
    if 'sortie' in opts:
        Path(opts['sortie']).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv)
