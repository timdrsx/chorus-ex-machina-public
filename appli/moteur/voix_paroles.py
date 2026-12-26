"""À quelle voix va chaque texte d'un PDF numérique, quand une ligne de paroles ne vaut pas pour toute sa portée.

D'ordinaire, une ligne de paroles va à la portée qu'elle suit, toutes voix confondues (vectoriel._paroles). Ce n'est plus
vrai d'un chœur serré (S/A, T/B) dont les voix n'ont pas le même rythme :
- une étiquette désigne les pupitres d'un texte, où qu'il soit écrit : « T.{ How he », « ATB.{ Sing », « S: », « A&T: ».
  Elle vaut jusqu'à la fin de son texte ; les autres pupitres chantent le reste (nomme) ;
- sans étiquette, le texte écrit sous les basses, à leur rythme, n'est pas celui des ténors qui chantent au rythme du
  texte des femmes (par_le_rythme).
Une note dont les paroles sont ainsi décidées porte « propres » : lignes.py ne lui cherche plus de syllabe ailleurs.
"""
import re
from collections import Counter, defaultdict

from . import etiquettes, fredonne, texte_pdf

LETTRES = {'S/A': 'SA', 'T/B': 'TB', 'Soprano': 'S', 'Alto': 'A', 'Ténor': 'T', 'Basse': 'B'}
FIT_MIN = 0.9  # part commune d'un rythme et d'un texte à partir de laquelle ils vont ensemble
PEU = 0.2  # part des attaques qui ont une syllabe : en dessous, la portée n'a pas ses propres paroles
FIT_ECART = 0.1  # ce qu'un autre texte doit gagner sur celui de la portée


def lettres(texte):
    """Pupitres (parmi « SATB ») que désigne une étiquette, '' si elle n'en désigne aucun."""
    t = re.sub(r'[\s.:{]+$', '', texte)
    if '&' in t:
        qui = [lettres(x) for x in t.split('&')]
        return ''.join(x for x in 'SATB' if any(x in q for q in qui)) if all(qui) else ''
    if re.fullmatch(r'[SATB](\W*[SATB])*', t):
        return ''.join(x for x in 'SATB' if x in t)
    if re.fullmatch(r'(?i)tous|tutti|ch(œ|oe)urs?', t):
        return 'SATB'
    return LETTRES.get(re.sub(r' \d$', '', etiquettes.pupitre(t) or ''), '')


def pupitres(noms, cles):
    """Pupitres de chaque portée d'un système, du haut vers le bas ; '' pour une portée qui n'est pas du chœur. Sans aucun
    nom, un chœur sur deux portées (sol, fa) ou quatre (S, A, T, B)."""
    out = [LETTRES.get(re.sub(r' \d$', '', etiquettes.pupitre(n) or ''), '') for n in noms]
    if any(out):
        return out
    if len(out) == 2 and cles[0].startswith('G') and cles[1].startswith('F'):
        return ['SA', 'TB']
    if len(out) == 4 and cles[0].startswith('G') and cles[1].startswith('G') and cles[3].startswith('F'):
        return list('SATB')
    return out


def _brut(s):
    return s['police'], round(s['taille'])


class Morceau:
    """Suite de syllabes d'une même ligne qui valent pour les mêmes voix (qui = '' : celles de sa zone que rien d'autre ne
    désigne). zone : rang de la portée qu'elle suit (-1 : au-dessus de la première)."""

    def __init__(self, zone, y, qui=''):
        self.zone, self.y, self.qui, self.syl = zone, y, qui, []
        self.mode, self.verset, self.evts = None, 1, []
        self.points = False  # finit par « ... »
        self.fin = None  # abscisse où ses voix reprennent le texte commun (_rend_le_reste)

    @property
    def x0(self):
        return self.syl[0]['x0']

    @property
    def x1(self):
        return 2 * self.syl[-1]['x'] - self.syl[-1]['x0']


