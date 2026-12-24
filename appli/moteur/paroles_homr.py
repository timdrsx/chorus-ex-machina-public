"""Paroles d'un scan lu sans Audiveris (homr seul : site dans le navigateur, chantier 07h).

homr ne lit pas les paroles, et sans Audiveris il n'y a ni lignes de paroles repérées, ni syllabes, ni place des
notes sur la page. Celle-ci vient de homr lui-même : son décodeur donne, pour chaque symbole, sa position sur l'image
de la portée, que homr_lecteur ramène en pixels de la page avec la boîte de chaque portée (page.positions.json).

Pour chaque portée de chaque système :
- les bandes de texte sous la portée sont repérées sur l'image (place_paroles.bandes, comme celles qu'Audiveris n'a
  pas vues), puis lues d'un bout à l'autre par PP-OCR (et le lecteur de lignes entraîné s'il est là), découpées en
  syllabes (place_paroles.segmente) ;
- une bande est gardée comme ligne de paroles si elle en a l'air (place_paroles.ressemble_paroles), ou, lue avec
  moins d'assurance, si ses syllabes tombent sous les attaques (place_paroles.bande_alignee) ; les lignes courtes,
  de nuances, d'accords ou inconnues du lexique sont écartées (place_paroles._ecartee) ;
- les syllabes sont posées sur les attaques de la portée par programmation dynamique (place_paroles.place_recale),
  couplets numérotés de haut en bas ; un mot coupé en fin de système continue au suivant.

Les attaques sont retrouvées dans le MusicXML retenu par leur mesure (rang dans la page) et leur instant dans la
mesure ; la trame est celle de homr (lecture._homr_seul), dont les mesures et les instants ne changent pas.
"""
import json
import xml.etree.ElementTree as ET
from fractions import Fraction as F
from pathlib import Path
from statistics import median

import numpy as np

from . import ocr_paroles
from . import place_paroles as PP


def positions(dossier_omr, page):
    f = Path(dossier_omr) / 'homr' / f'page{page:03d}.positions.json'
    try:
        return json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


SYSTEMES_RELEVES = True  # systèmes relevés par homr_lecteur (617) plutôt que déduits du rang des portées (07q)


def systemes(pos):
    """Systèmes de la page, de haut en bas : [[(voix, indice de portée de homr, boîte)]] ; homr lit les portées
    voix par voix (indice = voix × nombre de systèmes + système)."""
    nv = len(pos['parties'])
    portees = {int(i): b for i, b in pos['portees'].items()}
    if SYSTEMES_RELEVES and portees and all('systeme' in b and 'voix' in b for b in portees.values()):
        # code principal de homr (617) : système et voix de chaque portée relevés pendant la lecture (homr_lecteur) ;
        # un système peut avoir moins de portées que les autres (Kyrie à 2 portées, Gloria à 4)
        par_sys = {}
        for i, b in portees.items():
            par_sys.setdefault(b['systeme'], []).append((b['voix'], i, b))
        return sorted((sorted(sy, key=lambda x: x[2]['haut']) for sy in par_sys.values()),
                      key=lambda sy: sy[0][2]['haut'])
    if not nv or not portees or len(portees) % nv:
        return []
    ns = len(portees) // nv
    out = []
    for s in range(ns):
        sy = [(v, v * ns + s, portees.get(v * ns + s)) for v in range(nv)]
        if any(b is None for _, _, b in sy):
            return []
        out.append(sorted(sy, key=lambda x: x[2]['haut']))
    return sorted(out, key=lambda sy: sy[0][2]['haut'])


def attaques(pos, v, i):
    """Attaques (notes, pas les silences) de la portée i de la voix v : [(x, mesure, instant)] par x croissants."""
    return sorted((a['x'], a['mesure'], F(a['t']).limit_denominator(64)) for a in pos['parties'][v]
                  if a['portee'] == i and not a['silence'] and a['x'] is not None)


PAROLES_TOUTES_VOIX = True  # syllabe posée aussi sur les autres voix de la portée au même instant (chantier 07q)


