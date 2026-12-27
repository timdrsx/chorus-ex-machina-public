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
import itertools
import re
from collections import defaultdict
from fractions import Fraction as F

from . import cession, fredonne
from .etiquettes import pupitre

CLAVIERS = ('piano', 'orgue', 'organ', 'keyboard', 'clavier', 'harp', 'harpe', 'guitar', 'guitare', 'accomp')
# instruments (noms entiers ou abréviations d'étiquette : « Tromp. », « Vl. 1 », « Fl. ») : jamais chantés ; « alto »
# et « basse » sont aussi des pupitres et n'y sont pas
INSTRUMENTS = re.compile(r"\b(tromp\w*|trump\w*|trp|tpt|trb|trombon\w*|cor|cors|horn\w*|tuba|fl|fl[ûu]te\w*|flaut\w*|"
                         r"pic+olo|hb|hautbois|ob|oboe\w*|cl|clarinet\w*|bn|basson\w*|fag\w*|sax\w*|vl|vln|vlns|violon\w*|"
                         r"violin\w*|vla|viola|vc|vlc|violoncel\w*|cello|cb|contrebas\w*|cordes|strings|timb\w*|timp\w*|"
                         r"perc\w*|org)\b\.?", re.I)
# instruments transpositeurs, et écart entre la note écrite et la note entendue (demi-tons) selon les quintes que leur
# armure a de plus que celle du chœur : si♭ (+2), fa (+1), mi♭ (+3), la (-3)
TRANSPOSITEURS = re.compile(r"\b(tromp\w*|trump\w*|trp|tpt|cor|cors|horn\w*|cl|clarinet\w*|sax\w*|cornet\w*|bugle\w*)\b", re.I)
ECARTS = {2: -2, 1: -7, 3: -9, -3: -3}
# sans hauteur définie : jamais joués au piano
PERCUSSIONS = re.compile(r"\b(perc\w*|batterie|drum\w*|tambour\w*|cymbal\w*|triangle|caisse\w*|tamburin\w*)\b", re.I)
SATB = ('Soprano', 'Alto', 'Ténor', 'Basse')
PEU_DE_PAROLES = 0.2  # part des attaques qui ont une syllabe : en dessous, la portée n'a pas ses propres paroles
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


CROISEMENTS_MAX = 0.2  # part des attaques communes où la voix aux hampes en haut peut passer sous l'autre


def _hampes_disent_la_voix(notes):
    """Le sens des hampes désigne-t-il les deux voix de cette portée ? Un croisement est une exception : là où les hampes en
    haut sont souvent les plus graves, elles suivent la hauteur (chant grégorien, notes gravées une à une), pas la voix."""
    au = defaultdict(lambda: ([], []))
    for x in notes:
        if x.get('sens'):
            au[x['t']][x['sens'] < 0].append(x['pitch'])
    paires = [(max(h), max(b)) for h, b in au.values() if h and b and max(h) != max(b)]
    return sum(h < b for h, b in paires) <= CROISEMENTS_MAX * len(paires)


def _tranches(portee):
    """Balayage de la portée : (début, fin, voix triées du haut vers le bas, notes par voix, notes actives).

    Le haut et le bas sont ceux de l'écriture : la voix aux hampes en haut (« sens » 1) est au-dessus de celle aux hampes en
    bas (-1), même quand elle passe en dessous d'elle (croisement) ou la rejoint. La hauteur ne départage que des voix dont
    les hampes ne disent rien (_hampes_disent_la_voix)."""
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
    hampes = defaultdict(int)  # sens des hampes de chaque voix dans chaque mesure
    fiables = _hampes_disent_la_voix(notes)
    for x in notes + rests if fiables else []:
        hampes[x['voix'], x['mesure']] += x.get('sens', 0)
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

        def sens(v):
            s = fiables and sum(x.get('sens', 0) for x in par_voix.get(v, [])) or hampes.get((v, mesure), 0)
            return (s > 0) - (s < 0)
        rangs = {v: sens(v) for v in set(par_voix) | silences_v}
        # (homr n'écrit la hampe que de certaines notes, et une ronde n'en a pas : une voix sans hampe ne se classe pas)
        connues = 0 not in rangs.values()
        voix = sorted(rangs, key=lambda v: (-rangs[v] if connues else 0, -h(v), _vid(v)))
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


COMBLEMENT_MAX = 2  # au-delà, ce n'est plus un mélisme mais un texte propre (voix divisée, réponse)


def _sans_comblement(notes, couplet, entour=None):
    """Notes où le mélisme d'un couplet k n'est plus comblé par une syllabe du couplet 1 (_couplet) : une note sans
    syllabe de k, entre une syllabe de k de sa mesure et une autre de la même mesure ou de la suivante, prolonge k. Un
    refrain, écrit sur le couplet 1 seul, n'a pas de syllabe de k après lui et garde ses paroles ; de même plus de
    COMBLEMENT_MAX syllabes de suite (« dans la joie » d'une voix divisée, écrit sur la deuxième ligne), et une note qui
    suit un silence de sa voix (elle ne prolonge rien). entour : toutes les notes de la portée d'où celles-ci sont tirées
    (separe), quand elles n'en sont qu'une partie."""
    entour = entour or notes
    finit = {(x['voix'], x['t'] + x['dur']) for x in entour}
    def voulu(x):
        return x['passage'] if couplet == 'auto' else int(couplet)
    par = defaultdict(lambda: defaultdict(list))  # couplet -> mesure -> instants
    au = defaultdict(list)
    for x in entour:
        au[x['t']].append(x)
        for k in x['paroles']:
            par[k][x['mesure']].append(x['t'])
    trous = {}  # instant d'une syllabe d'un autre couplet, sans syllabe de k -> longueur de sa suite
    suite = []
    for t in sorted({x['t'] for x in entour if x['paroles']}):
        if any(voulu(x) in x['paroles'] for x in au[t]):
            suite = []
        else:
            suite.append(t)
            trous.update(dict.fromkeys(suite, len(suite)))
    out = []
    for x in notes:
        k = voulu(x)
        if x['paroles'] and k in par and (x.get('voix_lue', x['voix']), x['t']) in finit \
                and trous.get(x['t'], COMBLEMENT_MAX + 1) <= COMBLEMENT_MAX:
            ici = par[k].get(x['mesure'], [])
            if any(t < x['t'] for t in ici) and (any(t > x['t'] for t in ici) or par[k].get(x['mesure'] + 1)):
                x = dict(x, paroles={})
        out.append(x)
    return out