def morceaux(zone, syllabes, principal):
    """Découpe les syllabes d'une zone, étiquettes comprises. Un changement de police (italiques d'une seule voix) coupe
    aussi une ligne sans étiquette."""
    lignes = []
    for s in sorted(syllabes, key=lambda s: s['y']):
        # une ligne poussée à la main n'est pas droite : ses mots se suivent de proche en proche
        if lignes and (s['y'] - lignes[-1][0] < 0.35 * s['taille'] or s['y'] - lignes[-1][0] < 0.6 * s['taille']
                       and s['y'] - lignes[-1][1][-1]['y'] < 0.2 * s['taille']):
            lignes[-1][1].append(s)
        else:
            lignes.append((s['y'], [s]))
    out = []
    for y, ligne in lignes:
        m = Morceau(zone, y)
        for s in sorted(ligne, key=lambda s: s['x']):
            if texte_pdf.ETIQUETTE.match(s['t']):
                out.append(m)
                m = Morceau(zone, y, lettres(s['t']))
                continue
            if m.syl and not m.qui and (_brut(m.syl[-1]) == principal) != (_brut(s) == principal):
                out.append(m)
                m = Morceau(zone, y)
            m.syl.append(s)
            m.points = bool(s.get('points'))  # « B: ne méprisez pas ... » : la suite est celle des autres
        out.append(m)
    out = _recolle([m for m in out if m.syl])
    # couplets superposés : l'étiquette n'est souvent écrite que devant le premier
    for m in out:
        if not m.qui:
            haut = next((h for h in out if h.qui and h.zone == zone and abs(h.x0 - m.x0) < 1.5 * m.syl[0]['taille']
                         and 0.8 < (m.y - h.y) / m.syl[0]['taille'] < 1.7 and _brut(h.syl[0]) == _brut(m.syl[0])), None)
            if haut:
                m.qui = haut.qui
    return out


def _recolle(ms):
    """Texte nommé dont la fin de ligne est un peu décalée en hauteur (paroles poussées à la main pour éviter une note) : un
    bout de ligne sans étiquette qui le prolonge, à moins d'une demi-ligne près, en est la suite."""
    for m in [m for m in ms if m.qui]:
        while m.syl[-1]['lie']:
            fin, t = m.syl[-1], m.syl[-1]['taille']
            suite = min((o for o in ms if o is not m and not o.qui and o.syl and -0.2 * t < o.x0 - m.x1 < 8 * t
                         and abs(o.syl[0]['y'] - fin['y']) < 0.5 * t and _brut(o.syl[0]) == _brut(fin)),
                        key=lambda o: o.x0, default=None)
            if suite is None:
                break
            m.syl += suite.syl
            suite.syl = []
    return [m for m in ms if m.syl]


def _mode(m):
    """Fredonnement ou vocalise que porte tout le morceau (« Hum », « (hum) », « Ah »), sinon None."""
    if m.syl[-1]['lie']:
        return None
    texte = ' '.join(s['t'] for s in m.syl)
    return fredonne.mode_texte(texte) or (fredonne.vocalise(texte) if len(m.syl) == 1 else None)


def voix_de(notes, silences, qui):
    """{id de note : pupitres qui la chantent} pour une portée de pupitres « qui ». Dans une mesure à une seule voix, sans
    silence de l'autre, la note est aux deux."""
    if len(qui) != 2:
        return {id(n): qui for n in notes}
    sens = defaultdict(set)
    for x in notes + [s for s in silences if not s.get('_partage')]:
        sens[x['mesure']].add(x['sens'])
    return {id(n): qui if len(sens[n['mesure']]) < 2 else qui[n['sens'] < 0] for n in notes}


def accord(attaques, syllabes):
    """Part commune des attaques d'une voix et des instants d'un texte (1 : une syllabe par attaque)."""
    return len(attaques & syllabes) / max(len(attaques), len(syllabes), 1)


def _attaques(notes):
    return {n['t'] for n in notes if not n.get('liee')}


