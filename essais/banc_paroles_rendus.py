"""Prononciation des rendus de l'échantillon de banc_naturel.py (chantier voix 3, étape C).

`controle_paroles.py juge` compare des phrases rechantées aux pistes gardées par `controle_chant.py base`, qui ne
sont que sur le Ryzen. Ce banc juge directement les rendus de banc_naturel.py (mêmes lignes, mêmes .wav) avec la
mesure principale de controle_paroles.py (oreille_chant, score de chaque son prévu sur les temps exacts de
chant.plan_phonemes : ceux du rendu jugé, durées des consonnes du modèle comprises quand p['durees'] le demande).
Chaque ligne a une seule langue (celle de l'échantillon). Comparaison appariée par ligne (tirage des lignes).

Fenêtre commune (chantier voix 4, --commune) : quand A et B n'ont pas le même plan (consonnes plus longues...),
chaque son est jugé, dans les deux rendus, sur l'intersection de ses deux intervalles. Un son allongé n'est donc pas
jugé sur plus de trames que l'autre, ni une voyelle raccourcie sur une consonne : seul compte ce qui s'entend mieux
au même endroit. Contrôle du biais du juge, qui regarde sinon chaque rendu sur son propre plan.

Usage (depuis la racine, x64 .venv) :
  python -X utf8 essais/banc_paroles_rendus.py mesure <rendu> [--jeu=reglage]
  python -X utf8 essais/banc_paroles_rendus.py compare <rendu A> <rendu B> [--jeu=reglage] [--commune]
"""
import json
import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(RACINE / 'essais'))


def mesure(dossier, jeu='reglage', oreille=None):
    import banc_naturel as B
    import controle_paroles as CP
    import oreille_chant as oc
    from moteur import chant
    dossier = Path(dossier)
    f = dossier / f'paroles_{jeu}.json'
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    oreille = oreille or oc.Oreille(CP.OREILLE, 4)
    meta = json.loads((dossier / 'rendu.json').read_text(encoding='utf-8'))
    banques, res = {}, {}
    for x in B.echantillon(jeu):
        if x['id'] not in meta['lignes']:
            continue
        p = dict(x['p'], **meta['reglages'])
        dd = None
        if p.get('durees') in ('modele', 'repartition'):
            bank = banques.setdefault((x['banque'], x['style']), chant.Banque(x['banque'], x['style'], 2))

            def dd(notes, bank=bank, p=p):
                return chant.durees_phrase(bank, [dict(n, midi=n['midi'] + p.get('transpose', 0)) for n in notes],
                                           p)
        audio, sr = B.lit_wav(dossier / f"{x['id']}.wav")
        tm = B._Decale(x['tmap'], meta['lignes'][x['id']]['decalage'])
        langues = {i: x['langue'] for i in x['syl']}
        r = CP.mesure_ligne(oreille, audio, sr, x['evts'], x['syl'], tm, {}, chant.respiration(p), langues,
                            durees_de=dd, p=p)
        res[x['id']] = {'score': r['score'], 'voyelles': r['voyelles'], 'faibles': r['faibles'], 'n': r['n'],
                        'syllabes': [s['score'] for s in r['syllabes']]}
        print(x['id'], r['score'], f"{r['faibles']}/{r['n']} faibles", flush=True)
    f.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
    return res


def _plan(x, meta, banques):
    """Plan de la ligne x tel que le rendu (meta) l'a chanté."""
    import banc_naturel as B
    import controle_paroles as CP
    from moteur import chant
    p = dict(x['p'], **meta['reglages'])
    dd = None
    if p.get('durees') in ('modele', 'repartition'):
        bank = banques.setdefault((x['banque'], x['style']), chant.Banque(x['banque'], x['style'], 2))

        def dd(notes, bank=bank, p=p):
            return chant.durees_phrase(bank, [dict(n, midi=n['midi'] + p.get('transpose', 0)) for n in notes], p)
    tm = B._Decale(x['tmap'], meta['lignes'][x['id']]['decalage'])
    return CP.plan_ligne(x['evts'], x['syl'], tm, chant.respiration(p), dd, p)