def _rattrape(line, emprunt, avec, couplet, meme=True):
    """Paroles reprises d'une autre portée : ses syllabes tombées pendant une note de cette voix. Une note sans syllabe
    prend celle qui tombe pendant elle (« nos cam-pagnes » : noire pointée, croche, blanche au-dessus de noire, noire,
    blanche), ou la laisse à l'attaque suivante, sans syllabe elle aussi, si elle en est plus proche ; une
    note qui entre après un silence prend celle que l'autre portée a commencée pendant ce silence. Sur une note qui a
    déjà la sienne, la syllabe va à l'attaque suivante si elle est libre (« Lord is » sur une blanche pointée et une
    noire) ; sinon, si les deux portées ont le même rythme (meme : _meme_rythme), la fin d'un mot est chantée en répétant
    la note tenue. avec : mesures aux paroles propres, où
    seules les notes d'après la dernière syllabe, juste avant une mesure reprise, sont complétées. Une voix qui entre
    après un silence sur une fin de mot (« -ture », le mot de l'autre voix de la portée) quand l'autre portée commence un
    mot suit cette portée jusqu'à son prochain silence."""
    syl = {}
    for x in emprunt:
        ly = _couplet(x['paroles'], x['passage'], couplet)
        if ly and not fredonne.marquee(ly):
            syl.setdefault(x['t'], (ly, x['mesure']))
    instants = sorted(syl)
    derniere = {e['mesure']: e['t'] for e in line if e.get('texte') and e['mesure'] in avec}

    def reprise(t, mesure, ly):
        if mesure not in avec:
            return True
        # (la fin d'un mot dont le début n'est pas chanté ici ne se reprend pas)
        return mesure + 1 not in avec and derniere.get(mesure, t) < t and ly['syl'] in ('begin', 'single')
    out, suit = [], False
    for i, e in enumerate(line):
        if e['pitch'] is None or e.get('fredonne') or e.get('propres'):
            out.append(e)
            suit = False
            continue
        if out and out[-1]['pitch'] is None:
            suit = e.get('syl') in ('middle', 'end') and e['t'] in syl and syl[e['t']][0]['syl'] in ('begin', 'single')
        if suit and e['mesure'] in avec:
            e = {k: v for k, v in e.items() if k not in ('texte', 'syl', 'suite', 'slur')}
            e.update({'texte': syl[e['t']][0]['texte'], 'syl': syl[e['t']][0]['syl']} if e['t'] in syl else {'slur': True})
        if not e.get('texte') and e['t'] in syl and e['mesure'] in avec \
                and reprise(e['t'], e['mesure'], syl[e['t']][0]):
            ly = syl[e['t']][0]
            e = dict({k: v for k, v in e.items() if k != 'slur'}, texte=ly['texte'], syl=ly['syl'])
        out.append(e)
        i0 = bisect.bisect_right(instants, e['t'])  # syllabes tombées pendant la note, bornes exclues
        perdues = [(t, syl[t][0]) for t in instants[i0:bisect.bisect_left(instants, e['t'] + e['dur'], i0)]
                   if reprise(t, syl[t][1], syl[t][0])]
        if not perdues:
            # entrée après un silence, au milieu d'une syllabe de l'autre portée : c'est elle que la voix chante
            muet = out[-2] if len(out) > 1 and out[-2]['pitch'] is None else None
            k = bisect.bisect_left(instants, e['t']) - 1
            if muet and k >= 0 and not out[-1].get('texte') and e['t'] not in syl and instants[k] >= muet['t'] \
                    and reprise(instants[k], syl[instants[k]][1], syl[instants[k]][0]):
                ly = syl[instants[k]][0]
                out[-1] = dict(out[-1], texte=ly['texte'], syl=ly['syl'])
            continue
        suiv = line[i + 1] if i + 1 < len(line) else None
        libre = suiv and suiv['pitch'] is not None and not suiv.get('texte') and suiv['t'] not in syl \
            and not suiv.get('fredonne') and not suiv.get('propres')
        if not out[-1].get('texte') and not (libre and len(perdues) == 1
                                             and suiv['t'] - perdues[0][0] < perdues[0][0] - e['t']):
            ly = perdues.pop(0)[1]
            out[-1] = dict({k: v for k, v in out[-1].items() if k != 'slur'}, texte=ly['texte'], syl=ly['syl'])
        if len(perdues) == 1 and libre:
            ly = perdues[0][1]
            line[i + 1] = dict({k: v for k, v in suiv.items() if k != 'slur'}, texte=ly['texte'], syl=ly['syl'])
            continue
        for t, ly in perdues if meme else ():
            if ly['syl'] in ('middle', 'end') and e['mesure'] not in avec:
                fin = out[-1]['t'] + out[-1]['dur']
                out[-1] = dict(out[-1], dur=t - out[-1]['t'])
                out.append({'t': t, 'dur': fin - t, 'pitch': e['pitch'], 'po': e.get('po'), 'mesure': e['mesure'],
                            'texte': ly['texte'], 'syl': ly['syl']})
    return out


def construit(portee, divisions, couplet='auto', emprunt=None):
    """Lignes d'une portée. divisions : nombre de divisions de chaque pupitre, de haut en bas.

    emprunt : notes d'une autre portée dont on reprend les paroles dans les mesures où celle-ci n'en a pas.
    """
    if isinstance(divisions, int):
        divisions = [divisions]
    entour = portee.get('entour')
    portee = dict(portee, notes=_sans_comblement(portee['notes'], couplet, entour))
    ecrites = _sans_comblement(entour, couplet) if entour else portee['notes']
    debut = defaultdict(list)
    for x in ecrites:
        debut[x['t']].append(x)
    externes = defaultdict(list)
    if emprunt:
        emprunt = _sans_comblement(emprunt, couplet)
        avec = {x['mesure'] for x in ecrites if x['paroles']}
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
    if emprunt:
        meme = bool(_meme_rythme({'notes': ecrites}, {'notes': emprunt}))
        lignes = [_rattrape(x, emprunt, avec, couplet, meme) for x in lignes]
    return lignes


def divisions_max(portee, npupitres=1):
    """Nombre maximal de hauteurs différentes chantées ensemble par chaque pupitre de la portée."""
    best = [1] * npupitres
    for a, b, voix, par_voix, actives in _tranches(portee):
        for k, g in enumerate(_groupes(voix, par_voix, actives, [1] * npupitres)):
            best[k] = max(best[k], len({x['pitch'] for x in g}))
    return best if npupitres > 1 else best[0]


def _divisions(portee, s):
    """Divisions d'un pupitre seul sur sa portée ; s'il finit sur une portée resserrée (_resserre), il n'y compte que
    les notes de son rang."""
    if s.get('rang') is None:
        return divisions_max(portee)
    n0 = s['tutti'][1]
    avant, apres = (dict(portee, notes=[x for x in portee['notes'] if (x['mesure'] >= n0) == q],
                         silences=[x for x in portee['silences'] if (x['mesure'] >= n0) == q]) for q in (False, True))
    return max(divisions_max(avant), divisions_max(apres, 2)[s['rang']])


def _serree(nom, cle=''):
    """Pupitres annoncés par le nom d'une portée (« S/A », « Sopranos-Altos », « Hommes »…), ou None."""
    n = re.sub(r'[^a-zàâéèêëîïôöùûüç]', '', nom.lower())
    # (« Sopranos (en fa) » finit par un a sans nommer d'alto : un « a » seul ne suit que le nom du pupitre)
    sa = re.fullmatch(r'(s|sop\w*)alt\w*|(s|sop|sopr|sopran[oei]?s?)a', n) or n in ('femmes', 'women', 'ladies', 'dames')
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


