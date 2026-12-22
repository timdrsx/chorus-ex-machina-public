"""Des portées aux lignes chantées : une ligne par pupitre, ou une par division.

Une portée porte un pupitre (partition ouverte) ou deux (partition serrée : sopranes et
altis sur la portée du haut, ténors et basses sur celle du bas). Chaque pupitre peut se
diviser ; ses lignes vont de la plus aiguë à la plus grave. À chaque instant :
- si plusieurs voix (hampes en haut / en bas) sont écrites, la voix du haut va au pupitre
  du haut et celle du bas au pupitre du bas : avec trois notes, c'est la hampe qui dit
  quel pupitre est divisé ; un silence visible dans une voix fait taire son pupitre ;
- sinon les notes de l'accord sont réparties par hauteur ; une note seule est chantée
  à l'unisson par tous.
Les paroles d'une ligne sont celles de sa note, à défaut celles écrites sous la portée
au même instant, à défaut (portée sans paroles, comme les ténors-basses d'un cantique)
celles d'une autre portée. Avec des reprises, chaque passage prend le couplet correspondant.
"""
import bisect
import re
from collections import defaultdict
from fractions import Fraction as F

from . import cession, fredonne

CLAVIERS = ('piano', 'orgue', 'organ', 'keyboard', 'clavier', 'harp', 'harpe', 'guitar', 'guitare', 'accomp')
# instruments (noms entiers ou abréviations d'étiquette : « Tromp. », « Vl. 1 », « Fl. ») : jamais chantés ; « alto »
# et « basse » sont aussi des pupitres et n'y sont pas
INSTRUMENTS = re.compile(r"\b(tromp\w*|trump\w*|trp|tpt|trb|trombon\w*|cor|cors|horn\w*|tuba|fl|fl[ûu]te\w*|flaut\w*|"
                         r"pic+olo|hb|hautbois|ob|oboe\w*|cl|clarinet\w*|bn|basson\w*|fag\w*|sax\w*|vl|vln|vlns|violon\w*|"
                         r"violin\w*|vla|viola|vc|vlc|violoncel\w*|cello|cb|contrebas\w*|cordes|strings|timb\w*|timp\w*|"
                         r"perc\w*|org)\b\.?", re.I)
SUFFIXES = {1: [''], 2: [' 1 (aigu)', ' 2 (grave)'], 3: [' 1 (aigu)', ' 2 (milieu)', ' 3 (grave)'],
            4: [' 1', ' 2', ' 3', ' 4']}
# noms de portée qui annoncent deux pupitres
SERRES = [
    (r'femmes|women|ladies|^s\.?\s*[-/&+,]?\s*a\.?$|sopr\w*\W+alt', ['Soprano', 'Alto']),
    (r'hommes|^men\b|^t\.?\s*[-/&+,]?\s*b\.?$|t[ée]n\w*\W+bas', ['Ténor', 'Basse']),
]


def noms_lignes(nom, n):
    return [nom + s for s in SUFFIXES.get(n, [f' {i+1}' for i in range(n)])]


def pupitres_de(s):
    """Pupitres d'une entrée de structure (compatibilité avec l'ancien format à un pupitre)."""
    if 'pupitres' in s:
        return s['pupitres']
    return [{'nom': s['nom'], 'divisions': s['divisions'], 'lignes': s['lignes']}]


def lignes_de(s):
    return [n for p in pupitres_de(s) for n in p['lignes']]


def _vid(v):
    try:
        return (0, int(v))
    except ValueError:
        return (1, v)