def nomme(zones, portees, mrec, principal, etat, pose, sp):
    """Paroles d'un système où des étiquettes nomment les pupitres. Faux (rien n'est fait) si aucune ne vaut ici.

    zones : {zone: syllabes, étiquettes comprises}. portees : par portée {'qui', 'notes', 'silences', 'lie'} (lie : couplet
    -> le système d'avant finit au milieu d'un mot). etat : ce qui passe d'un système au suivant. pose(syllabes, notes,
    prec) -> [(instant, abscisse, paroles)]."""
    ms = [m for z in sorted(zones) for m in morceaux(z, zones[z], principal)]
    ms = [m for m in ms if m.zone >= 0 or m.qui]
    presents = ''.join(p['qui'] for p in portees)
    forme = [p['qui'] for p in portees]
    # l'étiquette n'est pas répétée au système suivant : le texte continue dans la même police, qui n'est pas celle des
    # paroles (« T.{ How he » | « came from » en italique), ou le fredonnement (« Hum___ » | « (hum) »)
    if etat.get('forme') == forme:
        for avant in etat.get('suite', []):
            for m in ms:
                if not m.qui and m.zone == avant['zone'] and _brut(m.syl[0]) == avant['brut'] != principal and (
                        _mode(m) == avant['mode'] and m.x0 < mrec[0]['x'][1]):
                    m.qui = avant['qui']
    if not any(set(m.qui) & set(presents) for m in ms):
        return False
    fin = mrec[-1]['x'][1]
    voix = [voix_de(p['notes'], p['silences'], p['qui']) for p in portees]
    ms = _rend_le_reste(ms, portees, voix, pose)

    def fin_mesure(x):
        return next((r['x'][1] for r in mrec if x <= r['x'][1]), fin)
    bornes = {}  # étendue où un morceau nommé tient ses voix
    for m in ms:
        if not m.qui:
            continue
        m.mode = _mode(m)
        suivants = [o.x0 for o in ms if o is not m and o.x0 > m.x1 and (
            set(o.qui) & set(m.qui) or not o.qui and o.zone == m.zone and not m.mode)]
        if m.fin is not None:
            suivants.append(m.fin - 0.5 * sp)
        bornes[id(m)] = (m.x0 - 2 * sp, min([fin if m.mode else fin_mesure(m.syl[-1]['x'])] + [x - 0.1 for x in suivants]))

    def tenue(lettre, x):
        """Morceaux nommés que chante ce pupitre à cette abscisse."""
        return [m for m in ms if lettre in m.qui and bornes[id(m)][0] <= x <= bornes[id(m)][1]]

    def ensemble(a, b):
        return a.zone == b.zone and (bool(set(a.qui) & set(b.qui)) if a.qui and b.qui else a.qui == b.qui)
    for m in ms:
        m.verset = 1 + sum(ensemble(m, h) and h.y < m.y - 1 and max(h.x0, m.x0) < min(h.x1, m.x1) - 1 for h in ms)
    lie = {}
    for m in sorted(ms, key=lambda m: m.x0):
        if m.mode:
            continue
        if m.qui:
            notes = [n for p, v in zip(portees, voix) for n in p['notes'] if set(v[id(n)]) & set(m.qui)]
        else:
            # la portée qui précède le texte, et, dans les mesures où elle se tait, celle qui le suit
            notes = [n for n in portees[m.zone]['notes'] if not all(tenue(c, n['_x']) for c in voix[m.zone][id(n)])]
            chante = {n['mesure'] for n in portees[m.zone]['notes']}
            if m.zone + 1 < len(portees):
                notes += [n for n in portees[m.zone + 1]['notes'] if n['mesure'] not in chante and portees[m.zone + 1]['qui']]
        avant = max((o for o in ms if o is not m and o.verset == m.verset and o.x1 <= m.x0 and o.zone == m.zone
                     and (not o.qui or not m.qui or ensemble(o, m))), key=lambda o: o.x1, default=None)
        if avant is not None:
            prec = avant.syl[-1]['lie']
        else:
            prec = etat.get('lie', {}).get((m.qui, m.verset)) if m.qui else None
            if prec is None:
                prec = portees[max(m.zone, 0)]['lie'].get(m.verset - 1, False)
        m.evts = pose(m.syl, notes, prec)
        lie[m.qui, m.verset] = m.syl[-1]['lie']
    for k, p in enumerate(portees):
        if p['qui']:
            _donne(k, portees, voix, ms, tenue)
        p['lie'].clear()
        p['lie'].update({v - 1: x for (qui, v), x in lie.items() if not qui
                         and any(m.zone == k and not m.qui and m.verset == v for m in ms)})
    derniere = mrec[-1]['x'][0]
    etat.update(forme=forme, lie=lie, suite=[
        {'zone': m.zone, 'qui': m.qui, 'mode': m.mode, 'brut': _brut(m.syl[0])} for m in ms
        if m.qui and bornes[id(m)][1] >= fin - 1 and (m.mode or m.x1 > derniere)])
    return True