def _claviers(portees):
    """Portées réunies par une accolade à côté d'autres portées qui, elles, ont des paroles : le piano ou l'orgue.

    Un chœur sur deux portées est lui aussi souvent sous une accolade (« S/A » et « T/B » sous un soliste) : il a des
    paroles sous au moins une de ses portées, ou des noms de pupitres."""
    def paroles(p):
        return sum(1 for n in p['notes'] if n['paroles']) / (len({n['t'] for n in p['notes']}) or 1)
    out = set()
    if not any(not p.get('accolade') and any(n['paroles'] for n in p['notes']) for p in portees):
        return out
    for acc, g in itertools.groupby(range(len(portees)), key=lambda i: bool(portees[i].get('accolade'))):
        g = list(g)
        if acc and not any(paroles(portees[i]) >= PEU_DE_PAROLES or _serree(portees[i]['nom'], portees[i]['cle'])
                           or (pupitre(portees[i]['nom']) or '').startswith(SATB) for i in g):
            out.update(g)
    return out


def _main_gauche(portees, structure):
    """Main gauche d'un clavier dont seule la portée du haut porte le nom (scan : accolade pas vue) : la portée en clé
    de fa, sans nom ni paroles, juste sous une portée en clé de sol nommée « Piano » ou « Orgue » et pas chantée."""
    return {i for i, p in enumerate(portees) if i and p['cle'].startswith('F') and structure[i]['peu_de_paroles']
            and re.fullmatch(r'(Portée \d+)?', p['nom'].strip()) and portees[i - 1]['cle'].startswith('G')
            and not structure[i - 1]['chante'] and any(k in portees[i - 1]['nom'].lower() for k in CLAVIERS)}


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


def _systemes(partition, notes):
    """Systèmes où sonnent ces notes (à défaut de systèmes connus, leurs mesures)."""
    sys_ = {m['n']: m['sys'] if m.get('sys') is not None else ('m', m['n']) for m in partition.get('mesures') or []}
    return {sys_.get(x['mesure'], ('m', x['mesure'])) for x in notes}


def _resserre(partition, chantees):
    """Chœur à quatre portées qui finit sur deux : {portée: (portée qui la porte ensuite, première mesure, rang)}.

    Les portées des altis et des basses ne sont plus dessinées à partir d'un système et jusqu'à la fin, et celles des
    sopranes et des ténors, qui n'avaient qu'une voix, portent alors des accords ou deux voix : elles sont devenues
    S/A et T/B. Chaque pupitre continue sur la portée resserrée, au rang 0 (en haut) ou 1 (en bas). Il faut que les
    deux portées changent ensemble : une seule qui se charge d'accords est un pupitre divisé."""
    mesures = partition.get('mesures') or []
    if len(chantees) != 4 or not mesures or any(m.get('sys') is None for m in mesures):
        return {}
    portees = partition['portees']
    a, b, c, d = chantees
    if [portees[i]['cle'][:1] for i in (a, b, d)] != ['G', 'G', 'F'] or not all(portees[i]['notes'] for i in chantees):
        return {}
    dessine = {i: _systemes(partition, portees[i]['notes']) for i in chantees}
    der = max(k for k, m in enumerate(mesures) if m['sys'] in dessine[b] | dessine[d])
    queue = mesures[der + 1:]
    if not queue or not dessine[b] & dessine[d]:
        return {}
    n0 = queue[0]['n']
    for i in (a, c):
        avant, apres = ([x for x in portees[i]['notes'] if (x['mesure'] >= n0) == q] for q in (False, True))
        if not avant or not apres or _part_accords({'notes': avant}) > 0.1 or _part_accords({'notes': apres}) <= 0.2:
            return {}
    return {a: (a, n0, 0), b: (a, n0, 1), c: (c, n0, 0), d: (c, n0, 1)}


def _suites(partition, chantees, serres, relais):
    """Pupitres écrits tantôt sur leur portée (partition ouverte), tantôt sur une portée serrée : {(portée, rang du
    pupitre): (portée, rang) du pupitre qu'il continue}. Les deux portent alors le même nom et font une seule piste.

    Seules se rejoignent des portées qui ne chantent jamais dans un même système : un déchant « Soprano » au-dessus
    d'une portée « S/A » reste une piste à part."""
    portees = partition['portees']
    out = {(i, k): (j, k) for i, j in relais.items() for k in range(len(serres.get(j) or [0]))}
    ou = {s['index']: _systemes(partition, portees[s['index']]['notes']) for s in chantees}
    ouvertes = defaultdict(list)
    for s in chantees:
        if not serres.get(s['index']) and s['index'] not in relais:
            ouvertes[pupitre(s['nom'])].append(s['index'])
    pistes = {}  # nom de pupitre -> (portée, rang) de sa piste, et systèmes où elle chante déjà
    for s in chantees:
        i = s['index']
        if not serres.get(i) or i in relais:
            continue
        seules = [ouvertes[nom] for nom in serres[i]]
        if any(len(x) > 1 for x in seules):
            continue  # « Soprano » écrit sur deux portées : laquelle continue ?
        cibles = [((x[0], 0), ou[x[0]]) if x else pistes.get(nom) for nom, x in zip(serres[i], seules)]
        # (la piste a pu déjà être prolongée par une autre portée serrée)
        cibles = [pistes[nom] if x and nom in pistes and pistes[nom][0] == x[0] else x
                  for nom, x in zip(serres[i], cibles)]
        if any(x and x[1] & ou[i] for x in cibles):
            continue
        for k, (nom, x) in enumerate(zip(serres[i], cibles)):
            if x:
                out[i, k] = x[0]
            pistes[nom] = (x[0], x[1] | ou[i]) if x else ((i, k), ou[i])
    return out


def _noms_serres(partition, chantees, relais):
    """{portée: [pupitre du haut, pupitre du bas] ou None} : nom explicite, ou chœur à deux portées (sol puis fa)
    chargées d'accords."""
    portees = partition['portees']
    serres = {s['index']: _serree(s['nom'], portees[s['index']]['cle']) for s in chantees}
    # étiquette lue à moitié : « B. » sur la portée « T. B. » d'un autre système (deux voix, et ni ténor ni basse seuls)
    noms = {s['index']: pupitre(s['nom']) for s in chantees}
    for i, nom in noms.items():
        j = next((j for j, x in serres.items() if x and nom in x), None)
        if serres[i] or j is None or any(k != i and noms[k] in serres[j] for k in noms):
            continue
        p, q = portees[i], portees[j]
        if p['cle'] == q['cle'] and _part_accords(p) > 0.2 and not (
                _systemes(partition, p['notes']) & _systemes(partition, q['notes'])):
            serres[i] = serres[j]
    if any(serres.values()):
        return serres
    # deux portées chantées, sol puis fa, chargées d'accords ou de deux voix : SATB serré. Elles peuvent être tout le
    # chœur, ou celui d'une pièce dont d'autres systèmes nomment les quatre pupitres, chacun sur sa portée
    reste = [i for i in noms if i not in relais]
    satb = [i for i in reste if noms[i] in SATB]
    if len(satb) == 4 and len({noms[i] for i in satb}) == 4:
        ou = _systemes(partition, [x for i in satb for x in portees[i]['notes']])
        reste = [i for i in reste if i not in satb]
        if any(ou & _systemes(partition, portees[i]['notes']) for i in reste):
            return serres
    if len(reste) == 2:
        a, b = ({'cle': portees[i]['cle'], 'notes': portees[i]['notes'] + [
            x for k, j in relais.items() if j == i for x in portees[k]['notes']]} for i in reste)
        if a['cle'].startswith('G') and b['cle'].startswith('F') and all(_part_accords(p) > 0.2 for p in (a, b)):
            serres[reste[0]], serres[reste[1]] = ['Soprano', 'Alto'], ['Ténor', 'Basse']
            for k, j in relais.items():
                serres[k] = serres[j]
    return serres


