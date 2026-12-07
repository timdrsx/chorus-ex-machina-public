"""Syllabes d'un scan rattachées à la note sous laquelle elles sont écrites, et lignes de paroles qu'Audiveris n'a
pas reconnues comme telles.

Audiveris pose chaque syllabe sur un accord, parfois sur un voisin de celui qu'elle surmonte. Sa position est connue
deux fois : boîte de la syllabe dans le livre .omr (pixels de la page) et note du MusicXML (dixièmes, depuis le début
du système : largeurs des mesures précédentes + default-x). Par système, le passage des dixièmes aux pixels est
x_px = a + z * x_dixièmes, avec z = interligne / 10 (10 dixièmes par interligne) ; « a » (marges, centrage des syllabes)
est estimé par la médiane des syllabes telles qu'Audiveris les a posées, qui sont presque toutes justes. Une
syllabe nettement plus proche d'une autre attaque de la même portée y est déplacée.

Lignes oubliées : Audiveris prend parfois une ligne de paroles pour du texte ordinaire (phrase de rôle « Direction »
ou inconnu, qui ne passe pas dans le MusicXML). Une telle phrase, longue, entre une portée sans paroles et la
suivante, est relue par le lecteur de lignes, découpée en syllabes (espaces et traits d'union) et posée sur les
attaques de cette portée par la même correspondance des positions.

Syllabes hors des boîtes : sur une ligne de paroles relue, des lettres tombent hors de toute syllabe d'Audiveris
(syllabe qu'il n'a pas vue). Regroupées en syllabes, elles vont à l'attaque libre la plus proche de la même portée.
"""
import re
import zipfile
import xml.etree.ElementTree as ET
from statistics import median

from . import ocr_paroles

ECART = 0.6  # interlignes : gain de distance au-dessous duquel une syllabe reste où Audiveris l'a mise


def _interlignes(omr):
    """{n° de page: interligne en pixels} du livre d'Audiveris."""
    z = zipfile.ZipFile(omr)
    out = {}
    for nom in z.namelist():
        m = re.fullmatch(r'sheet#(\d+)/sheet#\d+\.xml', nom)
        if m:
            out[int(m.group(1))] = float(ET.fromstring(z.read(nom)).find('scale/interline').get('main'))
    return out


def attaques(root):
    """Attaques du MusicXML par (système, partie, portée) : [(x en dixièmes depuis le début du système, note)] ; et
    pour chaque <lyric>, sa note. Une attaque = première note d'un accord, ni petite note, ni silence, ni fin de
    liaison."""
    par, note_de = {}, {}
    for pi, part in enumerate(root.findall('part')):
        si, debut = -1, 0.0
        for m in part.findall('measure'):
            if si < 0 or m.find('print[@new-system="yes"]') is not None or m.find('print[@new-page="yes"]') is not None:
                si, debut = si + 1, 0.0
            for n in m.findall('note'):
                for ly in n.findall('lyric'):
                    note_de[ly] = n
                if (n.find('chord') is not None or n.find('grace') is not None or n.find('rest') is not None
                        or n.get('default-x') is None):
                    continue
                liens = {t.get('type') for t in n.findall('tie')}
                if 'stop' in liens and 'start' not in liens:
                    continue
                par.setdefault((si, pi, n.findtext('staff') or '1'), []).append(
                    (debut + float(n.get('default-x')), n))
            debut += float(m.get('width') or 0)
    return par, note_de