def plan_commun(pa, pb):
    """Plan dont chaque son tient l'intersection de ses intervalles dans pa et pb (au moins 10 ms au milieu)."""
    out = []
    for fa, fb in zip(pa, pb):
        syls = []
        for sa, sb in zip(fa['syllabes'], fb['syllabes']):
            ph = []
            for (t, d, f, n), (t2, d2, f2, _) in zip(sa['phones'], sb['phones']):
                assert t == t2, (t, t2)
                a, b = max(d, d2), min(f, f2)
                if b - a < 0.01:
                    m = (a + b) / 2
                    a, b = m - 0.005, m + 0.005
                ph.append((t, a, b, n))
            syls.append(dict(sa, phones=ph))
        out.append(dict(fa, debut=min(fa['debut'], fb['debut']), fin=max(fa['fin'], fb['fin']), syllabes=syls))
    return out


def mesure_commune(a, b, jeu, oreille):
    """({id: mesure de A}, {id: mesure de B}) sur la fenêtre commune des deux plans."""
    import banc_naturel as B
    import controle_paroles as CP
    from scipy.signal import resample_poly
    import math
    a, b = Path(a), Path(b)
    f = b / f'paroles_{jeu}_commune_{a.name}.json'
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    ma = json.loads((a / 'rendu.json').read_text(encoding='utf-8'))
    mb = json.loads((b / 'rendu.json').read_text(encoding='utf-8'))
    banques, ra, rb = {}, {}, {}
    for x in B.echantillon(jeu):
        if x['id'] not in ma['lignes'] or x['id'] not in mb['lignes']:
            continue
        plan = plan_commun(_plan(x, ma, banques), _plan(x, mb, banques))
        langues = {i: x['langue'] for i in x['syl']}
        for d, res in ((a, ra), (b, rb)):
            audio, sr = B.lit_wav(d / f"{x['id']}.wav")
            a16 = resample_poly(audio.astype(np.float64), CP.SR // math.gcd(CP.SR, sr),
                                sr // math.gcd(CP.SR, sr)).astype(np.float32)
            syls = [s for ph in plan for s in CP.mesure_phrase(oreille, a16, ph, x['evts'], langues)]
            sc = [s['score'] for s in syls]
            res[x['id']] = {'score': float(np.mean(sc)) if sc else None, 'n': len(sc),
                            'faibles': int(sum(v < CP.SEUIL for v in sc)), 'syllabes': sc}
        print(x['id'], round(ra[x['id']]['score'] or 0, 4), round(rb[x['id']]['score'] or 0, 4), flush=True)
    out = [ra, rb]
    f.write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    return out


def _stat(res, ids):
    s = [v for i in ids for v in res[i]['syllabes']]
    return float(np.mean(s)), float(np.mean(np.array(s) < 0.25))


def compare(a, b, jeu='reglage', commune=False):
    import controle_paroles as CP
    import oreille_chant as oc
    oreille = oc.Oreille(CP.OREILLE, 4)
    if commune:
        ra, rb = mesure_commune(a, b, jeu, oreille)
    else:
        ra, rb = mesure(a, jeu, oreille), mesure(b, jeu, oreille)
    ids = [i for i in ra if i in rb and ra[i]['n'] and rb[i]['n']]
    (sa, fa), (sb, fb) = _stat(ra, ids), _stat(rb, ids)
    rng = np.random.default_rng(0)
    boot = []
    for _ in range(1000):
        k = [ids[j] for j in rng.integers(0, len(ids), len(ids))]
        boot.append(_stat(rb, k)[0] - _stat(ra, k)[0])
    lo, hi = np.percentile(boot, [2.5, 97.5])
    out = {'lignes': len(ids), 'syllabes': sum(ra[i]['n'] for i in ids), 'score_A': round(sa, 4),
           'score_B': round(sb, 4), 'B-A': round(sb - sa, 4), 'ic95': [round(float(lo), 4), round(float(hi), 4)],
           'faibles_A': round(fa, 4), 'faibles_B': round(fb, 4),
           'verdict': 'B mieux' if lo > 0 else 'B moins bien' if hi < 0 else 'pas de différence sûre',
           'fenetre': 'commune' if commune else 'propre'}
    print(json.dumps(out, ensure_ascii=False))
    return out


def main(argv):
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], True) for a in argv[1:] if a.startswith('--'))
    pos = [a for a in argv[1:] if not a.startswith('--')]
    jeu = opts.get('jeu', 'reglage')
    if pos[0] == 'mesure':
        mesure(pos[1], jeu)
    elif pos[0] == 'compare':
        compare(pos[1], pos[2], jeu, bool(opts.get('commune')))
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv)