def _chantee(partition, s):
    """Portée que chante une entrée de structure : la sienne, et, pour un chœur réuni à l'autre (s['tutti'] =
    [portée, mesure n], voir _tutti), celle de l'autre chœur dès la mesure n."""
    p = partition['portees'][s['index']]
    if not s.get('tutti'):
        return p
    j, n0 = s['tutti']
    q = partition['portees'][j]
    if p.get('entour') and q.get('entour'):
        p = dict(p, entour=[x for x in p['entour'] if x['mesure'] < n0] + [x for x in q['entour'] if x['mesure'] >= n0])
    return dict(p, notes=[x for x in p['notes'] if x['mesure'] < n0] + [x for x in q['notes'] if x['mesure'] >= n0],
                silences=[x for x in p['silences'] if x['mesure'] < n0]
                + [x for x in q['silences'] if x['mesure'] >= n0])


EMPRUNT_MIN = 4  # syllabes à reprendre au moins
EMPRUNT_RYTHME = 0.6  # part des attaques communes, vue de chacune des deux portées


def _meme_rythme(p, q):
    """Syllabes que la portée p, dans ses mesures sans paroles, peut reprendre de q : celles de ses attaques. 0 si les
    deux n'y chantent pas au même rythme (vocalise, note tenue ou mélisme de p sous les paroles de q)."""
    avec = {n['mesure'] for n in p['notes'] if n['paroles'] or n.get('fredonne')}
    miennes = {n['t'] for n in p['notes'] if n['mesure'] not in avec and not n.get('liee')}
    mesures = {n['mesure'] for n in p['notes'] if n['mesure'] not in avec}
    syllabes = {n['t'] for n in q['notes'] if n['paroles'] and n['mesure'] in mesures}
    c = len(miennes & syllabes)
    return c if c >= EMPRUNT_MIN and c >= EMPRUNT_RYTHME * max(len(miennes), len(syllabes)) else 0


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
                    'peu_de_paroles': avec_paroles < PEU_DE_PAROLES * attaques})
    if not any(s['chante'] for s in out):
        # tout ressemble à un clavier (accolade lue « Piano ») : c'est en fait le chœur
        for s in out:
            s['chante'] = bool(portees[s['index']]['notes'])
    for i in _accompagnement(portees) | _claviers(portees) | _main_gauche(portees, out):
        out[i]['chante'] = False
    ch = [s['index'] for s in out if s['chante']]
    resserre = _resserre(partition, ch)
    tutti = {} if resserre else _tutti(partition, ch)
    relais = {}  # portée -> portée du même chœur, dessinée dans les autres systèmes
    if tutti and not (_systemes(partition, [x for i in tutti for x in portees[i]['notes']])
                      & _systemes(partition, [x for j, _ in tutti.values() for x in portees[j]['notes']])):
        # les deux chœurs ne sont jamais dans un même système : c'est un seul chœur, que le lecteur a rangé sur
        # d'autres portées quand la mise en page a changé
        relais, tutti = {i: j for i, (j, _) in tutti.items()}, {}
    if tutti or resserre:
        # chœur réuni à l'autre : ce qu'il chante (notes, paroles, divisions) compte la fin de l'autre chœur
        for i, (j, n0) in tutti.items():
            out[i]['tutti'] = [j, n0]
        for i, (j, n0, rang) in resserre.items():
            out[i]['tutti'], out[i]['rang'] = [j, n0], rang
        portees = [_chantee(partition, s) for s in out]
        for s in out:
            p = portees[s['index']]
            s['paroles'] = sum(1 for n in p['notes'] if n['paroles'])
            s['peu_de_paroles'] = s['paroles'] < 0.2 * (len({n['t'] for n in p['notes']}) or 1)
    chantees = [s for s in out if s['chante']]
    # partition serrée : nom explicite, ou deux portées chantées (sol puis fa) chargées d'accords
    serres = {} if resserre else _noms_serres(partition, chantees, relais)
    for s in out:
        p = portees[s['index']]
        noms = serres.get(s['index']) if s['chante'] else None
        if noms:
            dm = divisions_max(p, 2)
            s['pupitres'] = [{'nom': n, 'divisions': min(d, 2), 'lignes': noms_lignes(n, min(d, 2))}
                             for n, d in zip(noms, dm)]
        else:
            d = min(_divisions(p, s), 4) if s['chante'] else 1
            s['pupitres'] = [{'nom': s['nom'], 'divisions': d, 'lignes': noms_lignes(s['nom'], d)}]
        s['paroles_de'] = None
    # noms de pupitre uniques : une portée « Soprano » (déchant) et une portée « S/A » donneraient deux fois les
    # lignes « Soprano 1 (aigu) »… et l'une écraserait l'autre (les lignes sont rangées par nom)
    suites = _suites(partition, chantees, serres, relais)
    vus = set()
    for s in out:
        for rang, pu in enumerate(s['pupitres'] if s['chante'] else []):
            if (s['index'], rang) in suites:
                continue  # continue un autre pupitre : son nom, ci-dessous
            nom, k = pu['nom'], 1
            while nom in vus:
                k += 1
                nom = f"{pu['nom']} ({k})"
            if nom != pu['nom']:
                pu['nom'], pu['lignes'] = nom, noms_lignes(nom, pu['divisions'])
            vus.add(nom)
    for cible in set(suites.values()):
        # même piste : même nom et mêmes divisions, le plus grand nombre des deux écritures
        memes = [out[i]['pupitres'][k] for i, k in [cible] + [x for x, y in suites.items() if y == cible]]
        n = max(pu['divisions'] for pu in memes)
        for pu in memes:
            pu.update(nom=memes[0]['nom'], divisions=n, lignes=noms_lignes(memes[0]['nom'], n))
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
        elif s['chante']:
            # paroles propres à un passage seulement (entrée décalée des hommes), le reste écrit sous l'autre portée
            src = [(c, -abs(x['index'] - s['index']), -x['index']) for x in out if x['chante'] and x is not s
                   and (c := _meme_rythme(portees[s['index']], portees[x['index']]))]
            if src:
                s['paroles_de'] = -max(src)[2]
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
    emprunter les paroles d'une autre portée ; chacune de ses attaques est rechantée. De même une note cochée « bouche
    fermée » dans l'éditeur (fredonne.MARQUE), que les autres voix ne reprennent pas."""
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
        tenue = x.get('liee') and prev and prev['pitch'] == x['pitch']
        cochee = fredonne.marquee(ly)
        if cochee:
            ly, fred = None, 'm'
        if ly is None and not cochee and not tenue and not x.get('propres'):  # (propres : voix_paroles a décidé, c'est un mélisme)
            v = x.get('voix_lue', x['voix'])
            autres = sorted(debut[a], key=lambda y: (y['voix'] != v, _vid(y['voix'])))
            for y in autres + ([] if fred else (externes or {}).get(a, [])):
                ly = _couplet(y['paroles'], y['passage'], couplet)
                if ly and not fredonne.marquee(ly):
                    break
                ly = None
    fred = fred if ly is None else None
    # même note qui continue (la tranche est coupée par une autre voix), ou note liée à la précédente. Deux attaques de
    # même hauteur sans syllabe ne sont plus collées (chantier L : « si si si » chanté comme une blanche) : la note
    # répétée se rechante sur la voyelle de la syllabe en cours (chant.plan_phonemes)
    if prev and prev['pitch'] == x['pitch'] and prev['t'] + prev['dur'] == a and ly is None             and (not attaque or x.get('liee')):
        prev['dur'] += b - a
        prev['po'] = prev.get('po') or x['po']
        return
    ev = {'t': a, 'dur': b - a, 'pitch': x['pitch'], 'po': x['po'], 'mesure': x['mesure']}
    if x.get('propres'):
        ev['propres'] = True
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


