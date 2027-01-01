"""Contrechants numérotés écrits les uns au-dessus des autres, avec le refrain : chantés tour à tour, pas ensemble.

« Contrechants 1, 2, 3 » sur trois portées au-dessus d'un refrain à quatre voix se lisent comme des couplets : le refrain
est chanté une fois par contrechant, avec le contrechant 1, puis le 2, puis le 3. Lus tels quels, tous chantent à la fois.

Portées concernées : au moins deux, numérotées 1, 2, 3… dans l'ordre, avec leurs paroles, au-dessus d'un chœur, et qui
chantent en même temps. Leur nom dit ce qu'elles sont (« Contrechant 2 », « Déchant 1 », « Couplet 3 » ; dans un PDF,
vectoriel._contrechants donne ce nom aux portées numérotées sous un titre « Contrechants ») : elles chantent alors tour
à tour d'office. Des numéros seuls (« 1 », « 2 ») peuvent être les voix d'un canon ou des solistes : le choix est proposé à
l'étape 2, rien n'est changé d'office.

Un refrain déjà répété (reprises développées, couplets enchaînés) ne l'est pas davantage s'il l'est assez : sa k-ième fois
reçoit le contrechant k.
"""
import re
from fractions import Fraction as F

from . import couplets

TITRE = re.compile(r'(contre\s?-?\s?chants?|d[ée]chants?|descants?)\b', re.I)
NOMME = re.compile(r'(contre\s?-?\s?chant|d[ée]chant|descant|couplet|verset|strophe)s?\.?\s*(?:n\s?°\s*)?(\d)', re.I)
NUMERO = re.compile(r'\(?(\d)[).]?')
ECART = 2  # mesures sans contrechant au milieu d'un passage, au plus (partition sans systèmes connus)


def _numerotees(part, forme, groupe):
    """Rangs des portées qui portent les numéros 1, 2, 3…, dans cet ordre ; [] s'il en manque ou si l'un est en double."""
    out = [(i, int(m.group(groupe))) for i, p in enumerate(part['portees'])
           if (m := forme.fullmatch((p['nom'] or '').strip())) and p['notes']]
    return [i for i, _ in out] if len(out) >= 2 and [k for _, k in out] == list(range(1, len(out) + 1)) else []


def _blocs(part, rangs):
    """[(première, dernière mesure)] (indices) où au moins deux contrechants chantent ensemble. Un bloc comprend les
    mesures des systèmes où ces portées sont gravées (le refrain peut y commencer avant elles)."""
    mes, portees = part['mesures'], [part['portees'][i] for i in rangs]
    chante = {}  # numéro de mesure -> contrechants qui y ont une note
    for k, p in enumerate(portees):
        for n in p['notes']:
            chante.setdefault(n['mesure'], set()).add(k)
    dedans = [m['n'] in chante for m in mes]
    if all(m.get('sys') is not None for m in mes):
        graves = {m['sys'] for m, d in zip(mes, dedans) if d}
        dedans = [m['sys'] in graves for m in mes]
    else:
        ou = [i for i, d in enumerate(dedans) if d]
        for i, j in zip(ou, ou[1:]):
            if j - i <= ECART + 1:
                dedans[i:j] = [True] * (j - i)
        # une mesure de silence au début ou à la fin de la pièce
        for bord, voisin in ((0, 1), (-1, -2)):
            if len(mes) > 1 and dedans[voisin]:
                dedans[bord] = True
    out = []
    for i, d in enumerate(dedans):
        if not d:
            continue
        suite = out and out[-1][1] == i - 1 and mes[i]['orig'] == mes[i - 1]['orig'] + 1 \
            and mes[i]['passage'] == mes[i - 1]['passage']
        if suite:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [(a, b) for a, b in out if any(len(chante.get(m['n'], ())) > 1 for m in mes[a:b + 1])]


def trouve(part):
    """{'portees', 'noms', 'sur' (les noms disent que ce sont des contrechants), 'blocs', 'de', 'a'}, ou None."""
    for forme, groupe, sur in ((NOMME, 2, True), (NUMERO, 1, False)):
        rangs = _numerotees(part, forme, groupe)
        if not rangs or not all(any(n['paroles'] for n in part['portees'][i]['notes']) for i in rangs):
            continue
        if not any(n['paroles'] for i, p in enumerate(part['portees']) if i not in rangs for n in p['notes']):
            continue  # pas de chœur à côté : un canon, des solistes
        blocs = _blocs(part, rangs)
        if blocs:
            mes = part['mesures']
            return {'portees': rangs, 'noms': [part['portees'][i]['nom'] for i in rangs], 'sur': sur, 'blocs': blocs,
                    'de': mes[blocs[0][0]]['num'], 'a': mes[blocs[-1][1]]['num']}
    return None


def deroule(part, t=None):
    """Partition où les contrechants chantent tour à tour, chacun avec sa fois du refrain."""
    t = trouve(part) if t is None else t
    if not t:
        return part
    mes, n = part['mesures'], len(t['portees'])
    fois = {}  # même passage de la partition écrite -> ses blocs, dans l'ordre où ils sont joués
    for a, b in t['blocs']:
        fois.setdefault(mes[a]['orig'], []).append((a, b))
    tours = {}  # bloc -> contrechants à chanter, un par fois
    for blocs in fois.values():
        for k, x in enumerate(blocs):
            tours[x] = [k] if k < len(blocs) - 1 else list(range(k, max(n, k + 1)))
    morceaux, qui, i = [], [], 0
    for a, b in t['blocs']:
        if i < a:
            morceaux.append((i, a - 1, None))
            qui.append(None)
        for j, k in enumerate(tours[a, b]):
            morceaux.append((a, b, mes[a]['passage'] + j))
            qui.append(k)
        i = b + 1
    if i < len(mes):
        morceaux.append((i, len(mes) - 1, None))
        qui.append(None)
    out = couplets.joue(part, morceaux)
    tour = [k for (a, b, _), k in zip(morceaux, qui) for _ in range(a, b + 1)]  # contrechant de chaque mesure jouée
    for k, i in enumerate(t['portees']):
        p = out['portees'][i]
        tait = {m['n']: m for m, q in zip(out['mesures'], tour) if q is not None and q != k}
        for c in ('notes', 'silences'):
            p[c] = [x for x in p[c] if x['mesure'] not in tait]
        p['silences'] += [{'t': m['debut'], 'dur': F(m['duree']), 'voix': '1', 'mesure': m['n'], 'passage': m['passage'],
                           'visible': True}
                          for m in tait.values()]
        p['silences'].sort(key=lambda x: x['t'])
    return dict(out, contrechants={c: t[c] for c in ('noms', 'sur', 'de', 'a')})
