"""Moins de passes de diffusion pour le même son ? Tri rapide des méthodes de calcul (chantier 31), sans rendre de son.

Le modèle acoustique va d'une ébauche mêlée de bruit (instant 1 - depth) à l'image du son (instant 1) en suivant une
vitesse v(x, s) ; il avance par la méthode d'Euler, à pas égaux. Ici, la vitesse est sortie de la boucle du modèle pour
essayer d'autres méthodes au même nombre d'appels. Chaque résultat est comparé, à bruit égal, à une solution très fine.

  .venv :               python -X utf8 essais/passes_diffusion.py capture <sortie> [racine des données]
                        entrées du modèle pour 10 phrases du réglage (~1 min)
  navigateur/.outils :  python -X utf8 essais/passes_diffusion.py decoupe <sortie> [racine]   (paquet onnx)
                        python -X utf8 essais/passes_diffusion.py tri <sortie> [racine]       (~4 min)
Mesures : « écart » moyen à la solution fine (échelle log du mel ; un autre tirage de bruit sert de repère) ; « détail » :
variation d'une trame à l'autre, rapportée à la solution fine (moins de 1 : plus lisse), en tout et dans l'aigu.
"""
import json
import pickle
import sys
import time
from pathlib import Path

import numpy as np

ICI = Path(__file__).resolve().parent.parent