def _enchaine(a, b):
    """Une seule ligne de deux qui ne chantent pas en même temps (systèmes différents)."""
    out, t = [], F(0)
    for e in sorted((e for e in a + b if e['pitch'] is not None), key=lambda e: e['t']):
        if e['t'] < t:  # une note tenue au-delà de son système s'arrête à l'entrée suivante
            if e['t'] <= out[-1]['t']:
                continue
            out[-1]['dur'] = e['t'] - out[-1]['t']
        elif e['t'] > t:
            out.append({'t': t, 'dur': e['t'] - t, 'pitch': None})
        out.append(e)
        t = e['t'] + e['dur']
    return out


def en_meme_temps(partition, s, autre):
    """Deux entrées de structure chantent-elles dans un même système ? (sinon elles peuvent porter le même nom : leurs
    lignes s'enchaînent en une seule piste)"""
    return bool(_systemes(partition, _chantee(partition, s)['notes'])
                & _systemes(partition, _chantee(partition, autre)['notes']))


def _construit_entree(p, s, structure, divs, couplet, emprunt):
    """Lignes d'une entrée de structure ; un pupitre qui finit sur une portée resserrée (_resserre) y prend son rang."""
    if s.get('rang') is None or len(divs) != 1:
        return construit(p, divs, couplet, emprunt)
    (j, n0), rang = s['tutti'], s['rang']
    avant, apres = (dict(p, notes=[x for x in p['notes'] if (x['mesure'] >= n0) == q],
                         silences=[x for x in p['silences'] if (x['mesure'] >= n0) == q]) for q in (False, True))
    voisin = next((pupitres_de(x)[0]['divisions'] for x in structure
                   if x.get('tutti') == s['tutti'] and x.get('rang') == 1 - rang), 1)
    d2 = [divs[0], voisin] if rang == 0 else [voisin, divs[0]]
    bas = construit(apres, d2, couplet, emprunt)
    bas = bas[:d2[0]] if rang == 0 else bas[d2[0]:]
    return [_enchaine(x, y) for x, y in zip(construit(avant, divs, couplet, emprunt), bas)]


def _decidees(notes, s):
    """Notes d'une portée relue après une correction : le fichier ne dit ni quelles paroles la lecture a décidées voix par
    voix (« propres »), ni les passages fredonnés, ni où ils finissent (la suite reprend parfois les paroles d'une autre
    portée) ; la structure du projet s'en souvient (separe). Un « Hum » ajouté dans l'éditeur garde son passage."""
    propres, modes = set(s.get('propres') or ()), dict(map(tuple, s.get('fredonne') or ()))
    out, connu = [], False
    for x in sorted(notes, key=lambda x: x['t']):
        x = dict(x, propres=True) if x['mesure'] in propres else dict(x)
        if x['paroles']:
            connu = False
        elif float(x['t']) in modes:
            x['fredonne'], connu = modes[float(x['t'])], True
        elif connu:
            x.pop('fredonne', None)
        out.append(x)
    return out


def _entouree(partition, s):
    """La portée chantée et, si elle était écrite avec d'autres pupitres (« S/A », separe), ce qu'ils chantent : une syllabe
    n'est souvent écrite que pour l'un des deux. La partition séparée le sait par « entour » ; relue après une correction,
    elle le retrouve sur les portées séparées d'une même portée (« ecrits_avec »)."""
    p = _chantee(partition, s)
    if not p.get('entour') and (s.get('propres') or s.get('fredonne')):
        p = dict(p, notes=_decidees(p['notes'], s))
    if p.get('entour') or not s.get('ecrits_avec'):
        return p
    portees = partition['portees']
    entour = list(p['notes'])
    for k, i in enumerate(s['ecrits_avec']):
        if 0 <= i < len(portees):
            entour += [dict(x, voix=f"{k + 1}00{x['voix']}") for x in portees[i]['notes']]
    return dict(p, entour=sorted(entour, key=lambda x: (x['t'], -x['pitch'])))


def toutes(partition, structure, couplet='auto'):
    """{nom de ligne: {'portee': i, 'evts': [...]}} pour les portées chantées. Deux portées qui donnent le même nom
    (partition ouverte puis serrée, voir _suites) font une seule ligne."""
    fin = partition['mesures'][-1]['debut'] + partition['mesures'][-1]['duree']
    out = {}
    for s in structure:
        if not s['chante']:
            continue
        cession.cede()  # site : moteur.cession
        p = _entouree(partition, s)
        src = s.get('paroles_de')
        sd = next((x for x in structure if x['index'] == src), {'index': src}) if src is not None else None
        q = _entouree(partition, sd) if src is not None and src != s['index'] else None
        emprunt = q and (q.get('entour') or q['notes'])
        divs = [x['divisions'] for x in pupitres_de(s)]
        for nom, evts in zip(lignes_de(s), [_recitations(x) for x in _construit_entree(p, s, structure, divs, couplet,
                                                                                      emprunt)]):
            if nom in out:
                evts = _enchaine(out[nom]['evts'], evts)
            if evts and evts[-1]['t'] + evts[-1]['dur'] < fin:
                evts.append({'t': evts[-1]['t'] + evts[-1]['dur'], 'dur': fin - evts[-1]['t'] - evts[-1]['dur'],
                             'pitch': None})
            if not evts:
                evts = [{'t': F(0), 'dur': fin, 'pitch': None}]
            out[nom] = {'portee': out[nom]['portee'] if nom in out else s['index'], 'evts': evts}
    return out