def _rend_le_reste(ms, portees, voix, pose):
    """Un texte nommé fini, ses voix reprennent le texte commun sans que rien ne le dise (« A&T: Gloria, », puis « et
    in excelsis » pour tous) : le morceau est coupé là où elles chantent, au même rythme, la suite du texte commun. La fin de sa
    ligne (un autre couplet, une autre phrase) redevient alors un texte commun."""
    out = []
    for m in ms:
        out.append(m)
        if not m.qui:
            continue
        communs = [o for o in ms if not o.qui and m.zone - m.points <= o.zone <= m.zone + 1 and o.zone >= 0]
        dits = sorted({(x, t, ly['syl'] in ('begin', 'single')) for o in communs
                       for t, x, ly in pose(o.syl, portees[o.zone]['notes'], False)})
        miennes = [{n['t']: n['_x'] for n in p['notes'] if c in v[id(n)] and not n.get('liee')}
                   for p, v in zip(portees, voix) for c in p['qui'] if c in m.qui]
        miennes = [a for a in miennes if a]
        mode = _mode(m)
        for i, s in enumerate(m.syl):
            if s['lie']:  # au milieu d'un mot
                continue
            suite = m.syl[i + 1]['x0'] if i + 1 < len(m.syl) else 1e9
            mini = 3 if mode else 1 if s['t'][-1] in ',;:.!?' else 2  # « A&T: Glo-ri-a tu-a, » et « Ho- » pour tous
            debut = next((x for x, t, neuf in dits if neuf and 2 * s['x'] - s['x0'] < x < suite and miennes and all(
                _reprend({u for u, y in a.items() if t <= u and y < suite}, {u for y, u, _ in dits if t <= u and y < suite}, mini)
                for a in miennes)), None)
            if debut is not None:
                reste = Morceau(m.zone, m.y)
                reste.syl, m.syl = m.syl[i + 1:], m.syl[:i + 1]
                m.fin = debut
                if reste.syl:
                    out.append(reste)
                break
    return out


def _reprend(attaques, textes, mini):
    """Ces attaques (mini au moins) sont-elles celles du texte commun ? (« Chantons » n'a pas toujours son trait d'union : une
    syllabe peut manquer ; un fredonnement, trois attaques au moins, ne s'arrête que si toutes y sont.)"""
    return len(attaques) >= mini and accord(attaques, textes) >= (FIT_MIN if mini == 3 else 0.7)


def _pose_sur(notes, evts):
    """Écrit sur les notes les syllabes de leur instant ; une note liée à la précédente n'en prend pas si une autre attaque."""
    au = defaultdict(dict)
    for t, _x, verset, ly in evts:
        au[t].setdefault(verset, ly)
    attaquent = _attaques(notes)
    for n in notes:
        if n['t'] in au and not (n.get('liee') and n['t'] in attaquent):
            n['paroles'].update(au[n['t']])


def _donne(k, portees, voix, ms, tenue):
    """Paroles des pupitres de la portée k, mesure par mesure."""
    p = portees[k]
    ecrit = {e[0] for m in ms if not m.qui and m.zone == k for e in m.evts}
    rare = len(ecrit) < PEU * len(_attaques(p['notes']))  # trois mots perdus sous la portée ne sont pas ses paroles
    zone = {z: [(t, x, m.verset, ly) for m in ms if not m.qui and m.zone == z for t, x, ly in m.evts] for z in (k - 1, k)}
    par_mesure = defaultdict(list)
    for n in p['notes']:
        par_mesure[n['mesure']].append(n)
    for ns in par_mesure.values():
        t0, t1 = min(n['t'] for n in ns), max(n['t'] for n in ns)
        restes = []  # pupitres sans aucun texte dans la mesure
        for c in p['qui']:
            miennes = [n for n in ns if c in voix[k][id(n)] and not n.get('propres')]
            if not miennes:
                continue
            libres = []
            for n in miennes:
                nommes = tenue(c, n['_x'])
                if not nommes:
                    libres.append(n)
                    continue
                n['propres'] = True
                mode = next((m.mode for m in nommes if m.mode), None)
                if mode:
                    n['fredonne'] = mode
            _pose_sur([n for n in miennes if n.get('propres') and not n.get('fredonne')],
                      [(t, x, m.verset, ly) for m in ms if c in m.qui for t, x, ly in m.evts])
            if not libres:
                continue
            textes = {z: [e for e in zone[z] if t0 <= e[0] <= t1 and not tenue(c, e[1])] for z in zone}
            texte = textes[k]
            if k and textes[k - 1]:
                ts = [{e[0] for e in textes[z]} for z in (k, k - 1)]
                autres = _attaques([n for n in ns if n not in miennes])
                if not texte or prefere(_attaques(libres), autres, *ts) or rare and (
                        accord(_attaques(libres), ts[1]) > accord(_attaques(libres), ts[0]) + FIT_ECART):
                    texte = textes[k - 1]
            if not texte:
                restes.append((c, libres))
                continue
            for n in libres:
                n['propres'] = True
            _pose_sur(libres, texte)
        # une étiquette que rien ne referme : le texte reprend pour tous sans le dire. Un pupitre sans autre texte, au même
        # rythme, le chante
        for c, libres in restes:
            for m in ms:
                evts = [(t, x, m.verset, ly) for t, x, ly in m.evts if m.qui and m.zone in (k - 1, k) and t0 <= t <= t1]
                if len(evts) > 1 and accord(_attaques(libres), {e[0] for e in evts}) >= FIT_MIN:
                    _pose_sur(libres, evts)
                    for n in libres:
                        n['propres'] = True