def _tranches(portee):
    """Balayage de la portée : (début, fin, voix triées du haut vers le bas, notes par voix, notes actives)."""
    notes, rests = portee['notes'], [s for s in portee['silences'] if s['visible']]
    cuts = {F(0)}
    for x in notes + rests:
        cuts.add(x['t'])
        cuts.add(x['t'] + x['dur'])
    cuts = sorted(cuts)
    # hauteur moyenne de chaque voix par mesure : situe une voix qui se tait (les numéros de voix
    # ne disent pas laquelle est en haut)
    somme = defaultdict(lambda: [0, 0])
    for x in notes:
        for k in ((x['voix'], x['mesure']), (x['voix'], None)):
            somme[k][0] += x['pitch']
            somme[k][1] += 1
    hauteur = {k: s / c for k, (s, c) in somme.items()}
    by_start = sorted(notes, key=lambda x: x['t'])
    r_start = sorted(rests, key=lambda x: x['t'])
    ni = ri = 0
    actives, ractives = [], []
    for a, b in zip(cuts, cuts[1:]):
        while ni < len(by_start) and by_start[ni]['t'] <= a:
            actives.append(by_start[ni])
            ni += 1
        while ri < len(r_start) and r_start[ri]['t'] <= a:
            ractives.append(r_start[ri])
            ri += 1
        actives = [x for x in actives if x['t'] + x['dur'] > a]
        ractives = [x for x in ractives if x['t'] + x['dur'] > a]
        par_voix = defaultdict(list)
        for x in actives:
            par_voix[x['voix']].append(x)
        silences_v = {x['voix'] for x in ractives} - set(par_voix)
        mesure = (actives or ractives or [{'mesure': None}])[0].get('mesure')

        def h(v):
            if par_voix.get(v):
                return sum(x['pitch'] for x in par_voix[v]) / len(par_voix[v])
            return hauteur.get((v, mesure), hauteur.get((v, None), 0))
        voix = sorted(set(par_voix) | silences_v, key=lambda v: (-h(v), _vid(v)))
        yield a, b, voix, par_voix, actives


def _distinctes(xs):
    out = []
    for x in sorted(xs, key=lambda x: (-x['pitch'], x['t'])):
        if x['pitch'] not in [y['pitch'] for y in out]:
            out.append(x)
    return out


def _groupes(voix, par_voix, actives, divisions):
    """Notes de chaque pupitre de la portée à cet instant (liste vide = le pupitre se tait)."""
    K = len(divisions)
    if K == 1:
        return [actives]
    if len(voix) >= 2:
        g = [[] for _ in range(K)]
        for i, v in enumerate(voix):
            g[round(i * (K - 1) / (len(voix) - 1))] += par_voix.get(v, [])
        return g
    ps = _distinctes(actives)
    if len(ps) <= 1:
        return [ps] * K  # unisson (ou silence)
    g = [[] for _ in range(K)]
    g[0].append(ps[0])
    g[-1].append(ps[-1])
    for x in ps[1:-1]:
        # note du milieu d'un accord sur une seule hampe : au pupitre divisé, sinon au plus proche
        if divisions[0] > 1 and divisions[-1] == 1:
            g[0].append(x)
        elif divisions[-1] > 1 and divisions[0] == 1:
            g[-1].append(x)
        else:
            g[0 if ps[0]['pitch'] - x['pitch'] <= x['pitch'] - ps[-1]['pitch'] else -1].append(x)
    return g


def _repartit(n, voix, tailles):
    """Répartit n lignes entre les voix (de la plus haute à la plus basse)."""
    k = len(voix)
    if n <= k:
        # plus de voix que de lignes : la première ligne prend la voix du haut, la dernière celle du bas
        idx = [round(j * (k - 1) / (n - 1)) if n > 1 else 0 for j in range(n)]
        return [(voix[i], 0, 1) for i in idx]
    nb = [1] * k
    for _ in range(n - k):
        i = max(range(k), key=lambda i: (tailles[voix[i]] - nb[i], -i))
        nb[i] += 1
    out = []
    for i, v in enumerate(voix):
        out += [(v, r, nb[i]) for r in range(nb[i])]
    return out


def _choix_un_pupitre(n, voix, par_voix, actives):
    if len(voix) >= 2 and n >= 2:
        choix = []
        tailles = {v: max(1, len({x['pitch'] for x in par_voix.get(v, [])})) for v in voix}
        for v, r, m in _repartit(n, voix, tailles):
            cand = sorted(par_voix.get(v, []), key=lambda x: -x['pitch'])
            if not cand:
                choix.append(None)
                continue
            ps = sorted({x['pitch'] for x in cand}, reverse=True)
            if m == 1:
                p = ps[-1] if v == voix[-1] and len(voix) > 1 else ps[0]
            else:
                p = ps[round(r * (len(ps) - 1) / (m - 1))]
            choix.append(next(x for x in cand if x['pitch'] == p))
        return choix
    ps = _distinctes(actives)
    return [None if not ps else (ps[round(j * (len(ps) - 1) / (n - 1))] if n > 1 else ps[0]) for j in range(n)]