def rattache(root, omr, ecart=ECART):
    """Déplace les syllabes nettement plus proches d'une autre attaque de leur portée. Renvoie le nombre de syllabes
    déplacées."""
    corr = ocr_paroles.correspondances(root, omr)
    if not corr:
        return 0
    interlignes = _interlignes(omr)
    par, note_de = attaques(root)
    pos = {}  # note -> (clé de portée, x en dixièmes)
    for cle, lst in par.items():
        for x, n in lst:
            pos[n] = (cle, x)
    # décalage « a » de chaque système, par la médiane des syllabes posées sur une attaque
    ecarts = {}
    for ly, s, pg, si in corr:
        n = note_de.get(ly)
        if n in pos and pos[n][0][0] == si:
            z = interlignes[pg] / 10
            ecarts.setdefault(si, []).append(s['x'] + s['w'] / 2 - z * pos[n][1])
    a = {si: median(v) for si, v in ecarts.items() if len(v) >= 3}
    # cible de chaque syllabe ; les déplacements se font ensemble, pour qu'une suite de syllabes toutes décalées
    # d'une note se remette en place (chaque syllabe libère la note que veut la suivante)
    voulu = {}
    for ly, s, pg, si in corr:
        n = note_de.get(ly)
        if n not in pos or si not in a:
            continue
        z = interlignes[pg] / 10
        cx = s['x'] + s['w'] / 2
        cle, x = pos[n]
        ici = abs(a[si] + z * x - cx)
        dx, cible = min(((abs(a[si] + z * x2 - cx), n2) for x2, n2 in par[cle]), key=lambda c: c[0])
        if cible is not n and ici - dx >= ecart * interlignes[pg]:
            voulu[ly] = (cible, dx)
    # une note ne reçoit qu'une syllabe par couplet : la plus proche ; elle doit être libre une fois les autres
    # déplacements faits
    prises = {}
    for ly, (cible, dx) in sorted(voulu.items(), key=lambda kv: kv[1][1]):
        cle = (id(cible), ly.get('number') or '1')
        restent = [l2 for l2 in cible.findall('lyric') if (l2.get('number') or '1') == cle[1] and l2 not in voulu]
        if cle not in prises and not restent:
            prises[cle] = ly
    for ly in prises.values():
        note_de[ly].remove(ly)
        voulu[ly][0].append(ly)
        note_de[ly] = voulu[ly][0]
    return len(prises)


ROLES_TEXTE = ('Direction', 'UnknownRole')
LONGUEUR_MIN = 8  # interlignes : une phrase plus courte est une indication, pas une ligne de paroles
FEUILLE = re.compile(r'sheet#(\d+)/sheet#\d+\.xml')


def _geometrie(omr):
    """Par système (dans l'ordre du livre) : dict(page, interligne, portees [(haut, bas, gauche)] de haut en bas,
    phrases [(rôle, x, y, l, h)], rangs des portées qui ont des paroles, accords {rang: [x du milieu]})."""
    z = zipfile.ZipFile(omr)
    feuilles = sorted((int(m.group(1)), n) for n in z.namelist() if (m := FEUILLE.fullmatch(n)))
    out = []
    for page, nom in feuilles:
        root = ET.fromstring(z.read(nom))
        il = float(root.find('scale/interline').get('main'))
        for sy in root.iter('system'):
            portees, rang = [], {}
            for st in sy.iter('staff'):
                lignes = st.find('lines')
                if lignes is None or len(lignes) < 5:
                    continue
                ys = [float(ln.find('point').get('y')) for ln in lignes]
                rang[st.get('id')] = len(portees)
                portees.append((min(ys), max(ys), float(st.get('left') or 0)))
            phrases = []
            for se in sy.iter('sentence'):
                b = se.find('bounds')
                phrases.append((se.get('role'), *(float(b.get(k)) for k in 'xywh')))
            avec = {rang.get(ll.get('staff')) for ll in sy.iter('lyric-line')}
            accords = {}
            for ch in sy.iter('head-chord'):
                b = ch.find('bounds')
                if ch.get('staff') in rang and b is not None:
                    accords.setdefault(rang[ch.get('staff')], []).append(float(b.get('x')) + float(b.get('w')) / 2)
            out.append({'page': page, 'interligne': il, 'portees': portees, 'phrases': phrases,
                        'avec_paroles': avec, 'accords': accords})
    return out


def _syllabes_lues(lettres, x0):
    """Lettres lues sur une ligne -> [(texte, x du milieu en pixels de la page, syllabique)] : mots séparés par les
    espaces, syllabes par les traits d'union."""
    mots, cur = [], []
    for c, a, b, _ in list(lettres) + [(' ', 0, 0, 0)]:
        if c == ' ':
            if cur:
                mots.append(cur)
            cur = []
        else:
            cur.append((c, x0 + (a + b) / 2))
    out = []
    for mot in mots:
        morceaux, m = [], []
        for c, x in mot + [('-', 0)]:
            if c in ocr_paroles.TIRETS:
                if m:
                    morceaux.append(m)
                m = []
            else:
                m.append((c, x))
        for k, m in enumerate(morceaux):
            texte = ''.join(c for c, _ in m)
            if not any(c.isalpha() for c in texte):
                continue
            syl = 'single' if len(morceaux) == 1 else 'begin' if k == 0 else 'end' if k == len(morceaux) - 1 else 'middle'
            out.append((texte, sum(x for _, x in m) / len(m), syl))
    return out