def prefere(attaques, autres, sien, voisin):
    """Une voix (attaques) chante-t-elle le texte de la portée voisine plutôt que celui de la sienne ? Oui s'il a son rythme,
    une syllabe par attaque, bien mieux que le sien, et que le sien est celui de l'autre voix de la portée (autres)."""
    v = accord(attaques, voisin)
    return (len(attaques) > 1 and v >= FIT_MIN and v > accord(attaques, sien) + FIT_ECART
            and bool(autres) and accord(autres, sien) > accord(autres, voisin))


def par_le_rythme(haut, bas):
    """Portée à deux voix dont l'une chante, au rythme près, les paroles de la portée du dessus, et l'autre celles qui sont
    écrites dessous. haut, bas : notes des deux portées dans un système, paroles posées ; celles du bas sont corrigées."""
    par = [defaultdict(list), defaultdict(list)]
    for i, notes in enumerate((haut, bas)):
        for n in notes:
            par[i][n['mesure']].append(n)
    cas = {}  # mesure -> (notes, textes du dessous et du dessus, voix du haut et du bas)
    prises = {}  # mesure -> voix (0 en haut, 1 en bas) qui chante le texte du dessus
    for mesure, ns in sorted(par[1].items()):
        voix = [[n for n in ns if n['sens'] == s] for s in (1, -1)]
        sien = {n['t'] for n in ns if n['paroles']}
        voisin = {n['t']: n['paroles'] for n in par[0][mesure] if n['paroles']}
        if all(voix) and sien and voisin:
            cas[mesure] = ns, sien, voisin, voix
            for i in (0, 1):
                if prefere(_attaques(voix[i]), _attaques(voix[1 - i]), sien, set(voisin)):
                    prises[mesure] = i
                    break
    # la phrase entière : une mesure voisine où ce texte va seulement mieux que l'autre (« Sei-gneur, que » sur quatre noires)
    for pas in (1, -1):
        for mesure in sorted(cas, reverse=pas < 0):
            i = prises.get(mesure - pas)
            if i is None or mesure in prises:
                continue
            _ns, sien, voisin, voix = cas[mesure]
            mien, autre = _attaques(voix[i]), _attaques(voix[1 - i])
            if accord(mien, set(voisin)) > accord(mien, sien) + FIT_ECART and accord(autre, sien) > accord(autre, set(voisin)):
                prises[mesure] = i
    for mesure, i in prises.items():
        ns, _sien, voisin, voix = cas[mesure]
        for n in ns:
            n['propres'] = True
        for n in voix[i]:
            n['paroles'] = {} if n.get('liee') else {k: dict(v) for k, v in voisin.get(n['t'], {}).items()}
    return len(prises)


def lignes_de_voix(notes):
    """Deux lignes de paroles sous une portée à deux voix sont d'ordinaire deux couplets. Quand chacune n'a le rythme que
    d'une voix (la première celui de la voix du haut, la seconde celui de la voix du bas), ce sont leurs deux textes : chaque
    voix reçoit le sien. notes : celles de la portée dans un système, paroles posées."""
    versets = {}
    for n in notes:
        for v, ly in n['paroles'].items():
            versets.setdefault(v, {})[n['t']] = ly
    voix = [[n for n in notes if n['sens'] == s] for s in (1, -1)]
    if len(versets) != 2 or not all(voix):
        return False
    textes = [versets[v] for v in sorted(versets)]
    att = [_attaques(ns) for ns in voix]
    if min(len(t) for t in textes) < 4 or any('suite' in ly for t in textes for ly in t.values()):
        return False
    if any(accord(att[i], set(textes[i])) < FIT_MIN or accord(att[i], set(textes[1 - i])) > 0.7 for i in (0, 1)):
        return False
    for ns, texte in zip(voix, textes):
        for n in ns:
            n['propres'] = True
            n['paroles'] = {1: dict(texte[n['t']])} if n['t'] in texte and not n.get('liee') else {}
    return True


def principal(syl):
    """(police, taille) des paroles de la page, italiques distinguées."""
    c = Counter(_brut(s) for s in syl)
    return c.most_common(1)[0][0] if c else None