def construit(portee, divisions, couplet='auto', emprunt=None):
    """Lignes d'une portée. divisions : nombre de divisions de chaque pupitre, de haut en bas.

    emprunt : notes d'une autre portée dont on reprend les paroles dans les mesures où celle-ci n'en a pas.
    """
    if isinstance(divisions, int):
        divisions = [divisions]
    debut = defaultdict(list)
    for x in portee['notes']:
        debut[x['t']].append(x)
    externes = defaultdict(list)
    if emprunt:
        avec = {x['mesure'] for x in portee['notes'] if x['paroles']}
        for x in emprunt:
            if x['paroles'] and x['mesure'] not in avec:
                externes[x['t']].append(x)
    lignes = [[] for _ in range(sum(divisions))]
    for a, b, voix, par_voix, actives in _tranches(portee):
        if len(divisions) == 1:
            choix = _choix_un_pupitre(divisions[0], voix, par_voix, actives)
        else:
            choix = []
            for g, d in zip(_groupes(voix, par_voix, actives, divisions), divisions):
                ps = _distinctes(g)
                choix += [None if not ps else (ps[round(j * (len(ps) - 1) / (d - 1))] if d > 1 else ps[0])
                          for j in range(d)]
        for j, x in enumerate(choix):
            _ajoute(lignes[j], a, b, x, debut, couplet, externes)
    return lignes


def divisions_max(portee, npupitres=1):
    """Nombre maximal de hauteurs différentes chantées ensemble par chaque pupitre de la portée."""
    best = [1] * npupitres
    for a, b, voix, par_voix, actives in _tranches(portee):
        for k, g in enumerate(_groupes(voix, par_voix, actives, [1] * npupitres)):
            best[k] = max(best[k], len({x['pitch'] for x in g}))
    return best if npupitres > 1 else best[0]


def _serree(nom, cle=''):
    """Pupitres annoncés par le nom d'une portée (« S/A », « Sopranos-Altos », « Hommes »…), ou None."""
    n = re.sub(r'[^a-zàâéèêëîïôöùûüç]', '', nom.lower())
    sa = re.fullmatch(r'(s|sop\w*|sopr\w*)(a|alt\w*)', n) or n in ('femmes', 'women', 'ladies', 'dames')
    tb = re.fullmatch(r'(t|t[ée]n\w*)(b|bas\w*)', n) or n in ('hommes', 'men', 'messieurs')
    if sa and cle.startswith('F'):
        return ['Ténor', 'Basse']  # nom mal lu : une portée en clé de fa porte les voix d'hommes
    if sa:
        return ['Soprano', 'Alto']
    if tb:
        return ['Ténor', 'Basse']
    return None


def _part_accords(p):
    """Part des attaques où au moins deux notes différentes sonnent (accord ou deux voix)."""
    t = defaultdict(set)
    for n in p['notes']:
        t[n['t']].add(n['pitch'])
    return sum(1 for v in t.values() if len(v) > 1) / max(1, len(t))


def _accompagnement(portees):
    """Portées sans paroles qui doublent le chœur (réduction pour clavier dont le nom n'a pas été lu).

    Une portée sans paroles dont au moins 80 % des notes sonnent au même instant, à la même hauteur (à l'octave
    près), dans une portée à paroles, est une doublure ; la portée en clé de fa juste en dessous, sans paroles,
    est la main gauche de la même accolade. Une vraie voix sans paroles (ténors-basses d'un cantique) partage
    bien moins de notes avec les autres voix (au plus 71 % sur la base de la chorale)."""
    avec = {i for i, p in enumerate(portees) if any(n['paroles'] for n in p['notes'])}
    ref = {(n['t'], n['pitch'] + k) for i in avec for n in portees[i]['notes'] if n['pitch'] is not None
           for k in (-12, 0, 12)}
    out = set()
    for i, p in enumerate(portees):
        notes = [n for n in p['notes'] if n['pitch'] is not None]
        if not avec or not notes or i in avec:
            continue
        if sum((n['t'], n['pitch']) in ref for n in notes) >= 0.8 * len(notes):
            out.add(i)
            if i + 1 < len(portees) and i + 1 not in avec and portees[i + 1]['cle'].startswith('F'):
                out.add(i + 1)
    return out


TUTTI_SYSTEMES = 2  # systèmes de la fin de la pièce où un chœur n'est plus dessiné, au moins


