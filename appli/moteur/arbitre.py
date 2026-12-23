"""Arbitre entre plusieurs lecteurs d'images (Audiveris, homr) d'une même page : les portées des lectures sont
appariées, chaque portée lue est notée sans connaître la bonne réponse, et on garde, portée par portée, la plus
cohérente.

Indices d'incohérence d'une portée lue (0 = rien à redire) :
- portées : la lecture a moins de portées non vides que la meilleure lecture de la page ; homr en fusionne parfois
  plusieurs en une seule (toutes les notes sur une portée, rien sur les autres) ;
- mesures : part des mesures de la portée dont la durée ne colle pas au chiffrage (alertes de lecture) ;
- tessiture : notes hors de ce qu'une voix ou un piano joue raisonnablement ;
- déséquilibre : bien plus de notes que les autres portées de la lecture (fusion) ;
- armure : différente de celle des autres portées de la lecture ;
- vide : aucune note.

Poids réglés sur le banc de faux scans (essais/regle_arbitre.py) ; Audiveris, nommé le premier, garde la page sauf
écart net (« marge »). Compter les portées sur l'image n'a rien apporté de
plus que comparer les lecteurs entre eux, et donner la préférence à homr sur les scans à petite résolution pas
assez pour être sûr que ce n'est pas du hasard.
"""
from fractions import Fraction as F

import numpy as np

# réglés sur le réglage seul : faux scans (essais/regle_fusion.py, fusion réelle) puis vrais scans (rejoue_arbitre.py) ;
# « marge » à 0 gagne sur les faux scans mais fait perdre les vrais (homr prend des pages qu'Audiveris lisait mieux)
POIDS = {'portees': 4.0, 'mesures': 2.0, 'tessiture': 2.0, 'desequilibre': 0.5, 'armure': 1.0, 'vide': 10.0,
         'marge': 0.1}
# avec un troisième lecteur (lecture.HOMR2), réglés de même
POIDS_3 = dict(POIDS, mesures=4.0, tessiture=0.0)
# avec le code principal de homr (modèle 617, lecture.HOMR_617) : la marge passe à homr, nommé en second, qui garde la
# page sauf écart net. Faux scans du réglage (essais/banc_homr_seul.py --lecteurs=audiveris,homr617p) : marge 0,1
# 91,30 %, -0,1 92,56 %, -0,3 à -2 92,99 % ; vrais scans du réglage, hauteurs contre la partition 75,4 -> 77,3 %
# (chantier 07r)
POIDS_617 = dict(POIDS, marge=-1.0)

def _poids_essai():
    """Bancs seulement : CHORUS_POIDS_ARBITRE=« nom:valeur,... » remplace des poids de POIDS, POIDS_3 et POIDS_617 (les bancs
    qui lisent en plusieurs processus ne peuvent pas les changer autrement)."""
    import os
    for x in filter(None, os.environ.get('CHORUS_POIDS_ARBITRE', '').split(',')):
        k, v = x.split(':')
        POIDS[k] = POIDS_3[k] = POIDS_617[k] = float(v)


_poids_essai()


def _notes(portee):
    return [n for n in portee['notes'] if n.get('passage', 1) == 1]


def non_vides(modele):
    return sum(1 for p in modele['portees'] if _notes(p))


def indices_portee(modele, j, attendues):
    """Indices d'incohérence de la portée j d'une lecture ; « attendues » = portées non vides de la meilleure
    lecture de la page."""
    notes = [_notes(p) for p in modele['portees']]
    lues = [len(x) for x in notes if x]
    mine = notes[j]
    nmes = max(1, len(modele['mesures']))
    alertes = sum(1 for a in modele.get('alertes', []) if a.get('portee') == j and 'mesure' in a.get('texte', ''))
    armures = [p['armure'] for p, x in zip(modele['portees'], notes) if x]
    majorite = max(set(armures), key=armures.count) if armures else None
    med = float(np.median(lues)) if lues else 1.0
    return {
        'portees': abs(len(lues) - attendues) / max(1, attendues) if attendues else 0.0,
        'mesures': alertes / nmes,
        'tessiture': sum(1 for n in mine if n['pitch'] < 33 or n['pitch'] > 88) / max(1, len(mine)),
        'desequilibre': max(0.0, len(mine) / max(1.0, med) - 2),
        'armure': float(modele['portees'][j]['armure'] != majorite),
        'vide': 0.0 if mine else 1.0,
    }