# --- une portée par pupitre ------------------------------------------------------------

def _part_du_pupitre(portee, divisions, k):
    """(notes, silences) du k-ième pupitre d'une portée qui en porte plusieurs, répartis comme les pistes (_groupes) : un
    unisson va à chacun, et une note prêtée s'arrête quand le pupitre reprend sa propre voix. Une note sans syllabe prend
    celle que l'autre voix de la portée chante au même instant (comme _ajoute) : elle ne sera plus sous la même portée."""
    au = defaultdict(list)
    for x in portee['notes']:
        au[x['t']].append(x)
    fins, prises, silences = {}, {}, []  # id de note -> fin de ce qu'en chante le pupitre, note
    muets = defaultdict(list)
    for x in portee['silences']:
        muets[x['t']].append(x)
    for a, b, voix, par_voix, actives in _tranches(portee):
        for x in _groupes(voix, par_voix, actives, divisions)[k]:
            if x['t'] == a or fins.get(id(x)) == a:
                prises[id(x)], fins[id(x)] = x, b
        n = len(voix)
        for x in muets.get(a, []):
            if n < 2 or x['voix'] not in voix or round(voix.index(x['voix']) * (len(divisions) - 1) / (n - 1)) == k:
                silences.append(dict(x))
    notes = [dict(x, dur=fins[i] - x['t'], voix_lue=x['voix']) for i, x in prises.items()]
    notes.sort(key=lambda x: (x['t'], -x['pitch']))
    for t, g in itertools.groupby(notes, key=lambda x: x['t']):
        x = next(g)
        if x['paroles'] or x.get('liee') or x.get('propres') or any(y['paroles'] for y in g):
            continue
        autres = sorted(au[t], key=lambda y: (y['voix'] != x['voix'], _vid(y['voix'])))
        x['paroles'] = next((y['paroles'] for y in autres if y['paroles']), {})
    return notes, _hors_notes(silences, notes)


def _hors_notes(silences, notes):
    """Silences moins ce que chantent les notes : sur une portée à plusieurs pupitres, le silence d'une voix ne fait taire
    aucune division du pupitre tant que l'autre voix chante (construit) ; seul sur sa portée, il en ferait taire une."""
    out, fins, i, actives = [], sorted((x['t'], x['t'] + x['dur']) for x in notes), 0, []
    for s in sorted(silences, key=lambda s: s['t']):
        t, fin = s['t'], s['t'] + s['dur']
        while i < len(fins) and fins[i][0] < fin:
            actives.append(fins[i])
            i += 1
        actives = [x for x in actives if x[1] > t]
        trous, a = [], t
        for d, f in sorted(actives):
            if d >= fin:
                break
            if d > a:
                trous.append((a, d))
            a = max(a, f)
        if a < fin:
            trous.append((a, fin))
        out += [s if b - a == s['dur'] else dict(s, t=a, dur=b - a) for a, b in trous]
    return out


def _une_voix(notes, silences):
    """Numéros de voix d'une portée séparée : une seule voix dans les mesures où rien ne se chevauche."""
    par_mesure = defaultdict(list)
    for x in notes + silences:
        par_mesure[x['mesure']].append(x)
    for xs in par_mesure.values():
        fin = debut = None
        for x in sorted(xs, key=lambda x: (x['t'], x['dur'])):
            if fin is not None and x['t'] < fin and (x['t'], x['t'] + x['dur']) != (debut, fin):
                break
            debut, fin = x['t'], x['t'] + x['dur']
        else:
            for x in xs:
                x['voix'] = '1'


def plan_separation(partition):
    """Comment donner à chaque pupitre chanté sa portée : {'structure' (structure_auto), 'sorties' (entrées de structure des
    portées séparées), 'place' ((portée lue, rang du pupitre) -> portée séparée), 'origines' (par portée séparée :
    [(entrée lue, rang)]), 'morceaux' (par portée séparée : [(portée lue, divisions de ses pupitres, rang, borne)], borne =
    None ou (mesure n, vrai si le morceau commence là) ; None : portée gardée telle quelle)}. Ou None s'il n'y a rien à
    séparer, avec la structure."""
    structure = structure_auto(partition)
    chantees = [s for s in structure if s['chante']]
    noms = [pu['nom'] for s in chantees for pu in s['pupitres']]
    if all(len(s['pupitres']) == 1 and s.get('rang') is None for s in chantees) and len(set(noms)) == len(noms):
        for s in chantees:
            _retient(partition, s, partition['portees'][s['index']])
        return None, structure
    sortie, place, sources = [], {}, []
    par_nom = {}
    for s in structure:
        for k, pu in enumerate(s['pupitres']):
            n = par_nom.get(pu['nom']) if s['chante'] else None
            if n is None:
                n = len(sortie)
                sortie.append(dict(s, index=n, nom=pu['nom'] if s['chante'] else s['nom'], pupitres=[pu]))
                sources.append([])
                if s['chante']:
                    par_nom[pu['nom']] = n
            place[s['index'], k] = n
            sources[n].append((s, k))
    morceaux = []
    for origines in sources:
        s0 = origines[0][0]
        if not s0['chante'] or len(origines) == len(s0['pupitres']) == 1 and s0.get('rang') is None:
            morceaux.append(None)  # pas chantée, ou déjà seule, et partout, sur sa portée
            continue
        ms = []
        for s, k in origines:
            divs = [pu['divisions'] for pu in s['pupitres']]
            if s.get('rang') is None:
                ms.append((s['index'], divs, k, None))
                continue
            j, n0 = s['tutti']  # chœur qui se resserre (_resserre) : sa portée, puis son rang de la portée resserrée
            voisin = next((x['pupitres'][0]['divisions'] for x in chantees
                           if x.get('tutti') == s['tutti'] and x.get('rang') == 1 - s['rang']), 1)
            d2 = [divs[0], voisin] if s['rang'] == 0 else [voisin, divs[0]]
            ms += [(s['index'], divs, 0, (n0, False)), (j, d2, s['rang'], (n0, True))]
        morceaux.append(ms)
    return {'sorties': sortie, 'place': place, 'origines': sources, 'morceaux': morceaux}, structure


def portee_seule(origines):
    """Portée lue où le pupitre est écrit seul, s'il y en a une (sa clé vaut pour tout le pupitre), sinon la première."""
    return next((s for s, _ in origines if len(s['pupitres']) == 1), origines[0][0])['index']


def _retient(partition, s, p):
    """Note dans la structure ce qu'un fichier d'édition tiré d'un PDF ne dira pas (_decidees) : les mesures d'une portée aux
    paroles décidées voix par voix, et ses vocalises (la bouche fermée, elle, est écrite dans le fichier :
    musicxml_portees)."""
    if not partition.get('source', '').startswith('PDF'):
        return
    par_mesure = defaultdict(list)
    for x in p['notes']:
        par_mesure[x['mesure']].append(bool(x.get('propres')))
    propres = sorted(m for m, v in par_mesure.items() if all(v))
    modes = {float(x['t']): x['fredonne'] for x in p['notes']
             if x.get('fredonne') not in (None, 'm') and not x['paroles']}
    if propres:
        s['propres'] = propres
    if modes:
        s['fredonne'] = sorted(map(list, modes.items()))