def _tutti(partition, chantees):
    """Double chœur qui se réunit : {portée qui se tait: (portée qu'elle double, première mesure n de la réunion)}.

    Une pièce à deux chœurs (deux groupes de portées de même forme : sol-fa puis sol-fa) passe souvent, après un début
    en dialogue, sur les portées d'un seul chœur jusqu'à la fin (couplets du Gloria « tutti »). Les portées de l'autre
    chœur ne sont plus dessinées : lues telles quelles, ses pupitres se taisent jusqu'à la fin. Quand un groupe de
    portées chantées ne chante plus à partir d'un système et jusqu'à la fin de la pièce, sur au moins TUTTI_SYSTEMES
    systèmes où il n'apparaît plus, et que les autres portées chantées, qui chantent jusqu'à la fin, ont autant de
    portées avec les mêmes clés dans le même ordre, chaque portée du groupe chante dès ce système avec sa pareille.
    Un soliste qui s'arrête (une portée face à un chœur sur deux, ou face à une autre portée de même clé) ou un chœur à quatre portées réduit à deux (clés
    différentes) n'est pas concerné."""
    mesures = partition.get('mesures') or []
    if len(chantees) < 2 or not mesures or any(m.get('sys') is None for m in mesures):
        return {}
    portees = partition['portees']
    rang = {m['n']: k for k, m in enumerate(mesures)}
    der = {}
    for i in chantees:
        ks = [rang[n['mesure']] for n in portees[i]['notes'] if n['mesure'] in rang]
        if not ks:
            return {}
        der[i] = max(ks)

    def fin_sys(k):  # rang de la dernière mesure du système de la mesure de rang k
        while k + 1 < len(mesures) and mesures[k + 1]['sys'] == mesures[k]['sys']:
            k += 1
        return k
    seules = [i for i in chantees if fin_sys(der[i]) < len(mesures) - 1]
    restent = [i for i in chantees if i not in seules]
    # un chœur a au moins deux portées : deux portées seules (une qui se tait en fin de pièce) ne sont pas deux chœurs
    if len(seules) < 2 or len(seules) != len(restent) or len({fin_sys(der[i]) for i in seules}) != 1:
        return {}
    if [portees[i]['cle'] for i in seules] != [portees[j]['cle'] for j in restent]:
        return {}
    queue = mesures[fin_sys(der[seules[0]]) + 1:]
    dessine = {mesures[rang[n['mesure']]]['sys'] for i in seules for n in portees[i]['notes'] if n['mesure'] in rang}
    # (une reprise qui ramène aux systèmes du dialogue n'est pas une fin sans le chœur)
    if len({m['sys'] for m in queue}) < TUTTI_SYSTEMES or any(m['sys'] in dessine for m in queue):
        return {}
    return {i: (j, queue[0]['n']) for i, j in zip(seules, restent)}


def _chantee(partition, s):
    """Portée que chante une entrée de structure : la sienne, et, pour un chœur réuni à l'autre (s['tutti'] =
    [portée, mesure n], voir _tutti), celle de l'autre chœur dès la mesure n."""
    p = partition['portees'][s['index']]
    if not s.get('tutti'):
        return p
    j, n0 = s['tutti']
    q = partition['portees'][j]
    return dict(p, notes=[x for x in p['notes'] if x['mesure'] < n0] + [x for x in q['notes'] if x['mesure'] >= n0],
                silences=[x for x in p['silences'] if x['mesure'] < n0]
                + [x for x in q['silences'] if x['mesure'] >= n0])


