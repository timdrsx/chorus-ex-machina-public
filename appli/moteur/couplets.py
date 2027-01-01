"""Couplets superposés sans signe de reprise : le passage qui les porte est chanté une fois par couplet.

Un cantique ou un chant à refrain écrit souvent ses couplets les uns sous les autres, sans barre de reprise (ou avec
des reprises que la lecture exacte d'un PDF ne développe pas). Lu tel quel, seul le couplet 1 est chanté.

Passage : suite de mesures dont des notes portent des paroles d'un couplet numéroté 2 ou plus ; deux passages sont
séparés par au moins ECART mesures sans ces paroles. N : plus grand numéro de couplet qui a au moins SYLLABES_MIN
syllabes dans le passage. Une partition dont les reprises sont déjà développées (passage > 1) n'est pas touchée : ses
reprises disent déjà quel couplet chanter.

Formes (réglage « forme_couplets » du projet, voir projet.py) :
- 'passage' : chaque passage est chanté N fois de suite, le k-ième avec le couplet k ; le reste une fois ;
- 'une' : la partition une seule fois (couplet choisi à l'étape 3) ;
- 'tout' : toute la pièce une fois par couplet (lecture.enchaine).
"""
from fractions import Fraction as F

ECART = 2
SYLLABES_MIN = 3


def passages(part):
    """[{de, a, n, duree}] : indices (dans part['mesures']) de la première et de la dernière mesure de chaque passage,
    nombre de couplets, durée en noires. [] si la partition a des reprises développées."""
    mes = part['mesures']
    if any(m.get('passage', 1) > 1 for m in mes):
        return []
    rang = {m['n']: i for i, m in enumerate(mes)}
    syl = {}  # indice de mesure -> {couplet: syllabes}
    for po in part['portees']:
        for n in po['notes']:
            i = rang.get(n['mesure'])
            if i is None:
                continue
            for k in n['paroles']:
                if isinstance(k, int) and k >= 2:
                    d = syl.setdefault(i, {})
                    d[k] = d.get(k, 0) + 1
    out = []
    for i in sorted(syl):
        if out and i - out[-1]['a'] <= ECART:
            out[-1]['a'] = i
        else:
            out.append({'de': i, 'a': i})
    res = []
    for p in out:
        compte = {}
        for i in range(p['de'], p['a'] + 1):
            for k, c in syl.get(i, {}).items():
                compte[k] = compte.get(k, 0) + c
        n = max((k for k, c in compte.items() if c >= SYLLABES_MIN), default=1)
        if n < 2:
            continue
        duree = sum((mes[i]['duree'] for i in range(p['de'], p['a'] + 1)), F(0))
        res.append(dict(p, n=n, duree=duree))
    return res


def deroule(part, lst=None):
    """Partition où chaque passage (passages()) est chanté N fois de suite, le k-ième passage portant passage = k
    (lignes._couplet chante alors le couplet k). Notes, silences, tempos et indications sont recopiés et décalés."""
    lst = passages(part) if lst is None else lst
    if not lst:
        return part
    mes = part['mesures']
    # morceaux joués, dans l'ordre : (première mesure, dernière mesure, numéro de passage)
    morceaux, i = [], 0
    for p in lst:
        if i < p['de']:
            morceaux.append((i, p['de'] - 1, 1))
        for k in range(1, p['n'] + 1):
            morceaux.append((p['de'], p['a'], k))
        i = p['a'] + 1
    if i < len(mes):
        morceaux.append((i, len(mes) - 1, 1))
    return dict(joue(part, morceaux),
                couplets_passages=[{'de': mes[p['de']]['num'], 'a': mes[p['a']]['num'], 'n': p['n']} for p in lst])


def joue(part, morceaux):
    """Partition qui joue ces morceaux à la suite : [(première, dernière mesure (indices), passage, ou None pour garder
    celui de la partition)]."""
    mes = part['mesures']
    fin = mes[-1]['debut'] + mes[-1]['duree']
    nouvelles, segments, t = [], [], F(0)  # segments : (début source, fin source, début joué, passage, décalage n)
    for a, b, k in morceaux:
        t0, t1 = mes[a]['debut'], mes[b]['debut'] + mes[b]['duree']
        segments.append((t0, t1, t, k, len(nouvelles) - a))
        for m in mes[a:b + 1]:
            nouvelles.append(dict(m, n=len(nouvelles) + 1, passage=k or m['passage'], debut=t + m['debut'] - t0))
        t += t1 - t0
    rang = {m['n']: i for i, m in enumerate(mes)}

    def copies(x, cle_t='t', avec_mesure=True):
        out = []
        for s0, s1, d0, k, dn in segments:
            tx = x[cle_t]
            if s0 <= tx < s1 or (tx == fin and s1 == fin):
                y = dict(x, **{cle_t: d0 + tx - s0})
                if avec_mesure and 'mesure' in x and x['mesure'] in rang:
                    y['mesure'] = rang[x['mesure']] + dn + 1
                    if 'passage' in x and k:
                        y['passage'] = k
                out.append(y)
        return out

    portees = []
    for po in part['portees']:
        q = dict(po, notes=[y for x in po['notes'] for y in copies(x)],
                 silences=[y for x in po['silences'] for y in copies(x)])
        if po.get('textes'):
            q['textes'] = [y for x in po['textes'] for y in copies(x, avec_mesure=False)]
        portees.append(q)
    tempos = [y for x in part['tempos'] for y in copies(x, avec_mesure=False)]
    # chaque reprise du passage repart du tempo de son début (pas de celui d'un « rit. » de sa fin)
    for s0, _, d0, _, _ in segments:
        avant = [x for x in part['tempos'] if x['t'] <= s0]
        if avant and not any(y['t'] == d0 for y in tempos):
            tempos.append(dict(avant[-1], t=d0))
    tempos.sort(key=lambda x: x['t'])
    indications = [y for x in part.get('indications', []) for y in copies(x, avec_mesure=False)]
    return dict(part, mesures=nouvelles, portees=portees, tempos=tempos, indications=indications)