def separe(partition, plan=None):
    """(partition, structure) où chaque pupitre chanté a sa portée, une seule du début à la fin.

    Une partition serrée (« S/A », « T/B »), ou tantôt serrée tantôt ouverte, montrait à l'éditeur des portées à deux
    pupitres, à côté de portées par pupitre vides la moitié du temps. Les pistes, elles, sont les mêmes avant et après.
    Une partition qui a déjà une portée par pupitre est rendue telle quelle."""
    if plan is None:
        plan, structure = plan_separation(partition)
        if plan is None:
            return partition, structure
    portees, sources, place = partition['portees'], plan['origines'], plan['place']
    sortie = [dict(e) for e in plan['sorties']]
    nouvelles = []
    for n, (origines, pieces) in enumerate(zip(sources, plan['morceaux'])):
        s0 = origines[0][0]
        if pieces is None:
            p = portees[s0['index']]
            nouvelles.append(dict(p, nom=sortie[n]['nom']) if s0['chante'] else p)
            continue
        morceaux = []
        for i, divs, k, borne in pieces:
            q = portees[i]
            if borne:
                q = dict(q, **{c: [x for x in q[c] if (x['mesure'] >= borne[0]) == borne[1]] for c in ('notes', 'silences')})
            morceaux.append(_part_du_pupitre(q, divs, k))
        notes, silences = [], []
        for i, (ns, ss) in enumerate(morceaux):
            ailleurs = {x['mesure'] for m, (autres, _) in enumerate(morceaux) if m != i for x in autres}
            notes += ns
            silences += [x for x in ss if x['mesure'] not in ailleurs]
        notes.sort(key=lambda x: (x['t'], -x['pitch']))
        silences.sort(key=lambda x: x['t'])
        _une_voix(notes, silences)
        # entour : ce qui est écrit sur les portées d'origine, dont dépendent les paroles (construit)
        entour = sorted((x for i in dict.fromkeys(m[0] for m in pieces) for x in portees[i]['notes']), key=lambda x: x['t'])
        neuve = dict(portees[portee_seule(origines)], nom=sortie[n]['nom'], notes=notes, silences=silences, entour=entour)
        neuve.pop('accolade', None)
        nouvelles.append(neuve)
    for n, (e, origines) in enumerate(zip(sortie, sources)):
        if e.pop('rang', None) is not None:
            del e['tutti']
        elif e.get('tutti'):
            j, n0 = e['tutti']
            e['tutti'] = [place.get((j, origines[0][1]), place[j, 0]), n0]
        # paroles reprises d'une autre portée : du pupitre de cette portée qui en donne le plus (après une correction,
        # l'éditeur ne relit que ses notes à lui), à égalité celui de même rang
        nues = {x['t'] for x in nouvelles[n]['notes'] if not x['paroles']} if e['chante'] else set()
        choix = {c: k == r for s, k in origines if s['paroles_de'] is not None
                 for (i, r), c in place.items() if i == s['paroles_de'] and c != n}
        e['paroles_de'] = max(sorted(choix), default=None, key=lambda c: (len(
            nues & {x['t'] for x in nouvelles[c]['notes'] if x['paroles']}), choix[c]))
    lues = [None if m is None else {x[0] for x in m} for m in plan['morceaux']]
    for n, e in enumerate(sortie):
        avec = [c for c in range(len(sortie)) if c != n and lues[n] is not None and lues[c] == lues[n]]
        if avec:
            e['ecrits_avec'] = avec
        _retient(partition, e, nouvelles[n])
    alertes = [dict(a, portee=place.get((a['portee'], 0))) if a.get('portee') is not None else a
               for a in partition.get('alertes', [])]
    return dict(partition, portees=nouvelles, alertes=alertes), sortie


# --- instruments (portées non chantées, jouées au piano) -----------------------------

def _transposition(p, armure_choeur):
    """Demi-tons à ajouter aux notes écrites d'un instrument pour les entendre justes avec le chœur : ce que dit le
    MusicXML, sinon l'armure d'un instrument transpositeur comparée à celle du chœur. None si l'armure n'est pas celle du
    chœur sans qu'on sache pourquoi (« Ténors (en fa) », armure mal lue) : jouée, la portée sonnerait faux."""
    if p.get('transposition') is not None:
        return p['transposition']
    ecart = 0 if armure_choeur is None else p.get('armure', 0) - armure_choeur
    if ecart % 12 == 0:
        return 0
    return ECARTS.get(ecart) if TRANSPOSITEURS.search(p['nom'] + ' ' + p.get('instrument', '')) else None


def ecarts_instruments(partition, structure):
    """{portée non chantée: demi-tons à ajouter pour la jouer (_transposition), ou None si on ne peut pas la jouer}."""
    portees = partition['portees']
    armures = [portees[s['index']].get('armure', 0) for s in structure if s['chante']]
    choeur = max(sorted(set(armures)), key=armures.count) if armures else None
    return {s['index']: None if PERCUSSIONS.search(p['nom'] + ' ' + p.get('instrument', '')) else _transposition(p, choeur)
            for s in structure if not s['chante'] for p in [portees[s['index']]]}


def instruments(partition, structure):
    """Notes [{'t', 'dur', 'pitch'}] de toutes les portées non chantées, à jouer au piano (réduction, orgue, trompette…),
    reprises déroulées et notes liées réunies ; sans les percussions, les portées écrites dans un ton
    inexpliqué, ni celles que l'utilisateur fait taire (« piano » : False dans la structure)."""
    ecarts = ecarts_instruments(partition, structure)
    sons = {}  # (début, hauteur) -> durée : une note doublée par deux portées ne se joue qu'une fois
    for s in structure:
        ecart = ecarts.get(s['index'])
        if ecart is None or not s.get('piano', True):
            continue
        tenues = {}  # (fin, hauteur) -> début de la note que prolonge une liaison
        for n in sorted(partition['portees'][s['index']]['notes'], key=lambda n: n['t']):
            h = n['pitch'] + ecart
            t = tenues.pop((n['t'], h), n['t']) if n.get('liee') else n['t']
            fin = n['t'] + n['dur']
            tenues[fin, h] = t
            sons[t, h] = max(sons.get((t, h), 0), fin - t)
    return [{'t': t, 'dur': d, 'pitch': h} for (t, h), d in sorted(sons.items())]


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
            # levée, mesure coupée par une reprise : une mesure plus courte que le chiffrage commence plus loin (sinon
            # music21 la complète de silences et décale la suite) ; plus longue (triolet lu
            # sans son « 3 » sur un scan), elle ne reçoit pas de marge négative (music21 refuse alors d'écrire)
            if me['duree'] < F(4 * me['ts'][0], me['ts'][1]):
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

def _voix_liee(n):
    """Voix où chercher la suite d'une note liée. Sur une portée séparée (un seul pupitre), peu importe la voix : le
    lecteur la numérote autrement d'une mesure à l'autre quand l'autre pupitre se tait."""
    return None if 'voix_lue' in n else n['voix']