def _portee_xml(par, si, k, n, a, il, accords):
    """Portée du MusicXML (clé de « par ») qui correspond à la portée de rang k (sur n) d'un système du livre : ses
    attaques doivent tomber, pour la moitié au moins, à moins d'une demi-interligne des accords de la portée du livre ;
    parmi celles-là, la meilleure, et à égalité (chœur homorythmique) celle de même rang ; ou None."""
    cles = sorted((c for c in par if c[0] == si and par[c]), key=lambda c: (c[1], int(c[2]) if c[2].isdigit() else 1))
    if not accords or not cles:
        return None

    def score(r, cle):
        ok = sum(1 for x, _ in par[cle] if min(abs(a + il / 10 * x - c) for c in accords) < 0.5 * il)
        rang = r if len(cles) == n else r * n / len(cles)
        return round(ok / len(par[cle]), 1) - 0.01 * abs(rang - k)
    r, cle = max(enumerate(cles), key=lambda rc: score(*rc))
    return cle if score(r, cle) >= 0.45 else None


def lignes_oubliees(root, omr, images, lecteur):
    """Pose les syllabes des lignes de paroles prises pour du texte ordinaire ; renvoie le nombre de syllabes posées.
    images(n° de page) -> image PIL de la page lue par Audiveris ; lecteur : lecteur de lignes (ocr_paroles)."""
    geo = _geometrie(omr)
    par, note_de = attaques(root)
    if not par or 1 + max(si for si, _, _ in par) != len(geo):
        return 0
    # décalage « a » par système : celui des syllabes d'Audiveris, rapporté au bord gauche des portées ; pour un
    # système sans paroles, la médiane des autres
    corr = ocr_paroles.correspondances(root, omr)
    pos = {n: x for lst in par.values() for x, n in lst}
    ecarts = {}
    for ly, s, pg, si in corr:
        n = note_de.get(ly)
        if n in pos and si < len(geo) and geo[si]['portees']:
            ecarts.setdefault(si, []).append(s['x'] + s['w'] / 2 - geo[si]['interligne'] / 10 * pos[n]
                                             - geo[si]['portees'][0][2])
    if not ecarts:
        return 0
    c = median(median(v) for v in ecarts.values())
    a = {}
    for si, g in enumerate(geo):
        if g['portees']:
            a[si] = (median(ecarts[si]) if si in ecarts else c) + g['portees'][0][2]
    taches = []  # (système, portée du MusicXML, boîte)
    for si, g in enumerate(geo):
        il, pts = g['interligne'], g['portees']
        if si not in a:
            continue
        for k, (haut, bas, _) in enumerate(pts):
            cle = _portee_xml(par, si, k, len(pts), a[si], il, g['accords'].get(k, []))
            if k in g['avec_paroles'] or cle is None:
                continue
            limite = pts[k + 1][0] if k + 1 < len(pts) else bas + 8 * il
            for role, x, y, w, h in g['phrases']:
                if role in ROLES_TEXTE and w >= LONGUEUR_MIN * il and y > bas and y + h < limite:
                    taches.append((si, cle, (int(x - 0.3 * h), int(y - 0.2 * h), int(x + w + 0.3 * h),
                                             int(y + 1.2 * h))))
    if not taches:
        return 0
    pages = {g['page']: images(g['page']) for g in geo}
    if any(im is None for im in pages.values()):
        return 0
    lus = lecteur([pages[geo[si]['page']].crop(b) for si, _, b in taches])
    posees, numeros = 0, {}
    for (si, cle, b), lettres in zip(taches, lus):
        syl = _syllabes_lues(lettres, b[0])
        if len(syl) < 3:
            continue
        numeros[cle] = numeros.get(cle, 0) + 1
        num = str(numeros[cle])
        z, il = geo[si]['interligne'] / 10, geo[si]['interligne']
        libres = [(x, n) for x, n in par.get(cle, [])
                  if not any((l2.get('number') or '1') == num for l2 in n.findall('lyric'))]
        # chaque syllabe va à l'attaque libre la plus proche (une syllabe par attaque, la plus proche gagne)
        couples = sorted((abs(a[si] + z * x - cx), i, j) for i, (_, cx, _) in enumerate(syl)
                         for j, (x, _) in enumerate(libres) if abs(a[si] + z * x - cx) < 1.5 * il)
        faits_s, faits_n = set(), set()
        for _, i, j in couples:
            if i in faits_s or j in faits_n:
                continue
            faits_s.add(i)
            faits_n.add(j)
            texte, _, sy = syl[i]
            ly = ET.SubElement(libres[j][1], 'lyric', number=num)
            ET.SubElement(ly, 'syllabic').text = sy
            ET.SubElement(ly, 'text').text = texte
            posees += 1
    return posees


