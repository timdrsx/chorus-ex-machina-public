"""Paroles reprises d'une autre portée (lignes._ajoute, _rattrape), contre une vérité : les portées qui ont les leurs.

    python -X utf8 essais/banc_emprunt_paroles.py [--detail] [--avant=<ancien lignes.py>]

Pour chaque PDF numérique de la base, chaque portée chantée qui a ses propres paroles les perd, et les reprend de la
portée qui a le plus d'attaques communes avec elle, comme le ferait l'appli. Ne comptent que les mesures où les deux
portées ont exactement les mêmes syllabes, sur des rythmes différents : là, ce que le graveur a écrit sous la portée est
la vérité. Compte les syllabes sur la bonne note, sur une autre, et perdues. Partitions lues en cache, comme
banc_portees_pupitres.py (~4 min la première fois, quelques secondes ensuite). Le détail n'est donné que pour le réglage.
Avec --avant (par exemple `git show main:appli/moteur/lignes.py > lignes_avant.py`, chemin relatif), les deux codes sont
comparés sur les mêmes mesures, et le détail se limite à celles qu'ils chantent autrement. ~90 s dans WSL."""
import importlib.util
import json
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial

sys.path.insert(0, 'essais')
from banc_portees_pupitres import jeu, lignes, lit  # noqa: E402


def ancien(chemin):
    spec = importlib.util.spec_from_file_location('moteur.lignes', chemin)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def syllabes(p):
    """{mesure: [(instant, syllabe)]} du premier couplet écrit sous la portée."""
    au = {}
    for n in p['notes']:
        ly = lignes._couplet(n['paroles'], n['passage'], 'auto')
        if ly:
            au.setdefault(n['t'], (n['mesure'], ly['texte']))
    par = defaultdict(list)
    for t, (m, x) in sorted(au.items()):
        par[m].append((t, x))
    return par


def nu(x):
    return ''.join(c for c in x.lower() if c.isalpha())


def egales(a, b):
    return [nu(x) for _, x in a] == [nu(x) for _, x in b]


def chantees(L, nom, mesure):
    return [(e['t'], nu(e['texte'])) for e in L[nom]['evts']
            if e['pitch'] is not None and e['mesure'] == mesure and e.get('texte')]


def note(f, avant=None):
    codes = {'apres': lignes, **({'avant': ancien(avant)} if avant else {})}
    r = {'f': f, 'jeu': jeu(f), 'n': {c: Counter() for c in codes}, 'ex': []}
    part = lit(f)
    if not part or not any(p['notes'] for p in part['portees']):
        return r
    st = lignes.structure_auto(part)
    S = {s['index']: syllabes(part['portees'][s['index']]) for s in st if s['chante']}
    vrai = None
    for s in st:
        i = s['index']
        if not s['chante'] or s.get('paroles_de') is not None or not S[i]:
            continue
        mes_t = {n['t'] for n in part['portees'][i]['notes']}
        src = max(((sum(t in mes_t for xs in S[j].values() for t, _ in xs), -abs(i - j), -j) for j in S if j != i and S[j]),
                  default=None)
        if not src or not src[0]:
            continue
        j = -src[2]
        mesures = [m for m, xs in sorted(S[i].items()) if m in S[j] and egales(xs, S[j][m])
                   and [t for t, _ in xs] != [t for t, _ in S[j][m]]]
        if not mesures:
            continue
        nue = dict(part['portees'][i], notes=[{k: v for k, v in dict(n, paroles={}).items() if k != 'propres'}
                                              for n in part['portees'][i]['notes']])
        nue.pop('entour', None)
        p2 = dict(part, portees=[nue if k == i else p for k, p in enumerate(part['portees'])])
        s2 = [dict(x, paroles_de=j) if x is s else x for x in st]
        vrai = vrai or lignes.toutes(part, st)
        lu = {c: m.toutes(p2, s2) for c, m in codes.items()}
        nom = lignes.lignes_de(s)[0]
        for m in mesures:
            a = chantees(vrai, nom, m)
            q = {c: chantees(L, nom, m) for c, L in lu.items()}
            for c, b in q.items():
                juste = sum((Counter(a) & Counter(b)).values())
                la = sum((Counter(x for _, x in a) & Counter(x for _, x in b)).values())
                r['n'][c].update(syllabes=len(a), justes=juste, deplacees=la - juste, perdues=len(a) - la,
                                 en_trop=len(b) - la, mesures=1, mesures_justes=a == b)
            if len({str(b) for b in q.values()}) > 1 or not avant and a != q['apres']:
                debut = part['mesures'][m - 1]['debut']
                r['ex'].append((i, j, m, {k: ' '.join(f'{x}@{float(t - debut):g}' for t, x in v)
                                          for k, v in {'vrai': a, **q, 'source': S[j][m]}.items()}))
    return r


if __name__ == '__main__':
    t0 = time.time()
    avant = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--avant=')), None)
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    fichiers = [x for x in inv if x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12]
    fichiers = [x['f'] for x in sorted(fichiers, key=lambda x: -x['pages'])]
    with ProcessPoolExecutor(int(os.environ.get('EVAL_COEURS', os.cpu_count()))) as ex:
        R = list(ex.map(partial(note, avant=avant), fichiers, chunksize=2))
    for j in ('reglage', 'controle'):
        for c in (['avant'] if avant else []) + ['apres']:
            rs = [r['n'][c] for r in R if r['jeu'] == j and r['n'][c]]
            n = sum(rs, Counter())
            d = max(1, n['syllabes'])
            print(f"{j}, {c} : {len(rs)} PDF, {n['mesures']} mesures, {n['syllabes']} syllabes ; sur la bonne note "
                  f"{100 * n['justes'] / d:.1f} %, sur une autre {100 * n['deplacees'] / d:.1f} %, perdues "
                  f"{100 * n['perdues'] / d:.1f} % ({n['perdues']}), en trop {n['en_trop']} ; mesures justes "
                  f"{100 * n['mesures_justes'] / max(1, n['mesures']):.1f} %")
    if '--detail' in sys.argv:
        for r in R:
            if r['jeu'] == 'reglage':
                for i, j, m, q in r['ex']:
                    print(f"{r['f'][-45:]} portée {i} (paroles de {j}), mesure {m}")
                    for k, v in q.items():
                        print(f'   {k:7s}{v}')
    print(f'{time.time() - t0:.0f} s')