def autres_voix(part):
    """{(rang de la mesure, instant, portée): [<note>]} : notes des voix autres que celle de notes_xml qui attaquent
    au même instant sur la même portée. homr 617 écrit sopranes et altos (ténors et basses) d'une portée comme deux
    voix, là où homr 0.7.0 écrivait des accords : les paroles, écrites une fois sous la portée, sont aux deux."""
    out = {}
    premiere = notes_xml(part)
    div = 1
    for k, m in enumerate(part.findall('measure')):
        t = F(0)
        for e in m:
            if e.tag == 'attributes' and e.findtext('divisions'):
                div = int(e.findtext('divisions'))
            elif e.tag == 'backup':
                t -= F(int(e.findtext('duration') or 0), div)
            elif e.tag == 'forward':
                t += F(int(e.findtext('duration') or 0), div)
            elif e.tag == 'note':
                d = F(int(e.findtext('duration') or 0), div)
                if e.find('chord') is not None:
                    continue
                cle = (k, t, int(e.findtext('staff') or 1))
                if e.find('rest') is None and e.find('grace') is None and premiere.get(cle) is not e:
                    out.setdefault(cle, []).append(e)
                t += d
    return out


def notes_xml(part):
    """{(rang de la mesure dans la partie, instant en noires): élément <note>} : première note (pas un silence, pas
    une note d'accord) de chaque instant, voix 1 d'abord."""
    out = {}
    div = 1
    for k, m in enumerate(part.findall('measure')):
        t = F(0)
        for e in m:
            if e.tag == 'attributes' and e.findtext('divisions'):
                div = int(e.findtext('divisions'))
            elif e.tag == 'backup':
                t -= F(int(e.findtext('duration') or 0), div)
            elif e.tag == 'forward':
                t += F(int(e.findtext('duration') or 0), div)
            elif e.tag == 'note':
                d = F(int(e.findtext('duration') or 0), div)
                if e.find('chord') is not None:
                    continue
                if e.find('rest') is None and e.find('grace') is None:
                    # (mesure, instant) : toutes portées ; (mesure, instant, portée) : portée d'une partie à deux
                    # portées (homr lit un système à accolade comme une partie à <staves>2</staves>)
                    for cle in ((k, t), (k, t, int(e.findtext('staff') or 1))):
                        if cle not in out or (e.findtext('voice') or '1') < (out[cle].findtext('voice') or '1'):
                            out[cle] = e
                t += d
    return out