def capture(sortie, racine):
    sys.path[:0] = [str(racine / 'essais'), str(racine / 'appli')]
    import banc_naturel
    from moteur import chant

    class Vu(BaseException):
        pass
    choix, banques = [], {}
    for x in banc_naturel.echantillon('reglage'):
        phs = chant.phrases_ligne(x['evts'], x['syl'], x['tmap'], x['p'])
        phs = [q for q in phs if 3 < q[2][-1]['t1'] - q[2][0]['t0'] < 9]
        if phs:
            choix.append((x, phs[len(phs) // 2]))
    choix = choix[::max(1, len(choix) // 10)][:10]
    out = []
    for x, (_, gap, notes) in choix:
        c = (x['banque'], x['style'])
        b = banques.get(c) or banques.setdefault(c, chant.Banque(*c, 6))
        vrai = b.acoustic

        class Espion:
            get_inputs = vrai.get_inputs

            def run(self, noms, feed, *_):
                out.append({'langue': x['langue'], 'banque': x['banque'], 'depth': float(feed['depth']), 'feed': feed})
                raise Vu
        b.acoustic = Espion()
        try:
            chant.rend_phrase(b, notes, gap, x['p'])
        except Vu:
            pass
        b.acoustic = vrai
    (sortie / 'entrees.pkl').write_bytes(pickle.dumps(out))
    print(len(out), 'phrases', [o['feed']['f0'].shape[1] for o in out], 'trames ; depth', out[0]['depth'])


def decoupe(sortie, racine):
    import onnx
    from onnx import TensorProto as TP, helper, numpy_helper
    m = onnx.load(racine / 'outil/voix/albus/files/acoustic.onnx')

    def tous(g):
        yield g
        for n in g.node:
            for a in n.attribute:
                if a.HasField('g'):
                    yield from tous(a.g)

    def graphe(noeuds, entrees, sorties, inits, nom):
        besoin, garde = {o.name for o in sorties}, []
        for n in reversed(noeuds):
            if set(n.output) & besoin:
                garde.append(n)
                for g in [n] + [k for a in n.attribute if a.HasField('g') for h in tous(a.g) for k in h.node]:
                    besoin |= set(g.input)
        g = helper.make_graph(garde[::-1], nom, entrees, sorties, [i for i in inits if i.name in besoin])
        g.input.extend([]) if entrees else None
        r = helper.make_model(g, opset_imports=m.opset_import, ir_version=m.ir_version)
        onnx.save(r, sortie / f'{nom}.onnx')
        return besoin
    F = TP.FLOAT
    vi = lambda n, d: helper.make_tensor_value_info(n, F, d)  # noqa: E731
    G = m.graph
    cache = '/diffusion/backbone/cache.0'
    graphe(list(G.node), [i for i in G.input if i.name not in ('depth', 'steps')],
           [vi('/diffusion/Unsqueeze_1_output_0', [1, 1, 128, None]), vi(cache, [1, None, None])], G.initializer, 'avant')
    boucle = next(n for g in tous(G) for n in g.node if n.op_type == 'Loop' and n.name == '/diffusion/Loop')
    corps = boucle.attribute[0].g
    v = next(n for n in corps.node if n.name == '/diffusion/Mul_4').input[0]
    noeuds = [n for n in corps.node if n.name not in ('/diffusion/Gather_2', '/diffusion/Mul_4', '/diffusion/Add_5', '/diffusion/Identity_2')]
    s = '/diffusion/Gather_2_output_0'
    graphe(noeuds, [vi('x.57', [1, 1, 128, None]), vi(s, [1]), vi(cache, [1, None, None])], [vi(v, [1, 1, 128, None])],
           list(corps.initializer) + list(G.initializer), 'vitesse')
    const = {}
    for g in tous(G):
        for i in g.initializer:
            if i.name in ('/aux_decoder/Constant_output_0', '/aux_decoder/Constant_1_output_0'):
                const[i.name] = numpy_helper.to_array(i).ravel().tolist()
    print(const)
    (sortie / 'noms.json').write_text(json.dumps({'v': v, 's': s, 'cache': cache, 'echelle': const['/aux_decoder/Constant_output_0'][0]}))


def pas(debut, n, puissance=1.0):
    return debut + (1 - debut) * np.linspace(0, 1, n + 1) ** puissance


def euler(f, x, t):
    for a, b in zip(t, t[1:]):
        x = x + (b - a) * f(x, a)
    return x


def ab2(f, x, t):
    """Adams-Bashforth d'ordre 2 : la vitesse du pas d'avant corrige celui-ci, sans appel de plus."""
    avant = None
    for a, b in zip(t, t[1:]):
        v, h = f(x, a), b - a
        x = x + h * (v if avant is None else v + h / (2 * avant[1]) * (v - avant[0]))
        avant = v, h
    return x


def ab3(f, x, t):
    vs = []
    for a, b in zip(t, t[1:]):  # pas égaux
        vs = [f(x, a)] + vs[:2]
        c = {1: (1,), 2: (1.5, -.5), 3: (23 / 12, -16 / 12, 5 / 12)}[len(vs)]
        x = x + (b - a) * sum(k * v for k, v in zip(c, vs))
    return x


def milieu(f, x, t):
    """Point milieu : deux appels par pas."""
    for a, b in zip(t, t[1:]):
        x = x + (b - a) * f(x + (b - a) / 2 * f(x, a), (a + b) / 2)
    return x


def dpm2(f, x, t):
    """DPM-Solver++ (2M) écrit pour le flot : image prévue D = x + (1 - s) v, corrigée par celle du pas d'avant."""
    avant = None
    lam = lambda s: np.log(s / (1 - s))  # noqa: E731
    for a, b in zip(t, t[1:]):
        D = x + (1 - a) * f(x, a)
        if b >= 1:
            return D
        h = lam(b) - lam(a)
        D2 = D if avant is None else D + h / (2 * avant[1]) * (D - avant[0])
        x = (1 - b) / (1 - a) * x + b * (1 - np.exp(-h)) * D2
        avant = D, h
    return x


def tri(sortie, racine):
    import onnxruntime as ort
    N = json.loads((sortie / 'noms.json').read_text())
    o = ort.SessionOptions()
    o.intra_op_num_threads = 8
    S = {k: ort.InferenceSession(str(sortie / f'{k}.onnx'), o, providers=['CPUExecutionProvider']) for k in ('avant', 'vitesse')}
    phrases = pickle.loads((sortie / 'entrees.pkl').read_bytes())
    noms = {i.name for i in S['avant'].get_inputs()}
    methodes = {}
    for n in (4, 6, 8, 10, 14, 20):
        methodes[f'euler {n}'] = (n, .6, lambda f, x, d, n=n: euler(f, x, pas(d, n)))
    for n in (4, 5, 6, 8, 10, 14):
        methodes[f'ab2 {n}'] = (n, .6, lambda f, x, d, n=n: ab2(f, x, pas(d, n)))
        methodes[f'dpm2 {n}'] = (n, .6, lambda f, x, d, n=n: dpm2(f, x, pas(d, n)))
    for n in (6, 8, 10):
        methodes[f'ab3 {n}'] = (n, .6, lambda f, x, d, n=n: ab3(f, x, pas(d, n)))
        methodes[f'milieu {n}'] = (n, .6, lambda f, x, d, n=n: milieu(f, x, pas(d, n // 2)))
        for p in (.7, 1.4):
            methodes[f'ab2 {n} pas^{p}'] = (n, .6, lambda f, x, d, n=n, p=p: ab2(f, x, pas(d, n, p)))
    for d in (.2, .3, .4, .5):  # moins de bruit au départ
        methodes[f'ab2 6 depth {d}'] = (6, d, lambda f, x, d: ab2(f, x, pas(d, 6)))
        methodes[f'fine depth {d}'] = (20, d, lambda f, x, d: milieu(f, x, pas(d, 10)))
    if '--fin' in sys.argv:  # autour de la meilleure méthode du premier tri
        methodes = {'euler 20': methodes['euler 20'], 'euler 10': methodes['euler 10']}
        for n in (4, 5, 6, 8, 10):
            for p in (.35, .5, .6):
                methodes[f'ab2 {n} pas^{p}'] = (n, .6, lambda f, x, d, n=n, p=p: ab2(f, x, pas(d, n, p)))
        for n in (4, 6, 8):
            for d in (.4, .5):
                methodes[f'ab2 {n} pas^0.5 depth {d}'] = (n, d, lambda f, x, d, n=n: ab2(f, x, pas(d, n, .5)))
            methodes[f'euler {n} pas^0.5'] = (n, .6, lambda f, x, d, n=n: euler(f, x, pas(d, n, .5)))
    res, t0 = {}, time.time()

    def detail(m):
        d = np.abs(np.diff(m, axis=-1))
        return d.mean(), d[:, :, 64:].mean()
    for i, ph in enumerate(phrases):
        ebauche, cache = S['avant'].run(['/diffusion/Unsqueeze_1_output_0', N['cache']], {k: v for k, v in ph['feed'].items() if k in noms})
        f = lambda x, s: S['vitesse'].run([N['v']], {'x.57': x.astype(np.float32), N['s']: np.array([s], np.float32), N['cache']: cache})[0]  # noqa: E731
        g = np.random.default_rng(i)
        bruit, autre = (g.standard_normal(ebauche.shape).astype(np.float32) for _ in range(2))
        depart = lambda b, dep: (1 - dep) * ebauche + dep * b  # noqa: E731
        fine = milieu(f, depart(bruit, .6), pas(.4, 40))
        note = lambda k, m: res.setdefault(k, []).append((np.abs(m - fine).mean() * N['echelle'], detail(m)[0] / detail(fine)[0], detail(m)[1] / detail(fine)[1]))  # noqa: E731
        note('ébauche seule', ebauche)
        note('autre bruit (repère)', milieu(f, depart(autre, .6), pas(.4, 20)))
        for k, (n, dep, m) in methodes.items():
            note(k, m(f, depart(bruit, dep), 1 - dep))
        print(f'  phrase {i + 1}/{len(phrases)} ({time.time() - t0:.0f} s)', flush=True)
    tab = {k: np.mean(v, 0).round(4).tolist() for k, v in res.items()}
    (sortie / ('tri_fin.json' if '--fin' in sys.argv else 'tri.json')).write_text(json.dumps(tab, ensure_ascii=False, indent=1), encoding='utf-8')
    for k, (e, d, a) in sorted(tab.items(), key=lambda x: x[1][0]):
        print(f'{k:24s} écart {e:.4f}  détail {d:.3f}  aigu {a:.3f}')


if __name__ == '__main__':
    s = Path(sys.argv[2])
    s.mkdir(parents=True, exist_ok=True)
    globals()[sys.argv[1]](s, Path(sys.argv[3]) if len(sys.argv) > 3 else ICI)