def _decalages(corr, pos, note_de, interlignes):
    """Décalage « a » de chaque système (pixels = a + interligne / 10 * dixièmes), par la médiane des syllabes."""
    ecarts = {}
    for ly, s, pg, si in corr:
        n = note_de.get(ly)
        if n in pos and pos[n][0][0] == si:
            ecarts.setdefault(si, []).append(s['x'] + s['w'] / 2 - interlignes[pg] / 10 * pos[n][1])
    return {si: median(v) for si, v in ecarts.items() if len(v) >= 3}


def syllabes_hors_boites(root, omr, images, lecteur, marge=0.3):
    """Pose les syllabes lues hors des boîtes des syllabes d'Audiveris ; renvoie le nombre posé."""
    corr = ocr_paroles.correspondances(root, omr)
    if not corr:
        return 0
    interlignes = _interlignes(omr)
    par, note_de = attaques(root)
    pos = {n: (cle, x) for cle, lst in par.items() for x, n in lst}
    a = _decalages(corr, pos, note_de, interlignes)
    lignes = {}
    for ly, s, pg, si in corr:
        lignes.setdefault((pg, si, s['ligne']), []).append((ly, s))
    cles = [k for k in lignes if k[1] in a]
    if not cles:
        return 0
    boites = ocr_paroles.boites_lignes([(k, s) for k in cles for _, s in lignes[k]])
    pages = {pg: images(pg) for pg in {k[0] for k in cles}}
    if any(im is None for im in pages.values()):
        return 0
    lus = lecteur([pages[k[0]].crop(boites[k]) for k in cles])
    posees = 0
    for k, lettres in zip(cles, lus):
        pg, si, _ = k
        il, z = interlignes[pg], interlignes[pg] / 10
        syl = [s for _, s in lignes[k]]
        # portée et couplet de la ligne : ceux de la plupart de ses syllabes
        portees = [pos[note_de[ly]][0] for ly, _ in lignes[k] if note_de.get(ly) in pos]
        if not portees:
            continue
        cle = max(set(portees), key=portees.count)
        nums = [ly.get('number') or '1' for ly, _ in lignes[k]]
        num = max(set(nums), key=nums.count)
        neuves = [(t, cx, sy) for t, cx, sy in _syllabes_lues(lettres, boites[k][0])
                  if all(max(s['x'] - cx, cx - s['x'] - s['w']) > marge * s['h'] for s in syl)
                  and sum(c.isalpha() for c in t) >= max(1, len(t) - 1)]
        libres = [(x, n) for x, n in par.get(cle, [])
                  if not any((l2.get('number') or '1') == num for l2 in n.findall('lyric'))]
        couples = sorted((abs(a[si] + z * x - cx), i, j) for i, (_, cx, _) in enumerate(neuves)
                         for j, (x, _) in enumerate(libres) if abs(a[si] + z * x - cx) < 0.8 * il)
        faits_s, faits_n = set(), set()
        for _, i, j in couples:
            if i in faits_s or j in faits_n:
                continue
            faits_s.add(i)
            faits_n.add(j)
            texte, _, sy = neuves[i]
            ly = ET.SubElement(libres[j][1], 'lyric', number=num)
            ET.SubElement(ly, 'syllabic').text = sy
            ET.SubElement(ly, 'text').text = texte
            posees += 1
    return posees