def sous_portees(encre, b):
    """Portées réelles dans la boîte d'une portée de homr : homr lit un système à accolade (deux portées, SATB serré)
    comme une seule suite d'accords et sa boîte va de la portée du haut à celle du bas. Sur l'image, ne gardant que
    les longs traits horizontaux, on cherche l'interligne dont le peigne de cinq lignes posé près de chaque bord de la
    boîte tombe le mieux sur l'encre ; il faut qu'il y tombe nettement mieux qu'ailleurs dans la boîte. La boîte de
    homr déborde souvent des lignes (jusqu'à un interligne : notes hors de la portée) : chaque peigne est cherché
    jusqu'à DECALAGE interligne de son bord (chantier 07q). Renvoie [boîte] de haut en bas (la boîte elle-même si ce
    n'est pas un système à accolade)."""
    import cv2
    haut, bas = float(b['haut']), float(b['bas'])
    marge = int(DECALAGE * (bas - haut) / 9) + 1
    y0, y1 = max(0, int(haut) - marge - 4), min(encre.shape[0], int(bas) + marge + 5)
    x0, x1 = max(0, int(b['gauche'])), min(encre.shape[1], int(b['droite']))
    if bas - haut < 20 or x1 - x0 < 20:
        return [b]
    zone = encre[y0:y1, x0:x1].astype(np.uint8)
    # longs traits horizontaux seulement (lignes de portée ; ni têtes, ni hampes, ni texte) ; une ligne fine qui
    # ondule d'une rangée à l'autre est d'abord épaissie (chantier 07q)
    zone = cv2.dilate(zone, np.ones((EPAISSIT, 1), np.uint8))
    zone = cv2.morphologyEx(zone, cv2.MORPH_OPEN, np.ones((1, max(3, (x1 - x0) // TRAIT_LIGNE)), np.uint8))
    noir = redresse(zone)
    maxis = {}

    def maxi(t):
        # noirceur maximale à t rangées près (tolérance d'un trait épais ou penché)
        if t not in maxis:
            p = np.pad(noir, t)
            maxis[t] = np.max([p[k:k + len(noir)] for k in range(2 * t + 1)], axis=0)
        return maxis[t]

    def peigne(bord, il, sens):
        """(note, rangée de la ligne au bord) du meilleur peigne de cinq lignes partant à moins de DECALAGE
        interligne du bord, vers l'intérieur de la boîte (sens = 1 depuis le haut, -1 depuis le bas)."""
        d = int(DECALAGE * il)
        offs = np.arange(-d, d + 1)
        ys = bord + offs[:, None] + sens * il * np.arange(5)[None, :]
        idx = np.clip(np.round(ys).astype(int) - y0, 0, len(noir) - 1)
        # chaque ligne doit être noire : la plus pâle des cinq fait la note (un peigne d'interligne moitié tombe sur
        # une ligne sur deux d'une portée seule)
        notes = maxi(max(1, int(il / 5)))[idx].min(1)
        k = int(notes.argmax())
        return float(notes[k]), bord + float(offs[k])

    def cale(y, il):
        """Ligne la plus proche de y (centre des rangées noires à moins d'un tiers d'interligne)."""
        a, z = max(0, int(y - il / 3) - y0), min(len(noir), int(y + il / 3) - y0 + 1)
        f = noir[a:z]
        if not len(f) or f.max() <= 0:
            return y
        r = np.flatnonzero(f >= 0.5 * f.max())
        return y0 + a + float((r * f[r]).sum() / f[r].sum())

    def portee(premiere, il, sens):
        ys = sorted(cale(premiere + sens * k * il, il) for k in range(5))
        return ys[0], (ys[-1] - ys[0]) / 4

    def note(il):
        (nh, h), (nb, bb) = peigne(haut, il, 1), peigne(bas, il, -1)
        return (nh + nb) / 2 if h + 4 * il < bb - 4 * il else 0.0
    pas = np.arange(4.0, (bas - haut) / 9, 0.25)
    if not len(pas):
        return [b]
    scores = np.array([note(x) for x in pas])
    # milieu du plateau du meilleur peigne (la tolérance d'un pixel donne plusieurs pas égaux)
    k = int(scores.argmax())
    g = k
    while g > 0 and scores[g - 1] >= 0.97 * scores[k]:
        g -= 1
    d = k
    while d + 1 < len(pas) and scores[d + 1] >= 0.97 * scores[k]:
        d += 1
    il = float(pas[(g + d) // 2])
    if 4 * il > ACCOLADE * (bas - haut) or note(il) < PEIGNE * noir.mean() + 0.02:
        return [b]
    (h, ih), (bh, ib) = portee(peigne(haut, il, 1)[1], il, 1), portee(peigne(bas, il, -1)[1], il, -1)
    return [dict(b, haut=h, bas=h + 4 * ih, interligne=ih), dict(b, haut=bh, bas=bh + 4 * ib, interligne=ib)]


def redresse(zone):
    """Profil horizontal (part d'encre par rangée) d'une zone dont les lignes penchent un peu (scan pas tout à fait
    droit : homr lit l'image d'origine, pas la page redressée) : la zone est coupée en BANDES colonnes, et chaque
    profil de colonne est décalé de la pente qui rend le profil total le plus contrasté (chantier 07q)."""
    h, w = zone.shape
    nb = max(1, min(BANDES, w // 20))
    bords = np.linspace(0, w, nb + 1).astype(int)
    profils = [zone[:, a:b].mean(1) for a, b in zip(bords, bords[1:])]
    centres = (bords[:-1] + bords[1:]) / 2 - w / 2
    meilleur, choix = -1.0, None
    for pente in np.arange(-PENTE, PENTE + 1e-9, 0.0005):
        tot = np.zeros(h)
        for p, c in zip(profils, centres):
            tot += np.roll(p, -int(round(pente * c)))
        v = float(tot.var())
        if v > meilleur:
            meilleur, choix = v, tot
    return choix / nb


BANDES = 16
EPAISSIT = 3  # rangées : une ligne de portée fine et ondulée reste d'un seul tenant
PENTE = 0.01  # pente la plus forte essayée (rangées par colonne) : un peu plus d'un demi-degré
TRAIT_LIGNE = 12  # un morceau de ligne de portée fait au moins 1/12 de la largeur de la portée
ACCOLADE = 0.6  # deux portées : chacune occupe moins de 60 % de la hauteur de la boîte
PEIGNE = 3  # les lignes du peigne sont au moins 3 fois plus noires que la boîte en moyenne
DECALAGE = 1.0  # la boîte de homr déborde des lignes de la portée d'au plus un interligne


def debuts_pages(part):
    """Rang de la première mesure de chaque page dans la partie (sauts de page du MusicXML assemblé)."""
    ms = part.findall('measure')
    return [k for k, m in enumerate(ms) if k == 0 or m.find('print[@new-page="yes"]') is not None]


RESSERRE = True  # bandes resserrées avant PP-OCR (ocr_paroles.resserre)
# Pose des syllabes plus tolérante que place_paroles.SAUT_SYLLABE et ECART_MAX : la place des notes vient du décodeur de
# homr, moins précise que les têtes d'Audiveris, et une syllabe lue à 1,5 à 3 interlignes de la seule attaque libre était
# jetée (débuts de ligne surtout). Plateau de 2 à 4 sur le réglage.
SAUT = 3.0
ECART = 3.5


def confiance_sur(lettres):
    """Caractères d'une bande sur lesquels se juge la confiance du lecteur : les lettres seules. Points, tirets et
    chiffres sont lus avec assurance même dans du bruit (« 5.me.i.mPsuo.... », lu dans des notes, prenait la place du
    premier couplet)."""
    return [x for x in lettres if x[0].isalpha()]


def lecteurs_et_lexique():
    lexique = ocr_paroles.Lexique.charge() if ocr_paroles.LEXIQUE.exists() else None
    if ocr_paroles.PPOCR is not None and lexique is not None:
        return [ocr_paroles.ppocr_decodeur(lexique, serre=RESSERRE)] + (
            [ocr_paroles.reseau_lignes] if ocr_paroles.MODELE is not None else []), lexique
    return ocr_paroles.lecteurs_installes(), lexique


def pose(xml, dossier_omr, pages, lecteurs=None, lexique=None, journal=None):
    """Paroles lues sur les pages (dossier_omr/homr/pageNNN.png et .positions.json) posées dans le MusicXML retenu
    (réécrit s'il change). pages : numéros des pages lues, dans l'ordre du MusicXML. Renvoie le nombre de syllabes
    posées."""
    from PIL import Image
    from . import texte_connu
    if lecteurs is None:
        lecteurs, lexique = lecteurs_et_lexique()
    if not lecteurs:
        return 0
    root = ET.parse(xml).getroot()
    parts = root.findall('part')
    if not parts:
        return 0
    debuts = debuts_pages(parts[0])
    if len(debuts) != len(pages):
        return 0
    index = [notes_xml(p) for p in parts]
    voix = [autres_voix(p) if PAROLES_TOUTES_VOIX else {} for p in parts]
    suites, posees, si_global = {}, 0, 0
    for rang_page, pg in enumerate(pages):
        pos = positions(dossier_omr, pg)
        png = Path(dossier_omr) / 'homr' / f'page{pg:03d}.png'
        if pos is None or pos.get('recadree') or not png.exists() or len(pos['parties']) != len(parts):
            si_global += 1
            continue
        image = Image.open(png).convert('L')
        encre = np.asarray(image) < 128
        # (voix, portée de homr, boîte, n° de portée dans la partie) : une portée de homr à accolade en donne deux
        sys_page = [sorted(((v, i, bb, n) for v, i, b in sy for n, bb in enumerate(sous_portees(encre, b), 1)),
                           key=lambda x: x[2]['haut']) for sy in systemes(pos)]
        geos = [{'page': pg, 'interligne': median(b['interligne'] for _, _, b, _ in sy), 'lignes': {}, 'accords': {},
                 'portees': [(b['haut'], b['bas'], b['gauche'], b['droite']) for _, _, b, _ in sy]} for sy in sys_page]
        for s, (sy, g) in enumerate(zip(sys_page, geos)):
            il = g['interligne']
            suivant = geos[s + 1] if s + 1 < len(geos) else None
            taches = []
            for k, lst in PP.bandes(image, g, suivant).items():
                gauche, droite = g['portees'][k][2:]
                for y0, y1 in lst:
                    m = 0.25 * (y1 - y0)
                    taches.append((k, (int(gauche - 3 * il), int(y0 - m), int(droite + il), int(y1 + m))))
            if not taches:
                si_global += 1
                continue
            crops = [image.crop(b) for _, b in taches]
            tous = [lit(crops) for lit in lecteurs]
            par_portee, bornes_de = {}, {}
            for n_t, ((k, b), lettres) in enumerate(zip(taches, tous[0])):
                v, i, _, n = sy[k]
                att = attaques(pos, v, i)
                tirets = [b[0] + t for t in PP.traits_union(crops[n_t], il)]
                xs_att = [x for x, _, _ in att]
                lettres = PP.decolle(lettres, b[0], xs_att, il, lexique, saut=SAUT, ecart_max=ECART)
                bornes = {}
                _, syl = PP.segmente(lettres, b[0], tirets, PP.FIN_LIGNE * il, bornes)
                sures = confiance_sur(lettres)
                garde = PP.ressemble_paroles(syl, sures) or (
                    PP.BANDE_ALIGNEE and PP.ressemble_paroles(syl, sures, PP.CONFIANCE_ALIGNEE)
                    and PP.bande_alignee([x for _, x, _ in syl], xs_att, il))
                if journal is not None:
                    journal.append({'page': pg, 'systeme': s, 'voix': v, 'boite': b, 'gardee': bool(garde),
                                    'brut': ''.join(c for c, *_ in lettres), 'syllabes': [t for t, *_ in syl]})
                if not garde:
                    continue
                syl = [(t, x, sy_, '') for t, x, sy_ in syl]
                autres = [PP.segmente(lu[n_t], b[0])[1] for lu in tous[1:]]
                syl = [x + tuple(a) for x, a in zip(syl, PP.rapproche_lecteurs(syl, autres, il))]
                if not syl:
                    continue
                bornes_de[id(syl)] = bornes
                par_portee.setdefault(k, []).append((b[1], syl))
            for k, lignes in par_portee.items():
                v, i, _, n = sy[k]
                att = attaques(pos, v, i)
                if not att:
                    continue
                plus = max(len(x) for _, x in lignes)
                lignes = [x for x in sorted(lignes, key=lambda t: t[0]) if not PP._ecartee(x[1], plus, lexique)]
                for couplet, (_, syl) in enumerate(lignes, 1):
                    dx, xs_att = [], [x for x, _, _ in att]
                    choix = PP.place_recale([x[1] for x in syl], xs_att, il, decalage=dx, saut=SAUT, ecart_max=ECART)
                    textes = [x[0] for x in syl]
                    if lexique is not None:
                        textes = ocr_paroles.choisit([[x[3], x[0], *x[4:]] for x in syl], [x[2] for x in syl],
                                                     lexique, accord=PP.ACCORD_LECTEURS if len(lecteurs) > 1 else 0.0)
                    # deux mots sur une note (« te‿es-pan-te ») : celui qui reste sans note rejoint l'autre
                    reunies = PP.elisions([(t, x[2]) for t, x in zip(textes, syl)], [x[1] - dx[0] for x in syl], choix,
                                          xs_att, il, PP.elidables(syl, bornes_de[id(syl)]))
                    for a, j in sorted(choix.items()):
                        texte, sy_ = reunies[a][1:3] if a in reunies else (textes[a], syl[a][2])
                        _, mesure, t = att[j]
                        cle = (debuts[rang_page] + mesure, t, n)
                        note = index[v].get(cle)
                        if note is None:
                            continue
                        for nt in [note] + voix[v].get(cle, []):
                            for ly in nt.findall('lyric'):
                                if ly.get('number') == str(couplet):
                                    nt.remove(ly)
                            ly = ET.SubElement(nt, 'lyric', number=str(couplet))
                            ET.SubElement(ly, 'syllabic').text = sy_
                            ET.SubElement(ly, 'text').text = texte
                            cle_s = (parts[v].get('id'), str(n), couplet, nt.findtext('voice') or '1')
                            suites.setdefault(cle_s, {}).setdefault(si_global, []).append(ly)
                        posees += 1
            si_global += 1
    PP.continue_mots(suites)
    if posees:
        texte_connu.corrige(root, texte_connu.latin())
        ET.ElementTree(root).write(xml, encoding='utf-8', xml_declaration=True)
    return posees