def structure_auto(partition):
    """Réglage initial de l'étape 2 : portées chantées, pupitres par portée, divisions, paroles."""
    out = []
    portees = partition['portees']
    for i, p in enumerate(portees):
        nom = p['nom']
        avec_paroles = sum(1 for n in p['notes'] if n['paroles'])
        clavier = any(k in (nom + ' ' + p.get('instrument', '')).lower() for k in CLAVIERS) or bool(
            INSTRUMENTS.search(nom + ' ' + p.get('instrument', '')))
        chante = bool(p['notes']) and not clavier and (avec_paroles > 0 or len(portees) <= 6)
        attaques = len({n['t'] for n in p['notes']}) or 1
        out.append({'index': i, 'chante': chante, 'nom': nom, 'paroles': avec_paroles,
                    'peu_de_paroles': avec_paroles < 0.2 * attaques})
    if not any(s['chante'] for s in out):
        # tout ressemble à un clavier (accolade lue « Piano ») : c'est en fait le chœur
        for s in out:
            s['chante'] = bool(portees[s['index']]['notes'])
    for i in _accompagnement(portees):
        out[i]['chante'] = False
    tutti = _tutti(partition, [s['index'] for s in out if s['chante']])
    if tutti:
        # chœur réuni à l'autre : ce qu'il chante (notes, paroles, divisions) compte la fin de l'autre chœur
        for i, (j, n0) in tutti.items():
            out[i]['tutti'] = [j, n0]
        portees = [_chantee(partition, s) for s in out]
        for s in out:
            p = portees[s['index']]
            s['paroles'] = sum(1 for n in p['notes'] if n['paroles'])
            s['peu_de_paroles'] = s['paroles'] < 0.2 * (len({n['t'] for n in p['notes']}) or 1)
    chantees = [s for s in out if s['chante']]
    # partition serrée : nom explicite, ou deux portées chantées (sol puis fa) chargées d'accords
    serres = {s['index']: _serree(s['nom'], portees[s['index']]['cle']) for s in chantees}
    if not any(serres.values()) and len(chantees) == 2:
        # deux portées chantées, sol puis fa, chargées d'accords ou de deux voix : SATB serré
        a, b = (portees[s['index']] for s in chantees)
        if a['cle'].startswith('G') and b['cle'].startswith('F') and all(_part_accords(p) > 0.2 for p in (a, b)):
            serres = {chantees[0]['index']: ['Soprano', 'Alto'], chantees[1]['index']: ['Ténor', 'Basse']}
    for s in out:
        p = portees[s['index']]
        noms = serres.get(s['index']) if s['chante'] else None
        if noms:
            dm = divisions_max(p, 2)
            s['pupitres'] = [{'nom': n, 'divisions': min(d, 2), 'lignes': noms_lignes(n, min(d, 2))}
                             for n, d in zip(noms, dm)]
        else:
            d = min(divisions_max(p), 4) if s['chante'] else 1
            s['pupitres'] = [{'nom': s['nom'], 'divisions': d, 'lignes': noms_lignes(s['nom'], d)}]
        s['paroles_de'] = None
    # noms de pupitre uniques : une portée « Soprano » (déchant) et une portée « S/A » donneraient deux fois les
    # lignes « Soprano 1 (aigu) »… et l'une écraserait l'autre (les lignes sont rangées par nom)
    vus = set()
    for s in out:
        for pu in s['pupitres'] if s['chante'] else []:
            nom, k = pu['nom'], 1
            while nom in vus:
                k += 1
                nom = f"{pu['nom']} ({k})"
            if nom != pu['nom']:
                pu['nom'], pu['lignes'] = nom, noms_lignes(nom, pu['divisions'])
            vus.add(nom)
    # portée chantée sans paroles : elle reprend celles de la portée chantée la plus proche (au-dessus d'abord)
    # portée chantée (presque) sans paroles : elle reprend celles de la portée qui chante en même temps
    # qu'elle, sur les mêmes temps (à égalité, la plus proche, au-dessus d'abord)
    for s in out:
        if s['chante'] and s['peu_de_paroles']:
            mes_t = {n['t'] for n in portees[s['index']]['notes']}

            def commun(x):
                return sum(1 for n in portees[x['index']]['notes'] if n['paroles'] and n['t'] in mes_t)
            src = sorted((x for x in out if x['chante'] and not x['peu_de_paroles'] and commun(x) > 0),
                         key=lambda x: (-commun(x), abs(x['index'] - s['index']), x['index'] > s['index']))
            if src:
                s['paroles_de'] = src[0]['index']
    for s in out:
        del s['paroles'], s['peu_de_paroles']
    return out


def _couplet(paroles, passage, couplet):
    if not paroles:
        return None
    if couplet == 'auto':
        v = passage if passage in paroles else (1 if 1 in paroles else min(paroles))
    else:
        v = int(couplet)
        if v not in paroles:
            v = min(paroles, key=lambda k: (k != 1, k))
    return paroles[v]