def _lie(x, ns, departs):
    """Liaisons de prolongation d'une note ou d'un accord music21 x (notes du modèle ns) : arrivée si la note est
    marquée « liee », départ si une note liée de même voix et même hauteur commence à sa fin."""
    from music21 import tie
    tetes = [x] if len(ns) == 1 else list(x.notes)
    for n in ns:
        arrivee = bool(n.get('liee'))
        depart = (_voix_liee(n), n['pitch'], n['t'] + n['dur']) in departs
        if not (arrivee or depart):
            continue
        typ = 'continue' if arrivee and depart else ('stop' if arrivee else 'start')
        for y in tetes:
            if y.pitch.midi == n['pitch']:
                y.tie = tie.Tie(typ)
                break


QUINTES = 'FCGDAEB'  # lettres dans l'ordre des quintes : la lettre k (à partir de fa = -1) vaut 7 k demi-tons
NATURELLES = (0, 2, 4, 5, 7, 9, 11)  # demi-tons de do, ré, mi, fa, sol, la, si


def orthographe(midi, armure=0, dia=None):
    """Lettre, altération et octave d'une hauteur. « dia » : degré lu sur la page (7 par octave, do0 = 0), gardé
    s'il va avec la hauteur ; sinon l'armure décide (la♯ en ré majeur, si♭ en fa majeur) : de trois quintes sous sa
    tonique majeure à huit au-dessus, donc avec la sensible du mineur (fa♯ en sol mineur)."""
    if dia is not None:
        octave, lettre = divmod(dia, 7)
        alt = midi - 12 * (octave + 1) - NATURELLES[lettre]
        if abs(alt) <= 2:
            return 'CDEFGAB'[lettre], alt, octave
    k = next(k for k in range(armure - 3, armure + 9) if (7 * k - midi) % 12 == 0)
    alt, rang = divmod(k + 1, 7)
    lettre = QUINTES[rang]
    return lettre, alt, (midi - alt - NATURELLES['CDEFGAB'.index(lettre)]) // 12 - 1


def _ecrit_paroles(x, paroles, deja):
    """Toutes les lignes de paroles d'une note music21 ; pas celles que la voix du dessus écrit déjà au même instant
    (« deja ») : `_ajoute` les reprend pour la voix qui n'en a pas. Renvoie ce que la note chante."""
    from music21 import note
    dites = {c: (v['texte'], v['syl']) for c, v in paroles.items()}
    if dites and dites != deja:
        x.lyrics = [note.Lyric(text=t, number=c, syllabic=syl) for c, (t, syl) in sorted(dites.items())]
    return dites


def _couches(voix):
    """Accords ((début, durée), notes) de chaque voix d'une mesure, dans l'ordre. Un accord qui en chevauche un autre
    de sa voix va dans une voix de plus, écrite après les autres : une voix MusicXML n'a qu'un accord à la fois."""
    couches, restes = [], []
    for ns in voix:
        groupes = defaultdict(list)
        for n in ns:
            groupes[(n['t'], n['dur'])].append(n)
        premiere = True
        a_placer = sorted(groupes.items(), key=lambda g: g[0])
        while a_placer:
            couche, suite, fin = [], [], None
            for g in a_placer:
                if fin is None or g[0][0] >= fin:
                    couche.append(g)
                    fin = g[0][0] + g[0][1]
                else:
                    suite.append(g)
            (couches if premiere else restes).append(couche)
            premiere, a_placer = False, suite
    return couches + restes


def musicxml_portees(partition, chemin):
    """Écrit les portées telles que lues (voix, accords, toutes les lignes de paroles) en MusicXML."""
    from music21 import chord as m21chord, clef, key, layout, meter, note, pitch, stream
    cles = {'G': clef.TrebleClef, 'G8b': clef.Treble8vbClef, 'F': clef.BassClef, 'C': clef.AltoClef}
    sc = stream.Score()
    mes = partition['mesures']

    def hauteur(n, armure):
        lettre, alt, octave = orthographe(n['pitch'], armure, n.get('dia'))
        return pitch.Pitch(step=lettre, accidental=alt or None, octave=octave)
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
        departs = {(_voix_liee(n), n['pitch'], n['t']) for n in po['notes'] if n.get('liee')}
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
            manque = F(4 * me['ts'][0], me['ts'][1]) - F(me['duree'])
            if manque < 0:
                # plus longue que son chiffrage : sa vraie longueur, en chiffrage caché, sinon music21 la coupe en deux
                temps = F(me['duree']) / 4
                m.insert(0, meter.TimeSignature(f'{temps.numerator}/{temps.denominator}'))
                m.timeSignature.style.hideObjectOnPrint = True
                prev_ts = None
            elif me['ts'] != prev_ts:
                m.insert(0, meter.TimeSignature(f"{me['ts'][0]}/{me['ts'][1]}"))
                if prev_ts is None and mi:  # retour au chiffrage en vigueur : déjà imprimé avant, sauf s'il change
                    m.timeSignature.style.hideObjectOnPrint = me['ts'] == mes[mi - 1]['ts']
                prev_ts = me['ts']
            if manque > 0:
                m.paddingLeft = float(manque)  # levée, mesure coupée : sinon music21 la complète de silences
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
            dites = {}  # instant -> paroles écrites par la voix la plus haute qui y attaque
            for vi, groupes in enumerate(_couches([par_voix[v] for v in sorted(par_voix, key=_vid)])):
                voix = stream.Voice(id=str(vi + 1))
                t = d0
                for (a, dur), ns in groupes:
                    if a > t:
                        voix.append(note.Rest(quarterLength=a - t))
                    hs = [hauteur(n, po.get('armure', 0)) for n in ns]
                    x = sans_becarre(m21chord.Chord(hs) if len(hs) > 1 else note.Note(hs[0]))
                    x.quarterLength = min(dur, d1 - a)
                    if len(par_voix) > 1:
                        x.stemDirection = 'down' if vi % 2 else 'up'
                    _lie(x, ns, departs)
                    # paroles décidées voix par voix : écrites sous chacune, même pareilles (_decidees n'en cherche pas)
                    ecrites = next((n['paroles'] for n in ns if n['paroles']), {})
                    fermee = not ecrites and any(n.get('fredonne') == 'm' and not n.get('liee') for n in ns)
                    if fermee:  # bouche fermée reconnue par la lecture : l'éditeur la montre, case cochée
                        ecrites = {1: {'texte': fredonne.MARQUE, 'syl': 'single'}}
                    ici = _ecrit_paroles(x, ecrites, None if fermee or any(n.get('propres') for n in ns) else dites.get(a))
                    if not any(n.get('liee') for n in ns):  # une syllabe sur une arrivée de liaison ne se relit pas
                        dites.setdefault(a, ici)
                    voix.append(x)
                    t = a + x.quarterLength
                if t < d1:
                    voix.append(note.Rest(quarterLength=d1 - t))
                m.insert(0, voix)
            part.append(m)
        sc.insert(0, part)
    sc.write('musicxml', fp=str(chemin))