def defaut(ind, poids=POIDS):
    """Note d'incohérence : plus elle est basse, plus la lecture est crédible."""
    return sum(poids[k] * v for k, v in ind.items())


def aligne(ref, lu):
    """Alignement global de deux suites de hauteurs (coût 1 par note manquante, ajoutée ou différente). Renvoie, pour
    chaque note de ref, l'indice de la note de lu de même hauteur associée, ou None."""
    n, m = len(ref), len(lu)
    D = np.zeros((n + 1, m + 1), np.int32)
    D[:, 0] = np.arange(n + 1)
    D[0, :] = np.arange(m + 1)
    rp, lp = np.array(ref, dtype=np.int32), np.array(lu, dtype=np.int32)
    k = np.arange(m + 1)
    for i in range(1, n + 1):
        row = np.empty(m + 1, np.int32)
        row[0] = i
        row[1:] = np.minimum(D[i - 1, :-1] + (lp != rp[i - 1]), D[i - 1, 1:] + 1)
        # note lue en trop : D[i, j] = min sur k ≤ j de row[k] + (j - k)
        D[i] = np.minimum.accumulate(row - k) + k
    out = [None] * n
    i, j = n, m
    while i > 0 and j > 0:
        if D[i, j] == D[i - 1, j - 1] + (lp[j - 1] != rp[i - 1]):
            if lp[j - 1] == rp[i - 1]:
                out[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif D[i, j] == D[i - 1, j] + 1:
            i -= 1
        else:
            j -= 1
    return out


def _hauteurs(portee):
    return [n['pitch'] for n in sorted(_notes(portee), key=lambda n: (F(n['t']), n['pitch']))]


def apparie(a, b):
    """Couples (i, j) de portées de a et de b qui lisent la même musique, dans le même ordre de haut en bas (les deux
    lecteurs voient les portées dans le même ordre) : on garde l'appariement qui respecte cet ordre et accorde le
    plus de notes ; une portée sans partenaire reste seule (i ou j vaut None)."""
    ha, hb = [_hauteurs(p) for p in a['portees']], [_hauteurs(p) for p in b['portees']]
    sim = np.zeros((len(ha), len(hb)))
    for i, x in enumerate(ha):
        for j, y in enumerate(hb):
            if x and y:
                s = sum(v is not None for v in aligne(x, y)) / max(len(x), len(y))
                sim[i, j] = s if s >= 0.3 else 0.0
    # programmation dynamique : meilleur total de ressemblance sans croisement
    S = np.zeros((len(ha) + 1, len(hb) + 1))
    for i in range(1, len(ha) + 1):
        for j in range(1, len(hb) + 1):
            S[i, j] = max(S[i - 1, j], S[i, j - 1], S[i - 1, j - 1] + sim[i - 1, j - 1])
    out, i, j = [], len(ha), len(hb)
    while i > 0 and j > 0:
        if sim[i - 1, j - 1] > 0 and S[i, j] == S[i - 1, j - 1] + sim[i - 1, j - 1]:
            out.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif S[i, j] == S[i - 1, j]:
            i -= 1
        else:
            j -= 1
    out.reverse()
    pris_a, pris_b = {x for x, _ in out}, {y for _, y in out}
    out += [(i, None) for i in range(len(ha)) if i not in pris_a and ha[i]]
    out += [(None, j) for j in range(len(hb)) if j not in pris_b and hb[j]]
    return out


def accorde_octaves(lectures):
    """Clé octaviée (sol avec un 8 dessous, des ténors) vue par un lecteur et pas par l'autre : homr la lit souvent
    comme une clé de sol simple, et toute la portée sort une octave trop haut. Une portée en clé simple qui ne
    s'accorde à une portée de l'autre lecteur en clé octaviée qu'une octave plus bas est descendue d'une octave."""
    out = {k: dict(m, portees=list(m['portees'])) for k, m in lectures.items()}
    for k, m in out.items():
        for j, p in enumerate(m['portees']):
            y = _hauteurs(p)
            if not y or p['cle'].endswith('8b'):
                continue
            meilleur = (0.0, 0.0)
            for k2, m2 in lectures.items():
                for q in m2['portees']:
                    x = _hauteurs(q)
                    if k2 == k or not x or q['cle'] != p['cle'] + '8b':
                        continue
                    lien = lambda d: sum(v is not None for v in aligne(x, [h + d for h in y])) / max(len(x), len(y))  # noqa: E731
                    meilleur = max(meilleur, (lien(-12), lien(0)))
            if meilleur[0] >= 0.5 and meilleur[0] > 2 * meilleur[1]:
                m['portees'][j] = dict(p, cle=p['cle'] + '8b', notes=[dict(n, pitch=n['pitch'] - 12) for n in p['notes']])
    return out


def _recale(portee, src, dst):
    """Portée de la lecture src posée sur la grille de mesures de dst (même nombre de mesures, associées dans
    l'ordre) : chaque note garde sa place dans sa mesure ; ce qui déborde de la mesure de dst est coupé."""
    vers = dict(zip((m['n'] for m in src['mesures']), dst['mesures']))
    dsrc = {m['n']: F(m['debut']) for m in src['mesures']}
    out = dict(portee)
    for cle in ('notes', 'silences'):
        lst = []
        for n in portee.get(cle, []):
            if n['mesure'] not in vers:
                continue
            md = vers[n['mesure']]
            d0, long = F(md['debut']), F(md['duree'])
            t = F(n['t']) - dsrc[n['mesure']]
            if t >= long:
                continue
            lst.append(dict(n, t=d0 + t, dur=min(F(n['dur']), long - t), mesure=md['n']))
        out[cle] = lst
    return out


def fusionne(lectures, poids=POIDS):
    """lectures : {nom: modèle} d'une même page. Renvoie (modèle retenu, journal).

    La lecture de base est celle dont les portées sont, au total, les plus crédibles. Si une autre lecture a le même
    nombre de mesures, chaque portée de la base est remplacée par sa partenaire quand celle-ci est plus crédible
    (recalée sur les mesures de la base) ; sinon on garde la base entière."""
    lectures = {k: m for k, m in lectures.items() if m and non_vides(m)}
    if not lectures:
        return None, {'choix': None}
    lectures = accorde_octaves(lectures)
    attendues = max(non_vides(m) for m in lectures.values())
    notes = {k: [defaut(indices_portee(m, j, attendues), poids) if _notes(p) else None
                 for j, p in enumerate(m['portees'])] for k, m in lectures.items()}
    total = {k: sum(x for x in v if x is not None) / max(1, sum(x is not None for x in v))
             + poids['portees'] * abs(non_vides(lectures[k]) - attendues) / attendues for k, v in notes.items()}
    # le premier lecteur nommé (Audiveris) garde la page sauf écart net
    premier = next(iter(lectures))
    total[premier] -= poids.get('marge', 0)
    base = min(total, key=total.get)
    journal = {'base': base, 'notes': total, 'remplacees': []}
    m = lectures[base]
    portees = list(m['portees'])
    # par portée de la base : la note du meilleur remplaçant retenu jusqu'ici (avec trois lecteurs, un remplaçant
    # ne doit pas en évincer un meilleur) et l'entrée du journal qui va avec
    meilleure = {i: notes[base][i] for i in range(len(portees))}
    choix = {}
    for k, autre in lectures.items():
        if k == base or len(autre['mesures']) != len(m['mesures']):
            continue
        for i, j in apparie(m, autre):
            if i is None or j is None:
                continue
            if notes[k][j] is not None and (meilleure[i] is None or notes[k][j] < meilleure[i]):
                portees[i] = _recale(autre['portees'][j], autre, m)
                meilleure[i] = notes[k][j]
                choix[i] = (i, k, j)
    journal['remplacees'] = [choix[i] for i in sorted(choix)]
    m = dict(m, portees=portees)
    m, journal['mesures'] = durees_par_mesure(m, base, lectures)
    m, descendues = descend_octaves(m)
    journal['octaves'] = descendues
    return m, journal


def descend_octaves(modele, ecart=3, basse=10):
    """Clé de sol octaviée qu'aucun lecteur n'a vue (le 8 sous la clé des ténors) : la portée sort une octave trop
    haut, au-dessus de la portée qui la précède. Une portée en clé de sol simple (pas la première) qui sonne plus de
    « ecart » demi-tons plus haut que la portée au-dessus d'elle, et qui, descendue d'une octave, se range entre ses
    voisines (pas plus de « basse » demi-tons au-dessus de la portée du dessous) est descendue d'une octave.
    Plusieurs portées octaviées de suite (ténors 1 et 2) descendent ensemble : la suite part d'une portée trop haute
    pour celle du dessus et s'allonge des portées en clé de sol suivantes qui sont trop hautes pour la précédente
    descendue (même critère) ; c'est la dernière de la suite qui doit se ranger au-dessus de la portée du dessous, et
    une suite de plusieurs portées doit en avoir une sous elle (en bas de page, deux portées aiguës en clé de sol sont
    plutôt un accompagnement : piano en deux clés de sol, instruments). Une portée seule est une suite d'une portée.
    Deux portées qui ne jouent jamais dans le même système (piano des premiers systèmes, puis chœur) ne sont pas l'une
    au-dessus de l'autre : elles ne se comparent pas.
    Médianes des hauteurs ; seuils réglés sur le banc de faux scans du réglage (essais/banc_scans.json)."""
    meds = [(j, float(np.median([n['pitch'] for n in _notes(p)]))) for j, p in enumerate(modele['portees'])
            if _notes(p)]

    sys_de = {m['n']: m.get('sys') for m in modele.get('mesures', [])}
    systemes = [{sys_de.get(n.get('mesure')) for n in _notes(modele['portees'][j])} for j, _ in meds]

    def ensemble(r):
        """La portée r joue dans un même système que celle qui la précède."""
        return bool(systemes[r] & systemes[r - 1])

    def trop_haute(r, dessus):
        return ensemble(r) and modele['portees'][meds[r][0]]['cle'] == 'G' and dessus + ecart < meds[r][1] <= dessus + 12

    portees, descendues = list(modele['portees']), []
    r = 1
    while r < len(meds):
        if not trop_haute(r, meds[r - 1][1]):
            r += 1
            continue
        fin = r
        while fin + 1 < len(meds) and trop_haute(fin + 1, meds[fin][1] - 12):
            fin += 1
        dessous = meds[fin + 1][1] if fin + 1 < len(meds) and ensemble(fin + 1) else None
        if (dessous is None and fin == r) or (dessous is not None and dessous <= meds[fin][1] - 12 <= dessous + basse):
            for j, _ in meds[r:fin + 1]:
                p = modele['portees'][j]
                portees[j] = dict(p, cle='G8b', notes=[dict(n, pitch=n['pitch'] - 12) for n in p['notes']])
                descendues.append(j)
        r = fin + 1
    return (dict(modele, portees=portees) if descendues else modele), descendues


# --- durées, mesure par mesure (chantier L) ----------------------------------------------------------------------
# Un lecteur lit parfois bien les hauteurs mais mal les durées d'une mesure (noires lues blanches, croches perdues,
# un scan du réglage). Quand la mesure d'une portée retenue ne remplit pas son chiffrage alors que la même mesure chez
# un autre lecteur le remplit exactement, avec les mêmes hauteurs, la mesure est prise chez l'autre lecteur. Quand
# les deux la remplissent, on prend celle de l'autre si elle a toutes les notes de la retenue, dans l'ordre, et
# d'autres en plus (Audiveris perd des notes : « ré do♯ si » lu « ré do♯ » en blanches). Faux scans, réglage : notes
# justes en hauteur et en durée 84,2 -> 84,7 % (mesure mal remplie seule) -> 85,8 % (avec les notes en plus).
PLUS_DE_NOTES = True
HORS_TESSITURE = True  # garde-fous du chantier R, voir durees_par_mesure
MEMES_VOIX = True
ACCORD_MESURE = 0.8  # part des notes de la mesure retenue retrouvées, même hauteur dans le même ordre, chez l'autre


def _theorique(me):
    return F(4 * me['ts'][0], me['ts'][1]) if me.get('ts') else F(me['duree'])


def _contenu(portee, n):
    return ([x for x in portee['notes'] if x['mesure'] == n], [x for x in portee.get('silences', []) if x['mesure'] == n])


def remplit(notes, silences, theor):
    """Chaque voix de la mesure (notes et silences) fait exactement « theor » temps, accords comptés une fois."""
    par_voix = {}
    vus = set()
    for x in notes + silences:
        k = (x['voix'], F(x['t']))
        if k in vus:
            continue
        vus.add(k)
        par_voix[x['voix']] = par_voix.get(x['voix'], F(0)) + F(x['dur'])
    return bool(par_voix) and all(v == theor for v in par_voix.values())


def durees_par_mesure(m, base, lectures, incompletes=True, plus=None):
    """Mesures de m (lecture retenue, base « base ») dont une portée ne remplit pas le chiffrage, prises chez un
    autre lecteur qui les remplit avec les mêmes hauteurs. Renvoie (modèle, [(portée, rang de mesure, lecteur)]).
    incompletes, plus : chacune des deux moitiés de la règle (plus = PLUS_DE_NOTES par défaut), pour les bancs."""
    plus = PLUS_DE_NOTES if plus is None else plus
    portees, journal = list(m['portees']), []
    for k, autre in lectures.items():
        if k == base or len(autre['mesures']) != len(m['mesures']):
            continue
        for i, j in apparie(m, autre):
            if i is None or j is None:
                continue
            p, q = portees[i], _recale(autre['portees'][j], autre, m)
            tess = [x['pitch'] for x in _notes(p)]
            if not tess:
                continue
            bas, haut = min(tess), max(tess)
            for r, me in enumerate(m['mesures']):
                if any(x[0] == i and x[1] == r for x in journal):
                    continue
                theor = _theorique(me)
                notes, sil = _contenu(p, me['n'])
                n2, s2 = _contenu(q, me['n'])
                if not notes or not n2 or not remplit(n2, s2, theor):
                    continue
                h1 = [x['pitch'] for x in sorted(notes, key=lambda x: (F(x['t']), x['pitch']))]
                h2 = [x['pitch'] for x in sorted(n2, key=lambda x: (F(x['t']), x['pitch']))]
                lien = aligne(h1, h2)
                communes = sum(v is not None for v in lien)
                # garde-fou (chantier R) : une note de l'autre lecteur sans partenaire chez la retenue doit rester dans
                # la tessiture de la portée retenue sur la page ; sinon il a pris des notes d'une autre portée ou
                # entrelacé deux voix
                if HORS_TESSITURE and any(h < bas or h > haut for t, h in enumerate(h2) if t not in set(lien)):
                    continue
                # second garde-fou : pas plus de voix que la mesure retenue (deux voix greffées dans une portée lue en
                # accords d'une seule voix coupent ensuite les lignes chantées au milieu, lignes.py)
                if MEMES_VOIX and len({x['voix'] for x in n2}) > len({x['voix'] for x in notes}):
                    continue
                if remplit(notes, sil, theor):
                    # les deux remplissent : l'autre seulement s'il lit les mêmes notes et d'autres en plus
                    if not (plus and communes == len(h1) and len(h2) > len(h1)):
                        continue
                elif not incompletes or communes < ACCORD_MESURE * len(h1):
                    continue
                p = dict(p, notes=[x for x in p['notes'] if x['mesure'] != me['n']] + n2,
                         silences=[x for x in p.get('silences', []) if x['mesure'] != me['n']] + s2)
                journal.append((i, r, k))
            portees[i] = p
    return dict(m, portees=portees), sorted(journal)