def _ajoute(line, a, b, x, debut, couplet, externes=None):
    """Une note marquée « fredonne » (bouche fermée, vocalise : fredonne.py) et sans paroles chante ce mode, sans
    emprunter les paroles d'une autre portée ; chacune de ses attaques est rechantée."""
    prev = line[-1] if line else None
    if x is None:
        if prev and prev['pitch'] is None:
            prev['dur'] += b - a
        else:
            line.append({'t': a, 'dur': b - a, 'pitch': None})
        return
    attaque = x['t'] == a
    fred = x.get('fredonne') if attaque else None
    ly = None
    if attaque:
        ly = _couplet(x['paroles'], x['passage'], couplet)
        if ly is None:
            autres = sorted(debut[a], key=lambda y: (y['voix'] != x['voix'], _vid(y['voix'])))
            for y in autres + ([] if fred else (externes or {}).get(a, [])):
                ly = _couplet(y['paroles'], y['passage'], couplet)
                if ly:
                    break
    fred = fred if ly is None else None
    # même note qui continue (la tranche est coupée par une autre voix), ou note liée à la précédente. Deux attaques de
    # même hauteur sans syllabe ne sont plus collées (chantier L : « si si si » chanté comme une blanche) : la note
    # répétée se rechante sur la voyelle de la syllabe en cours (chant.plan_phonemes)
    if prev and prev['pitch'] == x['pitch'] and prev['t'] + prev['dur'] == a and ly is None             and (not attaque or x.get('liee')):
        prev['dur'] += b - a
        prev['po'] = prev.get('po') or x['po']
        return
    ev = {'t': a, 'dur': b - a, 'pitch': x['pitch'], 'po': x['po'], 'mesure': x['mesure']}
    if ly:
        ev['texte'], ev['syl'] = ly['texte'], ly['syl']
        if ly.get('suite'):
            ev['suite'] = ly['suite']  # récitation : plusieurs syllabes sur la même note
    elif fred:
        ev['fredonne'] = fred
    elif prev and prev['pitch'] is not None:
        ev['slur'] = True  # la voix change de note sans nouvelle syllabe
    line.append(ev)


def _recitations(evts):
    """Note de récitation (psalmodie) portant toute une phrase : partagée en une note par syllabe."""
    out = []
    for e in evts:
        suite = e.pop('suite', None)
        if not suite:
            out.append(e)
            continue
        n = 1 + len(suite)
        d = e['dur'] / n
        out.append(dict(e, dur=d))
        for k, (txt, syl) in enumerate(suite):
            out.append({'t': e['t'] + d * (k + 1), 'dur': d, 'pitch': e['pitch'], 'po': False,
                        'mesure': e.get('mesure'), 'texte': txt, 'syl': syl})
    return out


def toutes(partition, structure, couplet='auto'):
    """{nom de ligne: {'portee': i, 'evts': [...]}} pour les portées chantées."""
    fin = partition['mesures'][-1]['debut'] + partition['mesures'][-1]['duree']
    out = {}
    for s in structure:
        if not s['chante']:
            continue
        cession.cede()  # site : moteur.cession
        p = _chantee(partition, s)
        src = s.get('paroles_de')
        sd = next((x for x in structure if x['index'] == src), {'index': src}) if src is not None else None
        emprunt = _chantee(partition, sd)['notes'] if src is not None and src != s['index'] else None
        divs = [x['divisions'] for x in pupitres_de(s)]
        for nom, evts in zip(lignes_de(s), [_recitations(x) for x in construit(p, divs, couplet, emprunt)]):
            if evts and evts[-1]['t'] + evts[-1]['dur'] < fin:
                evts.append({'t': evts[-1]['t'] + evts[-1]['dur'], 'dur': fin - evts[-1]['t'] - evts[-1]['dur'],
                             'pitch': None})
            if not evts:
                evts = [{'t': F(0), 'dur': fin, 'pitch': None}]
            out[nom] = {'portee': s['index'], 'evts': evts}
    return out


# --- partition de contrôle (MusicXML, affichée à l'étape 2) ------------------------

def sans_becarre(x):
    """Note ou accord music21 donné en demi-tons : sa hauteur porte un bécarre explicite, que l'écriture
    affiche alors partout (dans une voix) ; sans lui, music21 ne le met que s'il annule une altération."""
    for p in x.pitches:
        if p.accidental is not None and p.accidental.name == 'natural':
            p.accidental = None
    return x


def musicxml_controle(partition, lignes, chemin):
    from music21 import clef, key, layout, metadata, meter, note, stream, tempo, tie
    sc = stream.Score()
    sc.metadata = metadata.Metadata(title=partition['titre'])
    sc.metadata.composer = ''
    mes = partition['mesures']
    tempos = partition['tempos']
    cles = {'G': clef.TrebleClef, 'G8b': clef.Treble8vbClef, 'F': clef.BassClef, 'C': clef.AltoClef,
            'F8b': clef.Bass8vbClef}
    for li, (nom, L) in enumerate(lignes.items()):
        cession.cede()
        po = partition['portees'][L['portee']]
        part = stream.Part()
        part.partName = nom
        part.partAbbreviation = nom
        evts = L['evts']
        k = 0
        prev_ts = None
        for mi, me in enumerate(mes):
            m = stream.Measure(number=me['n'])
            d0, d1 = me['debut'], me['debut'] + me['duree']
            if mi == 0:
                m.insert(0, cles.get(po['cle'], clef.TrebleClef)())
                m.insert(0, key.KeySignature(po.get('armure', 0)))
            if me['ts'] != prev_ts:
                m.insert(0, meter.TimeSignature(f"{me['ts'][0]}/{me['ts'][1]}"))
                prev_ts = me['ts']
            if li == 0:
                for t in tempos:
                    if d0 <= t['t'] < d1:
                        m.insert(float(t['t'] - d0), tempo.MetronomeMark(number=round(t['qpm']),
                                                                         referent='quarter'))
                        if t.get('progressif'):
                            from music21 import expressions
                            fin = t.get('qpm_fin')
                            m.insert(float(t['t'] - d0), expressions.TextExpression(
                                ('accel.' if fin and fin > t['qpm'] else 'rit.') + (f' (→ {round(fin)})' if fin else '')))
            if me['num'] != str(me['n']) and li == 0:
                from music21 import expressions
                m.insert(0, expressions.TextExpression(f"m. {me['num']}" + (f" ({me['passage']}e fois)"
                                                                             if me['passage'] > 1 else '')))
            while k < len(evts) and evts[k]['t'] + evts[k]['dur'] <= d0:
                k += 1
            j = k
            while j < len(evts) and evts[j]['t'] < d1:
                e = evts[j]
                s, f = max(e['t'], d0), min(e['t'] + e['dur'], d1)
                if f > s:
                    if e['pitch'] is None:
                        n = note.Rest()
                    else:
                        n = sans_becarre(note.Note(e['pitch']))
                        if e['t'] < d0 and f < e['t'] + e['dur']:
                            n.tie = tie.Tie('continue')
                        elif e['t'] < d0:
                            n.tie = tie.Tie('stop')
                        elif f < e['t'] + e['dur']:
                            n.tie = tie.Tie('start')
                        if e['t'] >= d0 and e.get('texte'):
                            n.lyric = e['texte']
                            n.lyrics[0].syllabic = e.get('syl', 'single')
                        elif e['t'] >= d0 and e.get('fredonne'):
                            n.lyric = fredonne.AFFICHE[e['fredonne']]  # bouche fermée, vocalise : « (m) », « (a) »
                    n.duration.quarterLength = f - s
                    m.insert(s - d0, n)
                j += 1
            # levée : la première mesure plus courte que le chiffrage commence plus loin ; plus longue (triolet lu
            # sans son « 3 » sur un scan), elle ne reçoit pas de marge négative (music21 refuse alors d'écrire)
            if me['duree'] < F(4 * me['ts'][0], me['ts'][1]) and mi == 0:
                m.paddingLeft = float(F(4 * me['ts'][0], me['ts'][1]) - me['duree'])
            part.append(m)
        sc.insert(0, part)
    sc.insert(0, layout.StaffGroup(list(sc.parts), symbol='bracket'))
    _cession_music21()
    sc.write('musicxml', fp=str(chemin))


def _cession_music21():
    """Site : l'écriture MusicXML de music21 (une dizaine de secondes pour une longue partition) rend la main entre
    deux parties, deux mesures, deux copies (moteur.cession ; sans effet hors du site)."""
    if not cession.actif():
        return
    from music21 import base, stream
    from music21.musicxml import m21ToXml
    for classe, nom in ((stream.Stream, 'makeRests'), (stream.Stream, 'makeNotation'),
                        (stream.Stream, '_deepcopySubclassable'), (base.Music21Object, '_deepcopySubclassable'),
                        (m21ToXml.PartExporter, 'parse'), (m21ToXml.MeasureExporter, 'parse')):
        cession.enveloppe(classe, nom)


# --- partition lue, portée par portée (base d'édition quand on n'a pas de MusicXML) ---------

def _lie(x, ns, departs):
    """Liaisons de prolongation d'une note ou d'un accord music21 x (notes du modèle ns) : arrivée si la note est
    marquée « liee », départ si une note liée de même voix et même hauteur commence à sa fin."""
    from music21 import tie
    tetes = [x] if len(ns) == 1 else list(x.notes)
    for n in ns:
        arrivee = bool(n.get('liee'))
        depart = (n['voix'], n['pitch'], n['t'] + n['dur']) in departs
        if not (arrivee or depart):
            continue
        typ = 'continue' if arrivee and depart else ('stop' if arrivee else 'start')
        for y in tetes:
            if y.pitch.midi == n['pitch']:
                y.tie = tie.Tie(typ)
                break


def musicxml_portees(partition, chemin):
    """Écrit les portées telles que lues (voix, accords, paroles) en MusicXML."""
    from music21 import chord as m21chord, clef, key, layout, meter, note, stream
    cles = {'G': clef.TrebleClef, 'G8b': clef.Treble8vbClef, 'F': clef.BassClef, 'C': clef.AltoClef}
    sc = stream.Score()
    mes = partition['mesures']
    # notes rangées une fois dans leur(s) mesure(s) (début <= t < fin), dans leur ordre : parcourir toutes les notes
    # à chaque mesure était très lent sur une longue partition
    ordre = sorted(range(len(mes)), key=lambda i: mes[i]['debut'])
    debuts = [mes[i]['debut'] for i in ordre]
    dmax = max((me['duree'] for me in mes), default=0)
    for po in partition['portees']:
        part = stream.Part()
        part.partName = po['nom']
        prev_ts = None
        # liaisons de prolongation lues (vectoriel.py : clé « liee » sur la note d'arrivée), réécrites pour l'édition
        departs = {(n['voix'], n['pitch'], n['t']) for n in po['notes'] if n.get('liee')}
        dans = defaultdict(list)
        for n in po['notes']:
            j = bisect.bisect_right(debuts, n['t']) - 1
            ici = []
            while j >= 0 and debuts[j] + dmax > n['t']:
                i = ordre[j]
                if mes[i]['debut'] <= n['t'] < mes[i]['debut'] + mes[i]['duree']:
                    ici.append(i)
                j -= 1
            for i in ici:
                dans[i].append(n)
        for mi, me in enumerate(mes):
            m = stream.Measure(number=me['n'])
            if mi == 0:
                m.insert(0, cles.get(po['cle'], clef.TrebleClef)())
                m.insert(0, key.KeySignature(po.get('armure', 0)))
            if me['ts'] != prev_ts:
                m.insert(0, meter.TimeSignature(f"{me['ts'][0]}/{me['ts'][1]}"))
                prev_ts = me['ts']
            # mise en page de l'original : mêmes sauts de page et de système
            if mi and me.get('page') is not None:
                if me['page'] != mes[mi - 1].get('page'):
                    m.insert(0, layout.PageLayout(isNew=True))
                elif me.get('ytop') != mes[mi - 1].get('ytop'):
                    m.insert(0, layout.SystemLayout(isNew=True))
            d0, d1 = me['debut'], me['debut'] + me['duree']
            par_voix = defaultdict(list)
            for n in dans[mi]:
                par_voix[n['voix']].append(n)
            if not par_voix:
                m.append(note.Rest(quarterLength=me['duree']))
            for vi, v in enumerate(sorted(par_voix, key=_vid)):
                voix = stream.Voice(id=str(vi + 1))
                groupes = defaultdict(list)
                for n in par_voix[v]:
                    groupes[(n['t'], n['dur'])].append(n)
                t = d0
                for (a, dur), ns in sorted(groupes.items()):
                    if a < t:
                        continue  # chevauchement dans une même voix : ignoré ici
                    if a > t:
                        voix.append(note.Rest(quarterLength=a - t))
                    x = sans_becarre(m21chord.Chord([n['pitch'] for n in ns]) if len(ns) > 1
                                     else note.Note(ns[0]['pitch']))
                    x.quarterLength = min(dur, d1 - a)
                    _lie(x, ns, departs)
                    ly = next((n['paroles'].get(1) for n in ns if n['paroles']), None)
                    if ly:
                        x.lyric = ly['texte']
                        x.lyrics[0].syllabic = ly['syl']
                    voix.append(x)
                    t = a + x.quarterLength
                if t < d1:
                    voix.append(note.Rest(quarterLength=d1 - t))
                m.insert(0, voix)
            part.append(m)
        sc.insert(0, part)
    sc.write('musicxml', fp=str(chemin))
