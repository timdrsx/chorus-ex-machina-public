"""Lecture exacte d'un PDF numérique de partition (MuseScore 2/3/4, Finale, Sibelius, Dorico…).

Dans un PDF produit par un logiciel de musique, chaque symbole est un caractère d'une police musicale
placé à une position exacte, et les portées, hampes, barres et ligatures sont des traits. On lit donc
la partition sans reconnaissance d'image :
1. les caractères de chaque police musicale sont ramenés aux codes SMuFL (norme actuelle) : polices
   SMuFL (Leland, Bravura, MScore, FinaleMaestro…), polices de type Sonata (Maestro, Petrucci, Opus,
   Engraver… quel que soit l'encodage du PDF), police de MuseScore 2 ;
2. portées, hampes, barres de mesure et ligatures sont repérées par leur géométrie, mesurée en
   interlignes (indépendante du logiciel) ;
3. les têtes sont groupées par hampe, la durée vient de la tête, des crochets ou ligatures, des
   points et des n-olets ; les attaques sont calées sur la grille commune du système ;
4. les hampes en haut / en bas donnent les voix (partition serrée), les paroles sont posées sous
   leur note (texte exact du PDF).
Chaque mesure est contrôlée : une voix qui ne remplit pas exactement sa mesure est signalée.
"""
import bisect
import itertools
import re
import unicodedata
from collections import Counter, defaultdict
from fractions import Fraction as F

import numpy as np
import pymupdf

from . import agogique, cession, contrechants, etiquettes, fredonne, metronome, texte_pdf, voix_paroles

_ACCORDS = itertools.count()  # numéro d'accord unique (id() est réutilisé une fois l'objet libéré)

# --- symboles (codes SMuFL) ----------------------------------------------------------------------
TETES = {0xE0A0: F(8), 0xE0A2: F(4), 0xE0A3: F(2), 0xE0A4: F(1)}
SILENCES = {0xE4E2: F(8), 0xE4E3: F(4), 0xE4E4: F(2), 0xE4E5: F(1), 0xE4E6: F(1, 2), 0xE4E7: F(1, 4),
            0xE4E8: F(1, 8), 0xE4E9: F(1, 16)}
CROCHETS = {0xE240: 1, 0xE241: 1, 0xE242: 2, 0xE243: 2, 0xE244: 3, 0xE245: 3, 0xE246: 4, 0xE247: 4}
ALTERATIONS = {0xE260: -1, 0xE261: 0, 0xE262: 1, 0xE263: 2, 0xE264: -2}
POINT = 0xE1E7
# part d'encre minimale, mesurée de part et d'autre du milieu, d'une tête réellement imprimée (ronde, blanche, noire)
ENCRE_TETE = {0xE0A2: 0.15, 0xE0A3: 0.2, 0xE0A4: 0.3}
CLES = {0xE050: ('G', 0), 0xE052: ('G', -1), 0xE053: ('G', 1), 0xE062: ('F', 0), 0xE064: ('F', -1),
        # sol au « (8) » entre parenthèses : octave facultative, la source la fait sonner comme une clé de sol
        0xE057: ('G', 0),
        0xE05C: ('C', 0)}
CHIFFRES = {0xE080 + i: i for i in range(10)}
C_BARRE, C_PLEIN = 0xE08B, 0xE08A
NOLETS = {0xE880 + i: i for i in range(10)}
POINTS_ORGUE = {0xE4C0, 0xE4C1}
MESURE_TEMPO = {0xECA2: 4, 0xECA3: 2, 0xECA5: 1, 0xECA7: F(1, 2)}

# polices de type Sonata (Finale, Sibelius…) : octet -> SMuFL
SONATA = {0xCF: 0xE0A4, 0xFA: 0xE0A3, 0x77: 0xE0A2, 0x57: 0xE0A0, 0x26: 0xE050, 0x3F: 0xE062, 0x42: 0xE05C,
          0x56: 0xE052, 0x25: 0xE050, 0x23: 0xE262, 0x62: 0xE260, 0x6E: 0xE261, 0xDC: 0xE263, 0xBA: 0xE264,
          0x2E: POINT, 0x6A: 0xE240, 0x4A: 0xE241, 0x72: 0xE242, 0x52: 0xE243, 0xCE: 0xE4E5, 0xE4: 0xE4E6,
          0xC5: 0xE4E7, 0xA8: 0xE4E8, 0xEE: 0xE4E4, 0xB7: 0xE4E3, 0xE3: 0xE4E2, 0x63: C_PLEIN, 0x43: C_BARRE,
          0x55: 0xE4C0, 0x75: 0xE4C1, 0x71: 0xECA5, 0x68: 0xECA3, 0x65: 0xECA7,
          # clé de fa surmontée d'un 8 (octet 0xE6) : les pistes de répétition des partitions qui l'emploient
          # (pupitre ténor-basse) la chantent comme une clé de fa ; lue comme telle, et non comme une clé de sol
          0xE6: 0xE062,
          **{0x30 + i: 0xE080 + i for i in range(10)}}
# police de MuseScore 2 (codes privés) -> SMuFL
MUSESCORE2 = {0xE12D: 0xE0A4, 0xE12C: 0xE0A3, 0xE12B: 0xE0A2, 0xE12A: 0xE0A0, 0xE127: POINT, 0xE114: 0xE260,
              0xE10E: 0xE262, 0xE113: 0xE261, 0xE190: 0xE240, 0xE194: 0xE241, 0xE191: 0xE242, 0xE195: 0xE243,
              0xE192: 0xE244, 0xE196: 0xE245, 0xE19E: 0xE050, 0xE19C: 0xE062, 0xE1D7: 0xE052, 0xE100: 0xE4E3,
              0xE101: 0xE4E4, 0xE107: 0xE4E5, 0xE109: 0xE4E6, 0xE10A: 0xE4E7, 0xE10B: 0xE4E8, 0xE158: 0xE4C0,
              0xE159: 0xE4C1, **{0x30 + i: 0xE080 + i for i in range(10)}}
SMUFL_UTILES = set(TETES) | set(SILENCES) | set(CROCHETS) | set(ALTERATIONS) | {POINT} | set(CLES) | \
    set(CHIFFRES) | {C_BARRE, C_PLEIN} | set(NOLETS) | POINTS_ORGUE | set(MESURE_TEMPO)
POLICES_SONATA = ('maestro', 'petrucci', 'opus', 'engraver', 'jazz', 'sonata', 'broadway', 'golden', 'kousaku',
                  'reprise', 'inkpen', 'helsinki', 'norfolk', 'pori', 'tamburo', 'ashmusic', 'lassus')
POLICES_SMUFL = ('leland', 'bravura', 'mscore', 'finalemaestro', 'finalebroadway', 'petaluma', 'sebastian',
                 'gootville', 'emmentaler', 'musejazz', 'finale ')
# polices de Sibelius : chacune a ses annexes, « Special » (point de prolongation, petit 8) et « Text » (n-olets), aux mêmes codes
ANNEXE_SIBELIUS = re.compile(r'(opus|helsinki|reprise|inkpen2?|norfolk|pori)[ _-]?(special|text)')
# police « Symbol » décalée d'un cran (certains PDF Finale) : caractère -> octet de la police
SYMBOLE = {**{chr(0x391 + i): 0x41 + i for i in range(17)}, **{chr(0x3A3 + i): 0x53 + i for i in range(7)},
           **{chr(0x3B1 + i): 0x61 + i for i in range(17)}, **{chr(0x3C3 + i): 0x73 + i for i in range(7)},
           'ϖ': 0x76, 'ς': 0x56, 'ϑ': 0x4A, 'ϕ': 0x6A, '∀': 0x22, '∃': 0x24, '∋': 0x27, '∗': 0x2A, '−': 0x2D,
           '≅': 0x40, '∴': 0x5C, '⊥': 0x5E, 'Θ': 0x51, 'Ξ': 0x58, 'Ψ': 0x59, 'Ζ': 0x5A, 'θ': 0x71, 'ξ': 0x78,
           'ψ': 0x79, 'ζ': 0x7A}


def _octets_sonata(codes):
    """Encodage d'une police Sonata dans ce PDF : Mac ou Windows (celui qui fait des caractères fréquents des
    symboles connus), zone privée F0xx, ou « Symbol décalé » : certains PDF Finale montrent chaque octet bas
    comme le caractère Symbol de l'octet précédent (« ∀ » pour « # », « α » pour « b », « > » pour « ? »)."""
    def mac(u):
        try:
            return chr(u).encode('mac_roman')[0]
        except (UnicodeEncodeError, ValueError):
            return None

    def win(u):
        try:
            return chr(u).encode('cp1252')[0]
        except (UnicodeEncodeError, ValueError):
            return None
    total = Counter(codes)
    grecs = sum(n for u, n in total.items() if chr(u) in SYMBOLE)
    decale = grecs >= 3 and grecs > 0.03 * sum(total.values())
    frequents = (0xCF, 0xFA, 0x77, 0x26, 0x3F, 0x2E, 0xCE, 0xE4, 0xB7)

    def score(f):
        return sum(n for u, n in total.items() if f(u) in frequents)
    meilleur = mac if score(mac) >= score(win) else win
    autre = win if meilleur is mac else mac

    def decode(u):
        if 0xF000 <= u <= 0xF0FF:
            return u - 0xF000
        ch = chr(u)
        if decale:
            if ch in SYMBOLE:
                return SYMBOLE[ch] + 1
            if u < 0x80:
                return u + 1
            return mac(u)
        # encodage mêlé dans une même police (Finale : « œ » pour l'octet Mac 0xCF, mais « ú » pour l'octet 0xFA tel
        # quel) : l'octet qui donne un symbole connu l'emporte
        cands = [b for b in (meilleur(u), autre(u), u if u < 0x100 else None) if b is not None]
        return next((b for b in cands if b in SONATA), cands[0] if cands else None)
    return decode


# noms de glyphes (polices LilyPond / Emmentaler de MuseScore 3, ou noms « uniE0A4 ») -> SMuFL
NOMS = {'noteheads.s0': 0xE0A2, 'noteheads.s1': 0xE0A3, 'noteheads.s2': 0xE0A4, 'noteheads.sM1': 0xE0A0,
        'rests.0': 0xE4E3, 'rests.0o': 0xE4E3, 'rests.1': 0xE4E4, 'rests.1o': 0xE4E4, 'rests.2': 0xE4E5,
        'rests.3': 0xE4E6, 'rests.4': 0xE4E7, 'rests.5': 0xE4E8, 'rests.6': 0xE4E9, 'rests.M1': 0xE4E2,
        'flags.u3': 0xE240, 'flags.d3': 0xE241, 'flags.u4': 0xE242, 'flags.d4': 0xE243, 'flags.u5': 0xE244,
        'flags.d5': 0xE245, 'accidentals.sharp': 0xE262, 'accidentals.flat': 0xE260, 'accidentals.natural': 0xE261,
        'accidentals.doublesharp': 0xE263, 'accidentals.flatflat': 0xE264, 'dots.dot': POINT, 'clefs.G': 0xE050,
        'clefs.G_change': 0xE050, 'clefs.F': 0xE062, 'clefs.F_change': 0xE062, 'clefs.C': 0xE05C,
        'clefs.C_change': 0xE05C, 'timesig.C44': C_PLEIN, 'timesig.C22': C_BARRE, 'scripts.ufermata': 0xE4C0,
        'scripts.dfermata': 0xE4C1, 'noteheadBlack': 0xE0A4, 'noteheadHalf': 0xE0A3, 'noteheadWhole': 0xE0A2,
        **{n: 0xE080 + i for i, n in enumerate(['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven',
                                                 'eight', 'nine'])}}


def noms_glyphes(doc, page):
    """Noms des glyphes de chaque police intégrée (par numéro de glyphe), quand la police les conserve."""
    import io
    out = {}
    for xref, ext, typ, nom, *_ in page.get_fonts():
        base = nom.split('+')[-1]
        try:
            _, ext2, _, buf = doc.extract_font(xref)
        except Exception:  # noqa: BLE001
            continue
        if not buf:
            continue
        try:
            if ext2 == 'cff':
                from fontTools.cffLib import CFFFontSet
                cs = CFFFontSet()
                cs.decompile(io.BytesIO(buf), None)
                out[base] = list(cs[cs.fontNames[0]].charset)
            elif ext2 in ('ttf', 'otf'):
                from fontTools.ttLib import TTFont
                out[base] = TTFont(io.BytesIO(buf)).getGlyphOrder()
        except Exception:  # noqa: BLE001
            continue
    return out


def _par_nom(nom):
    if nom in NOMS:
        return NOMS[nom]
    m = re.fullmatch(r'uni([0-9A-F]{4})', nom or '')
    if m and int(m.group(1), 16) in SMUFL_UTILES:
        return int(m.group(1), 16)
    return None


class _Defaut(tuple):
    """Chiffrage par défaut, quand aucun n'a encore été gravé (musique sans mesure : psalmodie, Kyrie)."""


SANS_CHIFFRAGE = _Defaut((4, 4))


class Glyphe:
    __slots__ = ('c', 'x', 'y', 'w', 'taille', 'police', 'portee')

    def __init__(self, c, x, y, w, taille, police):
        self.c, self.x, self.y, self.w, self.taille, self.police = c, x, y, w, taille, police


def _echelle_tetes(rec):
    """Symboles reconnus à leur forme (leur taille nominale est inconnue) -> échelle(code, largeur en interlignes) :
    une tête noire ou blanche bien plus étroite que les autres de la page est une petite note (appoggiature)."""
    normales = {t: np.median(ls) for t in (0xE0A3, 0xE0A4) if (ls := [w / sp for c, _, _, w, sp, _ in rec if c == t])}
    return lambda code, largeur: min(1.0, largeur / normales[code]) if code in normales else 1.0


def glyphes_page(page, noms=None, polices_formes=None):
    """Symboles musicaux de la page, en codes SMuFL. Sans police musicale connue, les caractères des autres
    polices sont reconnus par leur dessin (module formes) ; les polices ainsi tenues pour musicales sont
    ajoutées à l'ensemble polices_formes (pour ne pas les lire comme paroles)."""
    noms = noms or {}
    masques = texte_pdf.caches(page)
    traces = [dict(t, chars=[c for c in t['chars'] if (t['seqno'], c[2][0], c[2][1], c[0]) not in masques])
              for t in texte_pdf.trace_texte(page)]
    par_police = defaultdict(list)
    for t in traces:
        par_police[t['font']].append(t)
    out, huits, lily = [], [], set()  # huits : petits 8 de clé octaviée (Sibelius) ; lily : polices de chiffres
    # texte de la page, hors chiffres isolés (les n-olets voisins d'une même ligne)
    textes = [(c[2][0], c[2][1]) for t in traces for c in t['chars'] if chr(c[0]).strip()
              and ''.join(chr(x[0]) for x in t['chars']).strip() not in tuple('3567')]
    for nom, ts in par_police.items():
        n = nom.lower().split('+')[-1]
        # polices annexes (symboles spéciaux, texte, accords, paroles) : pas des notes
        annexe = any(k in n for k in ('special', 'text', 'chord', 'lyric', 'figured', 'numeric', 'percussion',
                                      'expression', 'times'))
        sibelius = (m := ANNEXE_SIBELIUS.search(n)) and m[2]
        if sibelius == 'text' or any(k in n for k in ('ital', 'oblique', 'kursiv', 'tuplet')):
            # chiffre de n-olet en police de texte (Finale : Times gras italique ; Sibelius : Opus Text ; MuseScore :
            # italique, au nom parfois traduit : « FreeSerifItalique » ; LilyPond : « CenturySchL-Ital »), seul dans
            # son bloc. MuPDF coupe les noms de police à 31 caractères, préfixe de sous-ensemble compris :
            # « VVUUVF+TimesNewRomanPS-BoldItalicMT » de Finale arrive en « TimesNewRomanPS-BoldItal »
            for t in ts:
                ch = [c for c in t['chars'] if chr(c[0]).strip()]
                if len(ch) == 1 and chr(ch[0][0]) in '3567' and t['size'] < 14:
                    c = ch[0]
                    # pas d'autre texte sur la même ligne tout près (« Do4 - 3 » : chiffrage d'accord)
                    if any(abs(y - c[2][1]) < 1 and 0 < abs(x - c[2][0]) < 6 * t['size'] for x, y in textes):
                        continue
                    out.append(Glyphe(0xE880 + c[0] - 0x30, c[2][0], c[2][1], c[3][2] - c[3][0], t['size'], nom))
            continue
        sonata = any(k in n for k in POLICES_SONATA) and 'finalemaestro' not in n and not annexe
        if sibelius == 'special':
            # Sibelius range le point de prolongation dans sa police annexe (octet 0xAA, « ™ » en Mac Roman), et le
            # petit 8 de la clé de sol octaviée (octet 0xDC, « ‹ » en Mac Roman)
            for t in ts:
                for c in t['chars']:
                    if c[0] in (0xF0AA, 0xAA, 0x2122):
                        x0, _, x1, _ = c[3]
                        out.append(Glyphe(POINT, c[2][0], c[2][1], x1 - x0, t['size'], nom))
                    elif c[0] in (0xF0DC, 0xDC, 0x2039):
                        huits.append((c[2][0], c[2][1], t['size']))
            continue
        smufl = any(k in n for k in POLICES_SMUFL)
        # chiffres de chiffrage dans la police de chiffres de LilyPond (« feta-alphabet », « feta-nummer »), aussi
        # employée par MuseScore 3 avec le style Emmentaler : en ASCII, comme les autres lettres de la police (nuances)
        chiffres_lily = any(k in n for k in ('alphabet', 'nummer')) and any(k in n for k in ('feta', 'emmentaler'))
        if chiffres_lily:
            lily.add(nom)
        codes = [c[0] for t in ts for c in t['chars']]
        table = noms.get(nom.split('+')[-1])
        # noms de glyphes : seulement pour une vraie police musicale (pas les chiffres d'une police de texte)
        musicale = table is not None and any(str(x).startswith(('noteheads.', 'clefs.', 'rests.', 'flags.',
                                                                'noteheadBlack', 'uniE0A4')) for x in table)
        nommes = musicale and sum(1 for t in ts for c in t['chars']
                                  if c[1] < len(table) and _par_nom(table[c[1]]) is not None) > 3
        if not (sonata or smufl or nommes or chiffres_lily or any(0xE000 <= u <= 0xF8FF for u in codes)):
            continue
        decode = _octets_sonata(codes) if sonata else None
        for t in ts:
            for c in t['chars']:
                u = c[0]
                if nommes and (u == 0xFFFD or not (sonata or u in SMUFL_UTILES or u in MUSESCORE2)):
                    code = _par_nom(table[c[1]]) if c[1] < len(table) else None
                elif sonata:
                    b = decode(u)
                    code = SONATA.get(b) if b is not None else None
                elif u in MUSESCORE2 and u not in SMUFL_UTILES and 0xE100 <= u <= 0xE1DF:
                    code = MUSESCORE2[u]
                elif u in SMUFL_UTILES:
                    code = u
                elif 0x30 <= u <= 0x39 and (smufl or chiffres_lily):
                    code = 0xE080 + u - 0x30  # chiffres de chiffrage écrits en ASCII (MuseScore 2)
                else:
                    code = None
                if code is None:
                    continue
                x0, _, x1, _ = c[3]
                out.append(Glyphe(code, c[2][0], c[2][1], x1 - x0, t['size'], nom))
    # LilyPond écrit le petit 8 de la clé de sol octaviée dans sa police de texte (italique), seul dans son bloc et
    # bien plus petit que la clé : il compte comme le 8 de Sibelius, à l'échelle de la clé
    huits_texte = []
    for t in traces:
        ch = [c for c in t['chars'] if chr(c[0]).strip()]
        if len(ch) == 1 and chr(ch[0][0]) == '8':
            huits_texte.append((ch[0][2][0], ch[0][2][1], t['size']))
    for g in out:
        # clé de sol avec le petit 8 juste dessous : clé de sol octaviée (ténor)
        if g.c == 0xE050 and (
                any(abs(x - g.x) < 0.5 * s and 0.3 * s < y - g.y < 1.2 * s for x, y, s in huits)
                or any(t < 0.45 * g.taille and abs(x - g.x) < 0.5 * g.taille and 0.3 * g.taille < y - g.y < 1.2 * g.taille
                       for x, y, t in huits_texte)):
            g.c = 0xE052
    if not any(g.c in TETES for g in out):
        # aucune tête décodée, même dans une police au nom connu (encodage perdu) : tout passe par le dessin
        from . import formes
        tous = [(t['font'], c) for t in traces for c in t['chars']]
        rec, musicales = formes.reconnait_caracteres(page, tous, texte_pdf.portees_page(page))
        if not any(r[0] in TETES for r in rec):
            rec = formes.reconnait_contours(page, texte_pdf.traces(page), texte_pdf.portees_page(page))
        if any(r[0] in TETES for r in rec):
            # (les chiffres de chiffrage déjà lus exactement, police de chiffres de LilyPond, restent)
            exacts = [g for g in out if g.police in lily]
            echelle = _echelle_tetes(rec)
            out = [Glyphe(code, x, y, w, 4 * sp * echelle(code, w / sp), police) for code, x, y, w, sp, police in rec
                   if not (code in CHIFFRES and any(abs(g.x - x) < 0.5 * sp and abs(g.y - y) < 0.5 * sp for g in exacts))]
            out += exacts
        if polices_formes is not None:
            polices_formes.update(musicales)
    return _visibles(page, _sans_doublage(out))


def _visibles(page, gl):
    """Ne garde que les symboles réellement imprimés : certains PDF contiennent des notes masquées (portée
    cachée, découpage), absentes de l'image mais présentes dans le texte du PDF."""
    if not gl:
        return gl
    z = 3.0
    # interligne réel des portées (la taille nominale de certaines polices, MuseScore 2, est fausse)
    sps = [st.sp for st in texte_pdf.portees_page(page)]
    sp_page = float(np.median(sps)) if sps else None
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    out = []
    for g in gl:
        x0, x1 = int((g.x + 0.15 * max(g.w, 1)) * z), int((g.x + max(g.w, 1) * 0.85) * z) + 1
        y0, y1 = int((g.y - 1.0) * z), int((g.y + 1.0) * z) + 1
        if g.c in ENCRE_TETE:
            # part d'encre au-dessus et au-dessous du milieu de la tête, à l'écart des lignes de portée et des
            # hampes : une tête masquée (hors découpe d'une page placée…) posée sur une ligne n'y laisse rien
            sp = sp_page or g.taille / 4
            bandes = [(g.y - 0.38 * sp, g.y - 0.25 * sp), (g.y + 0.25 * sp, g.y + 0.38 * sp)]
            c0, c1 = int((g.x + 0.3 * g.w) * z), int((g.x + 0.7 * g.w) * z) + 1
            zone = np.concatenate([img[max(0, int(a * z)):max(0, int(b * z)) + 1, max(0, c0):min(pix.width, c1)].ravel()
                                   for a, b in bandes])
            if zone.size and (zone < 128).mean() > ENCRE_TETE[g.c]:
                out.append(g)
            continue
        if g.c in TETES or g.c == POINT:
            zone = img[max(0, y0):min(pix.height, y1), max(0, x0):min(pix.width, x1)]
        else:
            # autres symboles : leur dessin n'est pas centré sur l'origine, on regarde plus large
            h = int(g.taille * z)
            zone = img[max(0, int(g.y * z) - h):min(pix.height, int(g.y * z) + h), max(0, x0):min(pix.width, x1)]
        if zone.size == 0 or zone.min() < 140:
            out.append(g)
    # une tête creuse sous une tête pleine au même endroit ne se voit pas
    pleines = [g for g in out if g.c == 0xE0A4]
    return [g for g in out if g.c not in (0xE0A2, 0xE0A3) or not any(
        abs(p.x - g.x) < 0.3 * g.taille / 4 and abs(p.y - g.y) < 0.45 * g.taille / 4 for p in pleines)]


def _sans_doublage(gl):
    """Page imprimée deux fois (chaque symbole en double exact) : on ramène chaque symbole à son nombre réel.
    Les doubles isolés (unisson de deux voix, silences superposés) sont gardés."""
    groupes = defaultdict(list)
    for g in gl:
        groupes[(g.c, round(g.x * 4), round(g.y * 4))].append(g)
    tetes = [v for k, v in groupes.items() if k[0] in TETES]
    if not tetes:
        return gl
    doubles = sum(1 for v in tetes if len(v) >= 2) / len(tetes)
    if doubles < 0.6:
        return gl
    facteur = Counter(len(v) for v in tetes).most_common(1)[0][0]
    facteur = max(2, facteur) if facteur >= 2 else 2
    out = []
    for v in groupes.values():
        out += v[:max(1, round(len(v) / facteur))]
    return out


def _croissant(pts, n, sp):
    """Vrai si le polygone (sommets pts, n segments, tous droits) est une liaison aplatie : bien des petits traits, plus
    large que haut, mince partout, pointu aux deux bouts et bombé (ni une ligature, droite, ni une lettre)."""
    if len(pts) != n or n < 10:
        return False
    x0, x1 = min(p.x for p in pts), max(p.x for p in pts)
    y0, y1 = min(p.y for p in pts), max(p.y for p in pts)
    if x1 - x0 < 1.2 * sp or not 0.25 * sp < y1 - y0 < 2.5 * sp or x1 - x0 < 1.2 * (y1 - y0):
        return False
    milieux = []
    for part in (0.03, 0.25, 0.5, 0.75, 0.97):
        x = x0 + part * (x1 - x0)
        ys = [a.y + (b.y - a.y) * (x - a.x) / (b.x - a.x) for a, b in zip(pts, pts[1:] + pts[:1])
              if min(a.x, b.x) <= x < max(a.x, b.x)]
        if len(ys) != 2 or abs(ys[0] - ys[1]) > (0.6 if 0.1 < part < 0.9 else 0.3) * sp:
            return False
        milieux.append(sum(ys) / 2)
    return abs(milieux[2] - (milieux[0] + milieux[4]) / 2) > 0.12 * sp


def traits_page(page, sp):
    """Traits verticaux (hampes, barres), polygones pleins (ligatures), courbes (liaisons)."""
    verts, polys, courbes = [], [], []
    obliques = []  # traits non verticaux : une ligature peut être une pile de traits fins parallèles
    for d in texte_pdf.traces(page):
        it = d['items']
        for x in it:
            if x[0] == 'l' and abs(x[1].x - x[2].x) < 0.25 and abs(x[1].y - x[2].y) > 0.8 * sp:
                verts.append(((x[1].x + x[2].x) / 2, min(x[1].y, x[2].y), max(x[1].y, x[2].y)))
            elif x[0] == 'l' and d['type'] == 's' and abs(x[1].x - x[2].x) > 0.8 * sp                     and abs(x[1].y - x[2].y) < 0.6 * abs(x[1].x - x[2].x):
                a, b = (x[1], x[2]) if x[1].x < x[2].x else (x[2], x[1])
                ep = d.get('width') or 0
                if 0.25 * sp <= ep <= 0.9 * sp:
                    # ligature dessinée comme un trait épais
                    polys.append([pymupdf.Point(a.x, a.y - ep / 2), pymupdf.Point(b.x, b.y - ep / 2),
                                  pymupdf.Point(b.x, b.y + ep / 2), pymupdf.Point(a.x, a.y + ep / 2),
                                  pymupdf.Point(a.x, a.y - ep / 2)])
                else:
                    obliques.append((a.x, a.y, b.x, b.y))
            elif x[0] == 're':
                r = x[1]
                if r.width < 0.35 * sp and r.height > 0.8 * sp:
                    verts.append(((r.x0 + r.x1) / 2, r.y0, r.y1))
                elif 0.25 * sp < r.height < 0.9 * sp and r.width > 0.8 * sp and d.get('fill') is not None:
                    polys.append([pymupdf.Point(r.x0, r.y0), pymupdf.Point(r.x1, r.y0), pymupdf.Point(r.x1, r.y1),
                                  pymupdf.Point(r.x0, r.y1), pymupdf.Point(r.x0, r.y0)])
        if d.get('fill') is not None and it and all(x[0] == 'l' for x in it) and 3 <= len(it) <= 5:
            pts = [it[0][1]] + [x[2] for x in it]
            r = d['rect']
            if r.width < 0.35 * sp and r.height > 0.8 * sp:
                verts.append(((r.x0 + r.x1) / 2, r.y0, r.y1))
            elif r.width > 0.8 * sp and r.width < 60 * sp:
                # épaisseur verticale au milieu : une ligature fait environ un demi-interligne
                polys.append(pts)
        elif d.get('fill') is not None and it and any(x[0] == 'c' for x in it):
            r = d['rect']
            if r.height < 2.5 * sp and r.width > 0.8 * sp:
                courbes.append((r.x0, r.y0, r.x1, r.y1))
        elif d.get('fill') is not None and _croissant([x[1] for x in it if x[0] == 'l'], len(it), sp):
            r = d['rect']  # liaison aplatie en petits traits droits (Finale imprimé en PDF)
            courbes.append((r.x0, r.y0, r.x1, r.y1))
        elif d['type'] == 's' and any(x[0] == 'c' for x in it) and re.match(r'\s*\[\s*[\d.]', d.get('dashes') or ''):
            r = d['rect']
            if r.height < 2.5 * sp and r.width > 0.8 * sp:
                courbes.append((r.x0, r.y0, r.x1, r.y1, 'pointillé'))
    # piles de traits parallèles (même début, même fin) épaisses d'un demi-interligne environ : ligatures
    paquets = defaultdict(list)
    for x0, y0, x1, y1 in obliques:
        paquets[(round(x0 / (0.3 * sp)), round(x1 / (0.3 * sp)))].append((x0, y0, x1, y1))
    for segs in paquets.values():
        segs.sort(key=lambda v: (v[1] + v[3]) / 2)
        pile = [segs[0]]
        for v in segs[1:] + [None]:
            if v is not None and (v[1] + v[3]) / 2 - (pile[-1][1] + pile[-1][3]) / 2 < 0.2 * sp:
                pile.append(v)
                continue
            ep = (pile[-1][1] + pile[-1][3]) / 2 - (pile[0][1] + pile[0][3]) / 2
            if 0.25 * sp < ep < 0.9 * sp and len(pile) >= 3:
                h, b_ = pile[0], pile[-1]
                polys.append([pymupdf.Point(h[0], h[1]), pymupdf.Point(h[2], h[3]), pymupdf.Point(b_[2], b_[3]),
                              pymupdf.Point(b_[0], b_[1]), pymupdf.Point(h[0], h[1])])
            pile = [v] if v is not None else []
    verts += getattr(page, '_verts_glyphes', [])  # hampes et barres dessinées en caractères (module formes)
    polys += getattr(page, '_polys_glyphes', [])
    # un symbole dessiné en contours n'est pas une liaison
    boites = getattr(page, '_boites_glyphes', [])
    courbes = [c for c in courbes if not any(abs(c[0] - b[0]) < 0.5 and abs(c[1] - b[1]) < 0.5 for b in boites)]
    # un trait épais est parfois dessiné en plusieurs traits fins côte à côte : on les réunit
    verts.sort()
    fusion = []
    for x, y0, y1 in verts:
        reuni = False
        for i in range(len(fusion) - 1, -1, -1):
            fx, fy0, fy1, n = fusion[i]
            if x - fx > 0.3 * sp:
                break
            if abs(y0 - fy0) < 0.3 * sp and abs(y1 - fy1) < 0.3 * sp:
                fusion[i] = ((fx * n + x) / (n + 1), min(fy0, y0), max(fy1, y1), n + 1)
                reuni = True
                break
        if not reuni:
            fusion.append((x, y0, y1, 1))
    return [(x, y0, y1) for x, y0, y1, _ in fusion], polys, courbes


def _nb_ligatures(hampe, polys, sp):
    """Nombre de ligatures traversées par la hampe (une ligature faite de plusieurs morceaux compte une fois)."""
    x, y0, y1 = hampe
    niveaux = []
    for pts in polys:
        if pts[0] != pts[-1]:
            pts = list(pts) + [pts[0]]  # contour refermé (LilyPond donne quatre points seulement)
        xs = [p.x for p in pts]
        if not (min(xs) - 0.15 * sp <= x <= max(xs) + 0.15 * sp):
            continue
        ys = []
        for a, b in zip(pts, pts[1:]):
            if abs(b.x - a.x) > 0.01 and min(a.x, b.x) - 0.15 * sp <= x <= max(a.x, b.x) + 0.15 * sp:
                t = min(max((x - a.x) / (b.x - a.x), 0), 1)
                ys.append(a.y + t * (b.y - a.y))
        if len(ys) >= 2 and 0.2 * sp < max(ys) - min(ys) < 1.0 * sp and min(ys) <= y1 + 0.3 * sp                 and max(ys) >= y0 - 0.3 * sp:
            niveaux.append((min(ys) + max(ys)) / 2)
    niveaux.sort()
    return sum(1 for k, y in enumerate(niveaux) if k == 0 or y - niveaux[k - 1] > 0.45 * sp)


def _ligne_bas(cle):
    """Indice diatonique (octave*7 + degré) de la note de la ligne du bas, pour une clé (signe, ligne, octave)."""
    signe, ligne, octv = cle
    ref = {'G': 4 * 7 + 4, 'F': 3 * 7 + 3, 'C': 4 * 7 + 0}[signe]  # sol4, fa3, do4
    return ref - 2 * (ligne - 1) + 7 * octv


PAS = [0, 2, 4, 5, 7, 9, 11]


def _midi(dia, alt):
    o, s = divmod(dia, 7)
    return 12 * (o + 1) + PAS[s] + alt


# portée de ténor (« Ténor », « Ténors 1 », « Tenor », « Ten. », « T. ») : en clé de sol simple, elle sonne une octave
# plus bas (convention des partitions de chœur), comme une clé de sol octaviée
TENOR = re.compile(r"(?i)^(t[ée]n(or|ore|ori)?s?\.?|t\.?)(?=$|[\s\d(])")


def _cle_chantee(cle, nom):
    return (cle[0], cle[1], -1) if cle == ('G', 2, 0) and TENOR.match((nom or '').strip()) else cle


ORDRE_DIESES = (3, 0, 4, 1, 5, 2, 6)  # degrés de l'armure : fa do sol ré la mi si
ORDRE_BEMOLS = ORDRE_DIESES[::-1]  # si mi la ré sol do fa


def _changement_armure(malts, mo, st, dia0, a, arm, dia0_a=None):
    """Changement d'armure en cours de système, au début d'une mesure (après la double barre) : altérations serrées
    juste après la barre, avant la première note, dans l'ordre des armures (fa do sol… pour les dièses, si mi la…
    pour les bémols ; les bécarres d'annulation suivent l'ordre de l'ancienne armure). Renvoie la nouvelle armure (ou
    None) et les altérations qui restent accidentelles. dia0_a(x) : ligne du bas de la clé en vigueur à l'abscisse x
    (une armure gravée avant un changement de clé se lit dans l'ancienne clé)."""
    sp = st.sp
    tetes = [h for o in mo if o['kind'] == 'n' for h in o['heads']]
    premier = min([h.x for h in tetes] + [o['segx'] for o in mo if o['kind'] == 'r'], default=None)
    if premier is None:
        return None, malts
    suite = []
    # (les altérations loin de la portée, celles des noms d'accords, n'en font pas partie)
    for g in (g for g in malts if st.top - 1.2 * sp < g.y < st.bottom + 0.8 * sp):
        if g.x >= premier or (not suite and g.x - a > 2.5 * sp) or (suite and g.x - suite[-1].x > 1.8 * sp):
            break
        suite.append(g)

    def degre(g):
        return ((dia0_a(g.x) if dia0_a else dia0) + round((st.bottom - g.y) / (sp / 2))) % 7

    def dans_l_ordre(gs, ordre):
        d = [degre(g) for g in gs]
        return any(list(ordre[i:i + len(d)]) == d for i in range(8 - len(d)))

    def armure(gs):
        alts = [ALTERATIONS[g.c] for g in gs]
        nat = [g for g in gs if ALTERATIONS[g.c] == 0]
        sig = [g for g in gs if ALTERATIONS[g.c] != 0]
        bec = [x == 0 for x in alts]
        # bécarres puis dièses ou bémols (ou l'inverse), d'une seule sorte
        if any(abs(x) > 1 for x in alts) or len(set(alts) - {0}) > 1 or bec not in (sorted(bec), sorted(bec)[::-1]):
            return None
        if nat and not (dans_l_ordre(nat, ORDRE_DIESES) or dans_l_ordre(nat, ORDRE_BEMOLS)):
            return None
        if sig and [degre(g) for g in sig] != list((ORDRE_DIESES if alts[bec.index(False)] > 0 else ORDRE_BEMOLS)[:len(sig)]):
            return None
        if sig:
            return {degre(g): ALTERATIONS[g.c] for g in sig}
        return {d: v for d, v in arm.items() if d not in {degre(g) for g in nat}}
    for n in range(len(suite), 0, -1):
        nouvelle = armure(suite[:n])
        if nouvelle is None:
            continue
        # une ou deux altérations, chacune devant une note de même hauteur : accidentelles
        if n <= 2 and all(any(abs(h.y - g.y) < 0.3 * sp and 0 < h.x - g.x < 3.5 * sp for h in tetes) for g in suite[:n]):
            return None, malts
        return nouvelle, [g for g in malts if g not in suite[:n]]
    return None, malts


def systemes_page(portees, verts):
    """Regroupe les portées en systèmes : deux portées reliées par un trait vertical (accolade, début
    de système, barre traversante) sont du même système."""
    n = len(portees)
    parent = list(range(n))

    def racine(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for x, y0, y1 in verts:
        touchees = [i for i, p in enumerate(portees) if y0 <= p.bottom + 0.5 * p.sp and y1 >= p.top - 0.5 * p.sp
                    and p.x0 - 4 * p.sp <= x <= p.x1 + 1]
        # seuls comptent les traits qui couvrent l'intervalle entre deux portées voisines
        for a, b in zip(touchees, touchees[1:]):
            if b == a + 1 and y0 <= portees[a].bottom + 0.5 * portees[a].sp                     and y1 >= portees[b].top - 0.5 * portees[b].sp:
                parent[racine(b)] = racine(a)
    groupes = defaultdict(list)
    for i in range(n):
        groupes[racine(i)].append(i)
    return [sorted(g) for g in sorted(groupes.values(), key=min)]


ACCOLADE_TAILLE = 9  # interlignes : une accolade écrite en caractère est agrandie à la hauteur de ses portées


def _contour(d, n=8):
    """Points du contour d'un tracé (courbes échantillonnées : leurs points de contrôle débordent du dessin)."""
    out = []
    for x in d['items']:
        if x[0] == 'l':
            out += [(x[1].x, x[1].y), (x[2].x, x[2].y)]
        elif x[0] == 'c':
            a, b, c, e = x[1:5]
            for k in range(n + 1):
                t = k / n
                u, v, w, z = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
                out.append((u * a.x + v * b.x + w * c.x + z * e.x, u * a.y + v * b.y + w * c.y + z * e.y))
    return out


def _pointe_au_milieu(pts):
    """Forme d'accolade « { » : une pointe à gauche, à mi-hauteur, et des bouts repliés à droite. Un crochet « [ » a son
    trait droit à gauche jusqu'aux deux bouts. (Le ventre d'une accolade de MuseScore 2 va aussi loin que sa pointe, celui
    d'une accolade de Finale en polygones la dépasse un peu.)"""
    y0, y1 = min(y for _, y in pts), max(y for _, y in pts)
    x0, x1 = min(x for x, _ in pts), max(x for x, _ in pts)
    if y1 <= y0:
        return False
    pointe = [(y - y0) / (y1 - y0) for x, y in pts if x < x0 + 0.1 * (x1 - x0)]
    return all(0.04 < h < 0.96 for h in pointe) and any(
        x < x0 + 0.2 * (x1 - x0) and 0.45 < (y - y0) / (y1 - y0) < 0.55 for x, y in pts)


def accolades_page(page, portees):
    """Rangs des portées réunies par une accolade « { » (piano, orgue ; ou chœur sur deux portées), dessinée à gauche
    des portées, du haut de la première au bas de la dernière.

    Elle est écrite en un caractère géant (MuseScore, Sibelius), ou dessinée d'un tracé (MuseScore 2) ou de deux moitiés
    (Finale)."""
    if len(portees) < 2:
        return set()
    out = set()

    def pose(x0, x1, y0, y1, haut_sur=True):
        c = [i for i, p in enumerate(portees) if p.x0 - 6 * p.sp < x0 < p.x0 and x1 < p.x0 + p.sp]
        a = min(c, key=lambda i: abs(portees[i].top - y0), default=None)
        if haut_sur and a is not None and abs(portees[a].top - y0) > 1.6 * portees[a].sp:
            return
        b = next((i for i in c if abs(portees[i].bottom - y1) < 1.6 * portees[i].sp), None)
        if a is not None and b is not None and a < b:
            out.update(range(a, b + 1))
    sp = float(np.median([p.sp for p in portees]))
    for t in texte_pdf.trace_texte(page):
        if t['size'] > ACCOLADE_TAILLE * sp:
            for c in t['chars']:
                x, y = c[2]
                if not chr(c[0]).isalnum() and not chr(c[0]).isspace():
                    # (MuseScore étire le caractère : son pied est exact, son sommet approché)
                    pose(x, x, y - t['size'], y, haut_sur=False)
    gauche = max(p.x0 for p in portees) + sp
    formes_ = []
    for d in texte_pdf.traces(page):
        r = d['rect']
        if d.get('fill') is None or r.height < 3 * sp or r.x0 > gauche or len(d['items']) < 2:
            continue
        pts = _contour(d)
        if pts and max(x for x, _ in pts) - min(x for x, _ in pts) < 4 * sp:
            formes_.append(pts)
    # moitiés d'une même accolade : l'une sous l'autre, de même hauteur, elles se touchent à la pointe
    for i, a in enumerate(formes_):
        for b in [None] + formes_[:i] + formes_[i + 1:]:
            pts = a + (b or [])
            ya, yb = [y for _, y in a], [y for _, y in b or a]
            if b is not None and not (abs(max(ya) - min(yb)) < 0.5 * sp and abs(
                    (max(ya) - min(ya)) - (max(yb) - min(yb))) < sp):
                continue
            if _pointe_au_milieu(pts):
                pose(min(x for x, _ in pts), max(x for x, _ in pts), min(y for _, y in pts), max(y for _, y in pts))
    return out


TESSITURES = re.compile(r'\b(vocal )?(ranges?|ambitus|tessitures?|[ée]tendues?|stimmumfang|umfang|estensione)\b', re.I)


def _tessitures(st, gl, verts, syl, mots):
    """Portée seule, avant la musique, qui montre l'étendue des voix (« Ranges: Soprano, Alto… ») : sans chiffrage, sans
    silence ni paroles, et entre deux barres rien que deux notes, la plus grave et la plus aiguë. Des têtes noires sans
    hampe suffisent à la reconnaître ; écrites autrement (rondes, noires), il faut le mot « Ranges » ou « Ambitus »
    au-dessus ou à gauche."""
    sp = st.sp
    sg = [g for g in gl if st.x0 - sp < g.x < st.x1 + sp and st.top - 7 * sp < g.y < st.bottom + 7 * sp]
    tetes = [g for g in sg if g.c in TETES]
    if not tetes or any(g.c in SILENCES or g.c in CHIFFRES or g.c in (C_BARRE, C_PLEIN) for g in sg):
        return False
    if any(st.x0 < x['x'] < st.x1 and st.bottom < x['y'] < st.bottom + 5.5 * sp for x in syl):
        return False
    barres = [x for x, y0, y1 in verts if y0 < st.top + 0.3 * sp and y1 > st.bottom - 0.3 * sp
              and not any(h.x - 0.3 * sp <= x <= h.x + h.w + 0.3 * sp for h in tetes)]
    bornes = [st.x0] + sorted(b for b in barres if st.x0 + sp < b < st.x1 - sp) + [st.x1]
    for a, b in zip(bornes, bornes[1:]):
        xs = sorted(g.x for g in tetes if a - 0.5 * sp < g.x < b)
        # (des têtes à la même place : une note facultative au-dessus de l'autre)
        n = sum(1 for i, x in enumerate(xs) if not i or x - xs[i - 1] > 0.5 * sp)
        if n not in (0, 2) and b - a > 2 * sp:
            return False
    hampes = any(y1 - y0 > 2 * sp and h.x - 0.3 * sp <= x <= h.x + h.w + 0.3 * sp and y0 - 0.7 * sp < h.y < y1 + 0.7 * sp
                 for x, y0, y1 in verts for h in tetes)
    if not hampes and all(TETES[g.c] == 1 for g in tetes):
        return True
    return any(TESSITURES.search(m[4]) for m in mots if m[0] < st.x1 and st.top - 9 * sp < (m[1] + m[3]) / 2 < st.bottom + sp)


RANGS_PUPITRES = {'Soprano': (0, 'G'), 'S/A': (1, 'G'), 'Alto': (2, 'G'), 'Ténor': (3, ''), 'T/B': (4, 'F'), 'Basse': (5, 'F')}


def _noms_au_dessus(sst, mots, cles):
    """Pupitres écrits au-dessus du début des portées (« SA » et « TB », « S », « A », « T », « B » des éditions chorales
    américaines), par portée ; None pour les autres.

    Une lettre seule peut être un accord, un repère ou une syllabe de la portée du dessus : il faut au moins deux
    portées nommées dans le système, de noms différents, dans l'ordre des voix et avec leurs clés."""
    out = []
    for k, st in enumerate(sst):
        haut = max(st.top - 6 * st.sp, sst[k - 1].bottom if k else 0)
        noms = {etiquettes.pupitre(m[4]) for m in mots if st.x0 - 2 * st.sp < m[0] < st.x0 + 12 * st.sp
                and haut < (m[1] + m[3]) / 2 < st.top - 0.5 * st.sp and re.match(r'[^\W\d_]', m[4])}
        noms = [n for n in noms if n in RANGS_PUPITRES and (cles[k] or '').startswith(RANGS_PUPITRES[n][1])]
        out.append(noms[0] if len(noms) == 1 else None)
    rangs = [RANGS_PUPITRES[n][0] for n in out if n]
    if len(rangs) < 2 or any(b <= a for a, b in zip(rangs, rangs[1:])):
        return [None] * len(sst)
    return out


def lit(chemin):
    """Lit le PDF : renvoie le modèle de lecture.lire (mesures, portées, alertes) ou None si illisible ainsi.

    ¢ vaut 2/2 d'ordinaire, mais 4/2 (une brève par mesure) dans les éditions de musique ancienne : quand ¢ est gravé et
    que la lecture a des mesures fausses, la partition est relue en 4/2 et on garde la lecture aux moins de mesures
    fausses."""
    vus = []
    r = _lit(chemin, (2, 2), vus)
    if r is not None and vus and r['alertes']:
        r2 = _lit(chemin, (4, 2), [])
        if r2 is not None and _part_fausse(r2) < _part_fausse(r):
            return r2
    return r


def _part_fausse(r):
    fausses = {(a['mesure'], a['portee']) for a in r['alertes'] if a.get('mesure')}
    return len(fausses) / max(1, len(r['mesures']) * max(1, len(r['parties'])))


def _lit(chemin, c_barre, vus):
    """Lecture de `lit`, ¢ valant `c_barre` ; `vus` reçoit un élément quand un ¢ est lu."""
    doc = pymupdf.open(str(chemin))  # refermé à la fin : sous Windows, un PDF ouvert ne peut être supprimé
    mesures, alertes = [], []
    parties = []  # {'nom', 'cle', 'notes', 'silences', 'etiquette'}
    qdebut = F(0)
    chiffrage = SANS_CHIFFRAGE
    tempos = []
    cles_courantes = {}
    armures = {}
    dernieres_alt = defaultdict(dict)
    lus = tetes_vues = 0
    formes = {}  # portées d'un système (sous une accolade ou non) -> pupitres associés
    a_part = False  # une accolade a été vue à côté d'autres portées : c'est celle d'un clavier
    etat_voix = {}  # texte d'un pupitre nommé qui continue au système suivant (voix_paroles.nomme)
    titre_cc = False  # « Contrechants » est écrit quelque part (_contrechants)
    reports = {}  # partie -> durée de la note qui enjambe la dernière barre du système précédent (Mensurstrich)
    with doc:
        for pno, page in enumerate(doc):
            cession.cede()  # site : la page reçoit ses réponses pendant la lecture (moteur.cession)
            portees = texte_pdf.portees_page(page)
            if not portees:
                continue
            sp = float(np.median([p.sp for p in portees]))
            musicales = set()
            cession.cede()
            gl = glyphes_page(page, noms_glyphes(doc, page), musicales)
            cession.cede()
            if not any(g.c in TETES for g in gl):
                continue
            lus += 1
            tetes_vues += sum(1 for g in gl if g.c in TETES)
            verts, polys, courbes = traits_page(page, sp)
            cession.cede()
            syl = texte_pdf.syllabes_page(page, musicales)
            cession.cede()
            mots = page.get_text('words')
            # taille des têtes par interligne : une portée en petit corps (orgue, piano réduit) a des têtes plus
            # petites qui ne sont pas des petites notes
            taille_tetes = np.median([g.taille for g in gl if g.c in TETES]) / sp
            _portees_glyphes(gl, portees, _lignes_supp(page, sp))
            accolades = accolades_page(page, portees)
            for gsys in systemes_page(portees, verts):
                cession.cede()
                acc = tuple(i in accolades for i in gsys)
                a_part = a_part or len(set(acc)) > 1
                sst = [portees[i] for i in gsys]
                gl_sys = [g for g in gl if g.portee in gsys]
                if not mesures and all(_tessitures(st, [g for g in gl if g.portee == i], verts, syl, mots) for i, st in zip(gsys, sst)):
                    tetes_vues -= sum(1 for g in gl_sys if g.c in TETES)
                    continue
                # étiquettes (texte à gauche des portées)
                etiq = []
                for st in sst:
                    w = [m for m in mots if m[2] < st.x0 - 1 and st.top - st.sp < (m[1] + m[3]) / 2 < st.bottom + st.sp]
                    e = ' '.join(m[4] for m in sorted(w, key=lambda m: (round(m[3]), m[0])))
                    etiq.append(e if re.search(r'[^\W_]', e) else None)  # un signe seul (accolade) n'est pas un nom
                if not any(etiq):
                    etiq = _noms_au_dessus(sst, mots, [_cle_systeme(st, gl)[0] for st in sst])
                titre_cc = titre_cc or any(contrechants.TITRE.match(m[4]) for m in mots)
                if titre_cc:
                    etiq = _contrechants(sst, etiq, mots) or etiq
                # (une accolade ne sépare les portées que dans une pièce où elle côtoie d'autres portées)
                forme = acc if a_part else len(sst)
                if not any(etiq) and forme in formes:
                    idx = formes[forme]
                elif a_part:
                    idx = _associe_accolades(parties, sst, etiq, gl, acc)
                else:
                    idx = _associe_parties(parties, sst, etiq, gl)
                    for k, x in zip(idx, acc):
                        parties[k].setdefault('accolade', x)
                formes[forme] = idx
                r = _systeme(pno, sst, idx, gl_sys, verts, polys, courbes, syl, taille_tetes, parties, mesures, qdebut,
                             chiffrage, cles_courantes, armures, dernieres_alt, alertes, page, gsys, c_barre, vus,
                             reports, etat_voix)
                if r is None:
                    continue
                qdebut, chiffrage, tps = r
                tempos += tps
    if not lus or not mesures:
        return None
    # mesures sans aucune voix juste : la lecture vectorielle n'est pas fiable pour ce document
    return {'mesures': mesures, 'parties': parties, 'alertes': alertes, 'tempos': tempos, 'tetes_vues': tetes_vues,
            'a_part': a_part}


def _contrechants(sst, etiq, mots):
    """Noms « Contrechant 1 », « Contrechant 2 »… des portées du haut du système qui ne portent que leur numéro, à gauche ou
    au-dessus de leur début (souvent dans un rond), dans une partition où le mot « Contrechants » est écrit. Il faut au moins
    deux numéros qui se suivent depuis 1, et le chœur en dessous : un chiffre seul est un numéro de mesure. Sinon None."""
    noms = []
    for k, st in enumerate(sst):
        n = len(noms) + 1
        ici = contrechants.NUMERO.fullmatch(etiq[k]) if etiq[k] else None
        if not etiq[k]:
            haut = max(st.top - 6 * st.sp, sst[k - 1].bottom if k else 0)
            ici = next((x for m in mots if (x := contrechants.NUMERO.fullmatch(m[4])) and int(x[1]) == n
                        and st.x0 - 3 * st.sp < m[0] < st.x0 + 8 * st.sp
                        and haut < (m[1] + m[3]) / 2 < st.top - 0.5 * st.sp), None)
        if not ici or int(ici[1]) != n:
            break
        noms.append(f'Contrechant {n}')
    if not 2 <= len(noms) < len(sst):
        return None
    return noms + etiq[len(noms):]


def _noms_abreges(parties, etiq, cles):
    """Deuxième système d'un conducteur, mêmes portées et mêmes clés, où tous les noms sont abrégés, même d'une façon
    imprévue (« Kl. 1 Bb » pour « Bb-Klarinette 1 ») : sans quoi « B. », la basse du chœur, irait à cette clarinette."""
    if len(etiq) != len(parties) or not any(etiq) or any(p['cle'] and c and p['cle'][0] != c for p, c in zip(parties, cles)):
        return False
    if any(len(p['etiquettes']) > 1 or bool(p['etiquettes']) != bool(e) or e in p['etiquettes'] for p, e in zip(parties, etiq)):
        return False
    # un nom qui désigne une autre partie, et pas celle de son rang : les portées ont changé d'ordre
    return any(e and _abrev(e, p['nom']) for p, e in zip(parties, etiq)) and not any(
        e and not _abrev(e, p['nom']) and any(_abrev(e, q['nom']) for q in parties) for p, e in zip(parties, etiq))


def _associe_accolades(parties, sst, etiq, gl, acc):
    """_associe_parties, les portées sous une accolade (le clavier) et les autres (le chœur) rangées chacune entre
    elles : sans quoi, dans un système où une partie du chœur se tait et n'est pas gravée, les voix qui restent
    prennent les portées du piano."""
    idx = [None] * len(sst)
    for sous in (False, True):
        ks = [k for k, a in enumerate(acc) if a == sous]
        rangs = [i for i, p in enumerate(parties) if bool(p.get('accolade')) == sous]
        siennes = [parties[i] for i in rangs]
        if not ks:
            continue
        if sous and len(ks) == len(rangs):
            r = range(len(ks))  # (une main du piano change souvent de clé)
        else:
            r = _associe_parties(siennes, [sst[k] for k in ks], [etiq[k] for k in ks], gl, clavier=sous)
        for k, j in zip(ks, r):
            idx[k] = siennes[j]
    for k, p in enumerate(idx):  # portées nouvelles, dans l'ordre du système
        i = next((i for i, q in enumerate(parties) if q is p), None)
        if i is None:
            i = len(parties)
            p['accolade'] = acc[k]
            if not p['etiquettes']:
                p['nom'] = f'Portée {i + 1}'
            parties.append(p)
        idx[k] = i
    return idx


def _serre_qui_s_ouvre(parties, etiq, cles, octaves):
    """Vrai si un chœur serré sur deux portées (S/A et T/B, nommées ou chargées d'accords) passe, sans rien écrire dans
    la marge, à une portée par pupitre : sol, sol, puis les ténors (sol octaviée ou fa) et les basses en fa.

    Sans la clé des ténors, quatre portées peuvent être trois voix de femmes et les hommes : rien n'est alors déduit."""
    if len(parties) != 2 or len(cles) != 4 or any(etiq) or [(p['cle'] or '')[:1] for p in parties] != ['G', 'F']:
        return False
    if cles[:2] != ['G', 'G'] or any(octaves[:2]) or cles[3] != 'F' or not (cles[2] == 'F' or cles[2] == 'G' and octaves[2]):
        return False
    noms = [etiquettes.pupitre(p['nom']) if p['etiquettes'] else None for p in parties]
    if any(noms):
        return noms == ['S/A', 'T/B']

    def accords(p):
        t = defaultdict(set)
        for n in p['notes']:
            t[n['t']].add(n['pitch'])
        return sum(len(v) > 1 for v in t.values()) > 0.2 * max(1, len(t))
    return all(accords(p) for p in parties)


def _associe_parties(parties, sst, etiq, gl, clavier=False):
    """Associe chaque portée du système à une partie (pupitre) : même nombre de portées -> dans l'ordre ;
    sinon par l'étiquette ; une portée sans correspondance devient une nouvelle partie."""
    if not parties:
        for i, st in enumerate(sst):
            parties.append({'nom': etiq[i] or f'Portée {i + 1}', 'etiquettes': {etiq[i]} if etiq[i] else set(),
                            'notes': [], 'silences': [], 'cle': None})
        return list(range(len(sst)))
    cles_sys, octaves = [], []
    for st in sst:
        cle = _cle_systeme(st, gl)
        cles_sys.append(cle[0])
        octaves.append(cle[1] == -1)
    if not clavier and _serre_qui_s_ouvre(parties, etiq, cles_sys, octaves):
        # (la suite S/A -> Soprano et Alto, T/B -> Ténor et Basse est faite par lignes._suites : une piste par pupitre)
        for nom in ('Soprano', 'Alto', 'Ténor', 'Basse'):
            parties.append({'nom': nom, 'etiquettes': {nom}, 'notes': [], 'silences': [], 'cle': None})
        return [2, 3, 4, 5]
    # même nombre de portées : dans l'ordre, sauf si une étiquette en contredit le nom (une étiquette sans lettre,
    # « 5 » pour « Quinto », ne contredit rien ; une étiquette portée par deux portées du système non plus : « T » pour
    # le chantre et pour le ténor ne désigne aucune des deux)
    if len(sst) == len(parties) and not any(e and re.search(r'[^\W\d_]', e) and etiq.count(e) == 1
                                            and parties[i]['etiquettes']
                                            and e not in parties[i]['etiquettes'] and not _abrev(e, parties[i]['nom'])
                                            for i, e in enumerate(etiq)) or _noms_abreges(parties, etiq, cles_sys):
        for i, e in enumerate(etiq):
            if e:
                parties[i]['etiquettes'].add(e)
        return list(range(len(sst)))
    # système plus fourni que les précédents (introduction à une seule portée, puis tout le chœur) : les portées
    # sans étiquette rejoignent, dans l'ordre, le pupitre de même clé
    plus = len(sst) > len(parties)
    # système moins fourni et sans étiquettes (portée d'orgue ou de piano masquée quand elle se tait) : chaque portée
    # rejoint, dans l'ordre, le pupitre suivant de même clé
    moins = len(sst) < len(parties) and not any(etiq)
    ecrits = {etiquettes.pupitre(x) for x in etiq + [p['nom'] for p in parties] if x}

    def seul(a, b):
        # « S » n'est pas « S/A » quand « A » a aussi sa portée : la partition passe de deux portées à quatre
        duo = {'S/A': {'Soprano', 'Alto'}, 'T/B': {'Ténor', 'Basse'}}.get(etiquettes.pupitre(b), set())
        return etiquettes.pupitre(a) in duo and duo <= ecrits

    def nomme(e, p):
        return e in p['etiquettes'] or _abrev(e, p['nom']) and not (seul(e, p['nom']) or seul(p['nom'], e))
    # deux portées de même étiquette (« S. » d'un groupe de solistes au-dessus des sopranes) : le pupitre va à celle
    # que suit la portée du pupitre suivant
    pris = {}
    for k, p in enumerate(parties):
        cands = [i for i, e in enumerate(etiq) if e and i not in pris.values() and nomme(e, p)]
        if cands:
            suite = [i for i in cands if i + 1 < len(etiq) and etiq[i + 1] and k + 1 < len(parties)
                     and nomme(etiq[i + 1], parties[k + 1])]
            pris[k] = (suite or cands)[0]
    pris = {i: k for k, i in pris.items()}
    n0 = len(parties)
    idx = []
    for i, e in enumerate(etiq):
        j = pris.get(i)
        if j is None and not e and cles_sys[i]:
            # portée sans étiquette : un système plus fourni que les précédents la rattache au pupitre de même clé ;
            # sinon, une partie d'accompagnement (sans étiquette ni paroles : le piano, qui n'a de nom qu'au premier
            # système, ou pas du tout) de même clé
            cands = [k for k, p in enumerate(parties[:n0]) if k not in idx and k not in pris.values()
                     and p['cle'] and p['cle'][0] == cles_sys[i]
                     and (plus or moins or not p['etiquettes'] and _sans_paroles(p))]
            if moins:
                # après la portée précédente (parmi les parties déjà ouvertes) : l'ordre reste
                cands = [k for k in cands if k > max((x for x in idx if x < n0), default=-1)]
                # une partie d'accompagnement déjà ouverte (piano sans nom ni paroles) passe avant les pupitres
                # chantés : le piano qui reste seul garde ses portées
                acc = [k for k in cands if not parties[k]['etiquettes'] and _sans_paroles(parties[k])]
                cands = acc or cands
                # la clé de sol octaviée des ténors, restés seuls avec les basses, n'est pas celle des sopranes
                cands = [k for k in cands if parties[k]['cle'].endswith('8b') == octaves[i]] or cands
            j = min(cands) if cands else None
        if j is None:
            parties.append({'nom': e or f'Portée {len(parties) + 1}', 'etiquettes': {e} if e else set(),
                            'notes': [], 'silences': [], 'cle': None})
            j = len(parties) - 1
        idx.append(j)
    return idx


def _cle_systeme(st, gl):
    """(signe, octave) de la clé au début d'une portée ; signe None si elle n'en a pas."""
    bande = [g for g in gl if st.top - 2 * st.sp < g.y < st.bottom + 2 * st.sp]
    c = [g for g in bande if g.c in CLES and g.x < st.x0 + 8 * st.sp]
    return CLES[_cle_debut(c, bande, st).c] if c else (None, 0)


def _cle_debut(cles, glyphes, st):
    """Clé de début de portée : la plus à gauche, ou la dernière d'une suite de clés côte à côte sans note ni silence
    entre elles (clé d'origine de l'incipit d'une édition de musique ancienne, aussitôt suivie de la clé moderne : elle
    ne vaut pour aucune note). Une clé posée sur une autre (copie de la page décalée, InDesign) ou hors de sa ligne (G
    sur la 2e, F sur la 4e, C sur une ligne : un signe de renvoi au-dessus de la portée) n'en suit pas une."""
    cles = sorted(cles, key=lambda g: g.x)
    cle = cles[0]
    for g in cles[1:]:
        signe, ligne = CLES[g.c][0], (st.bottom - g.y) / st.sp
        if g.x < cle.x + 0.8 * cle.w or not ((signe == 'G' and abs(ligne - 1) < 0.3) or (
                signe == 'F' and abs(ligne - 3) < 0.3) or (signe == 'C' and abs(ligne - round(ligne)) < 0.2
                                                          and 0 <= round(ligne) <= 4)):
            continue
        if any(cle.x < t.x < g.x for t in glyphes if t.c in TETES or t.c in SILENCES):
            break
        cle = g
    return cle


def _sans_paroles(partie):
    return sum(1 for n in partie['notes'] if n.get('paroles')) < 0.1 * max(1, len(partie['notes']))


def _abrev(court, long):
    a = re.sub(r'[^a-zà-ÿ]', '', court.lower())
    b = re.sub(r'[^a-zà-ÿ]', '', long.lower())
    if a and b and (b.startswith(a) or a.startswith(b)):
        return True
    # initiales d'un nom de plusieurs pupitres (« A. T. », « A&T » pour « Alti et Ténors ») : chaque morceau commence
    # un mot du nom, dans l'ordre, la conjonction mise à part
    morceaux = re.findall(r'[a-zà-ÿ]+', court.lower())
    mots = [m for m in re.findall(r'[a-zà-ÿ]+', long.lower()) if m not in ('et', 'and', 'und', 'e', 'y')]
    if len(morceaux) == 1 and len(mots) >= 2 and len(a) == len(mots):
        # initiales collées (« BC » pour « Basso Continuo ») : une lettre par mot, dans l'ordre
        morceaux = list(a)
    return len(morceaux) >= 2 and len(morceaux) == len(mots) and all(w.startswith(m) for m, w in zip(morceaux, mots))


def _seconde(x, y, sp):
    """Deux voix à la seconde : la tête de la seconde voix est décalée juste à droite (après le point d'une note
    pointée), à un demi-interligne de hauteur ; une ligne simple n'a jamais deux notes aussi serrées."""
    if x['kind'] != 'n' or y['kind'] != 'n':
        return False
    ecart = (2.4 if x['dur'].numerator == 3 else 1.6) * sp
    return y['segx'] - x['segx'] < ecart and any(abs(abs(h.y - g.y) - sp / 2) < 0.2 * sp
                                                 for h in x.get('heads', []) for g in y.get('heads', []))


def _systeme(pno, sst, idx, gl, verts, polys, courbes, syl, taille_tetes, parties, mesures, qdebut, chiffrage,
             cles_courantes, armures, dernieres_alt, alertes, page, gsys=None, c_barre=(2, 2), vus=None,
             reports=None, etat_voix=None):
    sp = float(np.median([s.sp for s in sst]))
    haut, bas = sst[0].top - 7 * sp, sst[-1].bottom + 7 * sp
    # portée de référence (barres, mesures, chiffrages) : la première, sauf si une autre va nettement plus loin (portée
    # du célébrant qui s'arrête au bout de quelques mesures, le chœur continuant seul)
    st0 = max(sst, key=lambda s: s.x1) if max(s.x1 for s in sst) > sst[0].x1 + 2 * sp else sst[0]
    k0 = sst.index(st0)
    sg = [g for g in gl if haut < g.y < bas and sst[0].x0 - 3 * sp < g.x < st0.x1 + sp]

    def portee_de(y):
        return min(range(len(sst)), key=lambda k: abs(y - (sst[k].top + sst[k].bottom) / 2))

    def portee_g(g):
        # portée donnée par la page (lignes supplémentaires, symbole qui suit sa tête), sinon la plus proche
        return gsys.index(g.portee) if gsys is not None and getattr(g, 'portee', None) in gsys else portee_de(g.y)

    def alerte(msg, k=None):
        alertes.append({'mesure': None, 'portee': idx[k] if k is not None else None, 'page': pno + 1, 'texte': msg})

    # --- barres de mesure : traits qui couvrent toute la portée de référence, sans tête accrochée -------
    # têtes loin hors de la portée sans ligne supplémentaire : rythme écrit en indication (« Tambour : ♩ ♩ »)
    supp = _lignes_supp(page, sp)
    tempos_ecrits = [g for g in sg if g.c in MESURE_TEMPO]
    def hors(g):
        st = sst[portee_g(g)]
        # « blanche = ronde pointée » (changement de mesure) : la seconde figure, en petit, n'est pas une note
        if g.y < st.top - 0.3 * sp and g.taille < 0.9 * taille_tetes * sp and any(
                0 < g.x - q.x < 6 * sp and abs(g.y - q.y) < sp for q in tempos_ecrits):
            return True
        if st.top - 1.2 * sp <= g.y <= st.bottom + 1.2 * sp:
            return False
        # une note hors de la portée est sur une ligne supplémentaire ou à un demi-interligne d'elle
        return not any(x0 < g.x + g.w and x1 > g.x and abs(y - g.y) <= 0.65 * sp for x0, x1, y in supp)
    sg = [g for g in sg if not (g.c in TETES and hors(g))]
    tetes = [g for g in sg if g.c in TETES]
    barres = []

    def accroche_a(x, y0, y1):
        # (la queue d'une longue descend jusqu'au bas des barres de côté de la brève, un interligne sous son milieu)
        return any(min(abs(h.y - y0), abs(h.y - y1)) < (1.1 if h.c == 0xE0A0 else 0.7) * sp for h in tetes
                   if h.x - 0.3 * sp <= x <= h.x + h.w + 0.3 * sp)
    for x, y0, y1 in verts:
        if y0 <= st0.top + 0.25 * sp and y1 >= st0.bottom - 0.25 * sp and st0.x0 - 0.5 <= x <= st0.x1 + 0.5:
            accroche = accroche_a(x, y0, y1)
            # trait qui traverse toutes les portées du système à cette abscisse : une barre, même collée à une note ;
            # mais des hampes d'accords larges, alignées d'une portée à l'autre et chacune accrochée à une tête, n'en
            # sont pas une
            couvrants = [[v for v in verts if abs(v[0] - x) < 0.4 and v[1] <= st.top + 0.25 * sp
                          and v[2] >= st.bottom - 0.25 * sp] for st in sst]
            # (un trait qui couvre plusieurs portées n'est pas une hampe, même touché par une tête)
            def hampe(v):
                return accroche_a(*v) and sum(1 for s in sst if v[1] <= s.top + 0.25 * sp and v[2] >= s.bottom - 0.25 * sp) == 1
            partout = len(sst) > 1 and all(couvrants) and any(not hampe(v) for c in couvrants for v in c)
            if not accroche or partout:
                barres.append(x)
    # barre « Mensurstrich » (éditions de musique ancienne) : tracée seulement entre les portées, de la ligne du bas de
    # l'une à la ligne du haut de la suivante, dans tous les intervalles du système à la même abscisse
    mensur = False
    if len(sst) >= 2:
        entre = defaultdict(set)
        for x, y0, y1 in verts:
            for k, (s1, s2) in enumerate(zip(sst, sst[1:])):
                if abs(y0 - s1.bottom) < 0.3 * sp and abs(y1 - s2.top) < 0.3 * sp and st0.x0 - 0.5 <= x <= st0.x1 + 0.5:
                    entre[round(x, 1)].add(k)
        for x in entre:
            if len(set().union(*(ks for x2, ks in entre.items() if abs(x2 - x) < 0.4))) == len(sst) - 1:
                barres.append(x)
                mensur = True
    barres = sorted(set(round(b, 1) for b in barres))
    # signe de reprise : deux points l'un au-dessus de l'autre collés à une barre, pas des points de durée
    points = [g for g in sg if g.c == POINT]
    reprise = {id(g) for g in points if any(0 < abs(b - g.x) < 1.6 * sp for b in barres) and any(
        q is not g and abs(q.x - g.x) < 0.2 * sp and 0.8 * sp < abs(q.y - g.y) < 1.2 * sp for q in points)}
    sg = [g for g in sg if id(g) not in reprise]
    groupes = []
    for b in barres:
        if groupes and b - groupes[-1][-1] < 1.2 * sp:
            groupes[-1].append(b)
        else:
            groupes.append([b])
    bornes = [st0.x0] + [g[-1] for g in groupes if g[-1] > st0.x0 + sp]
    if bornes[-1] < st0.x1 - sp:
        bornes.append(st0.x1)
    fins = {g[-1]: g[0] for g in groupes}
    mes_x = [(bornes[i], fins.get(bornes[i + 1], bornes[i + 1])) for i in range(len(bornes) - 1)
             if bornes[i + 1] - bornes[i] > 1.5 * sp]
    contenu = [g for g in sg if g.c in TETES or g.c in SILENCES]
    # chiffrage gravé au milieu de la première mesure du morceau, entre des notes ou des silences (incipit d'une édition
    # ancienne suivi de la musique, sans barre entre les deux) : une barre invisible, la mesure s'arrête avant lui. (En
    # cours de morceau, un chiffrage entre des notes est le plus souvent après une barre mal vue.)
    # (notes et silences de la portée même du chiffrage : pas la figure d'une indication de tempo au-dessus)
    chiffrages_dans = sorted({(round(g.x, 1), k) for g in sg if (g.c in CHIFFRES or g.c in (C_BARRE, C_PLEIN))
                              for k, s in enumerate(sst) if s.top - 0.5 * sp < g.y < s.bottom + 0.5 * sp})
    # En cours de morceau, seulement un chiffrage gravé à la même abscisse sur toutes les portées du système (MuseScore :
    # changement de chiffrage au milieu d'une mesure, sur une barre invisible de la source).
    partout = {(x, k) for x, k in chiffrages_dans if len(sst) >= 2 and len({k2 for x2, k2 in chiffrages_dans
                                                                            if abs(x2 - x) < 0.5 * sp}) == len(sst)}
    coupees = []
    for a, b in mes_x:
        coupes = []
        for x, k in (chiffrages_dans if not mesures and (a, b) == mes_x[0] else sorted(partout)):
            dans = [g for g in contenu if sst[k].top - sp < g.y < sst[k].bottom + sp]
            # (après la clé : l'ambitus, deux têtes gravées avant elle, n'est pas de la musique)
            x_cle = max((g.x for g in sg if g.c in CLES and g.x < x and sst[k].top - 2 * sp < g.y < sst[k].bottom + 2 * sp),
                        default=a)
            if a + sp < x < b - sp and any(max(a, x_cle) < g.x < x - 0.5 * sp for g in dans) \
                    and any(x < g.x < b for g in dans) and not (coupes and x - coupes[-1] < 2 * sp):
                coupes.append(x)
        bords = [a] + [x - 0.3 * sp for x in coupes] + [b]
        coupees += list(zip(bords, bords[1:]))
    mes_x = coupees
    # pause multiple : barre épaisse sur la ligne du milieu de la portée et nombre de mesures au-dessus (chiffres de
    # chiffrage), sans note ni silence ; elle vaut ce nombre de mesures de silence
    multiples, chiffres_multiples = {}, set()
    for a, b in mes_x:
        if any(a < g.x < b for g in contenu):
            continue
        milieu = (st0.top + st0.bottom) / 2
        barre = any(a < min(q.x for q in pl) and max(q.x for q in pl) < b
                    and max(q.x for q in pl) - min(q.x for q in pl) > 0.3 * (b - a)
                    and abs((min(q.y for q in pl) + max(q.y for q in pl)) / 2 - milieu) < 0.6 * sp
                    and max(q.y for q in pl) - min(q.y for q in pl) < 1.2 * sp for pl in polys)
        nombre = sorted((g for g in sg if g.c in CHIFFRES and a < g.x < b and st0.top - 3.5 * sp < g.y < st0.top - 0.3 * sp),
                        key=lambda g: g.x)
        if barre and nombre and int(''.join(str(CHIFFRES[g.c]) for g in nombre)) > 1:
            multiples[(a, b)] = int(''.join(str(CHIFFRES[g.c]) for g in nombre))
            # (le même nombre au-dessus des autres portées n'est pas un chiffre de n-olet)
            chiffres_multiples |= {id(g) for g in sg if g.c in CHIFFRES and a < g.x < b
                                   and not any(s.top - 0.3 * sp < g.y < s.bottom + 0.3 * sp for s in sst)}
    if chiffres_multiples:
        sg = [g for g in sg if id(g) not in chiffres_multiples]
    mes_x = [(a, b) for a, b in mes_x if (a, b) in multiples or any(a < g.x < b for g in contenu)]
    if not mes_x:
        return None

    # --- chiffrages, clés, armures ----------------------------------------------------------------
    # chiffrages : sur la portée de référence ; à défaut, sur une autre portée du système (MuseScore n'imprime parfois
    # un changement de chiffrage que sur les portées qui ont des notes dans la mesure)
    chif_k = defaultdict(list)
    for g in sg:
        if g.c in CHIFFRES or g.c in (C_BARRE, C_PLEIN):
            k = portee_de(g.y)
            if sst[k].top - 0.5 * sp < g.y < sst[k].bottom + 1.5 * sp:
                chif_k[k].append(g)
    chif = chif_k[k0]
    ordre_k = [k0] + [k for k in range(len(sst)) if k != k0]

    def lit_chiffrage(dans, defaut, st=None):
        st = st or st0
        if any(g.c == C_BARRE for g in dans):
            if vus is not None:
                vus.append(1)
            return c_barre
        if any(g.c == C_PLEIN for g in dans):
            return (4, 4)
        # un chiffre dessiné deux fois au même endroit (capella imprime toute la page en double) compte une fois
        dans = list({(round(g.x / (0.3 * sp)), round(g.y / (0.3 * sp)), g.c): g for g in dans}.values())
        if dans:
            mid = (st.top + st.bottom) / 2
            num = ''.join(str(CHIFFRES[g.c]) for g in sorted((g for g in dans if g.y <= mid + 0.5 * sp), key=lambda g: g.x))
            den = ''.join(str(CHIFFRES[g.c]) for g in sorted((g for g in dans if g.y > mid + 0.5 * sp), key=lambda g: g.x))
            if num and den and int(den) in (1, 2, 4, 8, 16, 32):
                return (int(num), int(den))
        return defaut

    # sur une autre portée, le chiffrage doit précéder toute note et tout silence du système dans la mesure (un
    # chiffrage de précaution gravé avant la barre de fin, au-dessus de portées qui se taisent, n'en est pas un)
    objets_sys = tetes + [g for g in sg if g.c in SILENCES]

    def chiffrage_mesure(a, b, defaut, debut):
        for k in ordre_k:
            avant = tetes if k == k0 else objets_sys
            dans = [g for g in chif_k[k] if debut <= g.x < b and not any(h.x < g.x for h in avant if a < h.x < b)]
            if dans:
                return lit_chiffrage(dans, defaut, sst[k])
        return defaut

    def chiffrage_fin(a, b, defaut):
        # chiffrage gravé après toutes les notes et tous les silences d'une mesure, avant sa barre de fin (MuseScore 4,
        # avant une barre de reprise) : il vaut pour la mesure suivante
        for k in ordre_k:
            dans = [g for g in chif_k[k] if a < g.x < b and not any(g.x < h.x < b for h in objets_sys)]
            if dans:
                return lit_chiffrage(dans, defaut, sst[k])
        return defaut

    # incipit d'une édition de musique ancienne (clés, armure et premières notes de la source originale, avant la
    # partition moderne) : au début de la pièce, une clé regravée sur toutes les portées juste après la première barre ;
    # ce qui précède ne se chante pas
    # (après un premier système, un verset de plain-chant : seulement si le chiffrage aussi est regravé partout, et une
    # clé au moins changée ; une coda regrave ses clés, telles quelles)
    def nouveau_depart(x):
        de = lambda codes, a, b, st: [g.c for g in sg if g.c in codes and a < g.x < b and st.top - 2 * sp < g.y < st.bottom + 2 * sp]
        signes = set(CHIFFRES) | {C_BARRE, C_PLEIN}
        return all(de(signes, x, x + 20 * sp, st) for st in sst) and any(
            de(CLES, mes_x[0][0] - sp, x - 0.5 * sp, st)[:1] != de(CLES, x - 0.5 * sp, x + 3 * sp, st)[:1] for st in sst)
    if len(mes_x) >= 2 and len(sst) >= 2 and (not mesures or nouveau_depart(mes_x[1][0])) and all(
            any(g.c in CLES and mes_x[1][0] - 0.5 * sp < g.x < mes_x[1][0] + 3 * sp and st.top - 2 * sp < g.y < st.bottom + 2 * sp
                for g in sg) for st in sst):
        x_incipit = mes_x[1][0]
        mes_x = mes_x[1:]
    else:
        x_incipit = None
    mrec = []
    # place du système sur la page (_boites en fait la place de chaque mesure)
    cadre = {'x0': st0.x0, 'x1': st0.x1, 'portees': [(s.top, s.bottom) for s in sst], 'sp': sp,
             'tourne': page.rotation_matrix, 'page': (page.rect.width, page.rect.height)}
    for mi, (a, b) in enumerate(mes_x):
        if mi:
            chiffrage = chiffrage_fin(*mes_x[mi - 1], chiffrage)
        # le chiffrage peut être gravé entre deux barres (fin de reprise :||, puis ||: début de reprise) : on le cherche
        # depuis la barre de fin de la mesure précédente
        debut = min(a - sp, mes_x[mi - 1][1]) if mi else a - sp
        chiffrage = chiffrage_mesure(a, b, chiffrage, debut)
        for _ in range(multiples.get((a, b), 1)):
            mrec.append({'ts': list(chiffrage), 'debut': qdebut, 'duree': F(4 * chiffrage[0], chiffrage[1]),
                         'libre': isinstance(chiffrage, _Defaut),
                         'x': (a, b), 'page': pno + 1, 'ytop': sst[0].top, 'xsys': sst[0].x0, 'sp': sp,
                         'cadre': cadre, 'n': len(mesures) + len(mrec) + 1})
            qdebut += F(4 * chiffrage[0], chiffrage[1])
    # chiffrage de précaution après la dernière barre du système : il vaut pour le système suivant
    chiffrage = next((lit_chiffrage(d, chiffrage, sst[k]) for k in ordre_k
                      if (d := [g for g in chif_k[k] if g.x >= mes_x[-1][1] - 0.5 * sp])),
                     chiffrage_fin(*mes_x[-1], chiffrage))

    hampes = [v for v in verts if 0.8 * sp < v[2] - v[1] < 9 * sp]
    objets = []
    for k, st in enumerate(sst):
        p = idx[k]
        mine = [g for g in sg if portee_g(g) == k]
        # (après un incipit, seulement la clé moderne)
        cl = [g for g in mine if g.c in CLES and g.x < mes_x[0][0] + 6 * sp
              and (x_incipit is None or g.x > x_incipit - 0.5 * sp)]
        if cl:
            g = _cle_debut(cl, mine, st)
            cx = g.x
            signe, octv = CLES[g.c]
            ligne = round((st.bottom - g.y) / st.sp) + 1
            cles_courantes[p] = (signe, ligne, octv)
            if parties[p]['cle'] is None:
                parties[p]['cle'] = signe + ('8b' if octv == -1 else '')
        cle = cles_courantes.get(p, ('G', 2, 0))
        # changements de clé en cours de système (souvent en petit, juste avant la barre de la mesure où ils valent) ;
        # une clé posée hors de sa ligne (G sur la 2e, F sur la 4e, C sur une ligne) n'en est pas une
        changements = []
        for g in sorted((g for g in mine if g.c in CLES and g.x >= mes_x[0][0] + 6 * sp), key=lambda g: g.x):
            signe, octv = CLES[g.c]
            ligne = (st.bottom - g.y) / st.sp
            if (signe == 'G' and abs(ligne - 1) < 0.3) or (signe == 'F' and abs(ligne - 3) < 0.3) or (
                    signe == 'C' and abs(ligne - round(ligne)) < 0.2 and 0 <= round(ligne) <= 4):
                changements.append((g.x, (signe, round(ligne) + 1, octv)))
        if changements:
            cles_courantes[p] = changements[-1][1]
        # armure : altérations juste après la clé, avant la première note
        alts = sorted((g for g in mine if g.c in ALTERATIONS), key=lambda g: g.x)
        if cl:
            # première note après la clé (l'ambitus de LilyPond, deux têtes posées avant la clé, n'en est pas une)
            premier = min((g.x for g in mine if (g.c in TETES or g.c in SILENCES) and g.x > cx), default=1e9)
            # l'altération de la première note n'est pas de l'armure : posée après le chiffrage, ou collée à sa tête (à
            # moins de 0,6 interligne) et à sa hauteur
            chiffrage_x = max((g.x for g in mine if g.c in CHIFFRES and cx < g.x < premier), default=None)

            def accidentelle(g):
                return (chiffrage_x is not None and g.x > chiffrage_x) or (premier - (g.x + g.w) < 0.6 * sp and any(
                    abs(h.x - premier) < 0.3 * sp and abs(h.y - g.y) < 0.3 * sp for h in mine if h.c in TETES))
            suite = []
            for g in alts:
                if g.x < cx + 1.5 * sp or g.x > premier - 0.5 * sp or accidentelle(g):
                    continue
                if (not suite and g.x < cx + 6 * sp) or (suite and g.x - suite[-1].x < 1.8 * sp):
                    suite.append(g)
                elif suite:
                    break
            dia0 = _ligne_bas(cle)
            armures[p] = {(dia0 + round((st.bottom - g.y) / (st.sp / 2))) % 7: ALTERATIONS[g.c]
                          for g in suite if ALTERATIONS[g.c] != 0}
            if 'fifths' not in parties[p]:
                parties[p]['fifths'] = sum(armures[p].values())
            alts = [g for g in alts if g not in suite]
        objets.append(_objets(st, mine, hampes, polys, sg, taille_tetes, lambda m, k=k: alerte(m, k)))
        objets[-1] = (objets[-1], alts, dict(armures.get(p, {})), cle, changements)
    _nolets(sg, sst, [o[0] for o in objets], sp)

    # --- temps d'attaque : grille commune du système ------------------------------------------------
    # avec des barres entre les portées (Mensurstrich), une note peut enjamber la barre : ce qui dépasse de la mesure
    # d'une portée à une voix est reporté au début de sa mesure suivante (portée -> durée reportée)
    # (une note qui enjambe la fin du système continue au début du suivant, sans y être regravée)
    reports = {} if reports is None else reports
    suivant = {k: reports.pop(idx[k]) for k in range(len(sst)) if idx[k] in reports}
    mots_page = None  # mots de la page, lus à la première altération au-dessus d'une note (musica ficta)
    reports.clear()
    for mi, mr in enumerate(mrec):
        report, suivant = suivant, {}
        a, b = mr['x']
        _pauses_dessinees(objets, mr)
        grille = {}
        par_portee = []
        totaux = []
        # mesure irrégulière (plus longue que son chiffrage, sans autre chiffrage) : si chaque portée qui chante est une
        # ligne simple et que toutes font la même durée, c'est la durée de la mesure ; sinon une ligne dont les hampes
        # changent de sens serait coupée en deux voix pour tenir dans le chiffrage (une brève carrée peut être une
        # récitation de psalmodie, de durée libre, qui a sa propre règle : il faut alors une portée sans brève pour
        # confirmer la durée). Dans une musique sans chiffrage gravé (Kyrie, psalmodie), une portée peut aussi porter
        # deux voix au même rythme (chaque colonne d'objets au même instant a une seule durée) ; pas sous un chiffrage,
        # où deux mesures fondues (barre de reprise entre les cases 1 et 2 mal vue) paraîtraient alors justes
        lignes, sans_breve = [], False
        for objs, *_r in objets:
            mo = sorted((o for o in objs if a < o['segx'] < b and o['kind'] in ('n', 'r')), key=lambda o: o['segx'])
            if not mo or (len(mo) == 1 and mo[0]['kind'] == 'r' and mo[0]['dur'] >= 4):
                continue
            cols = []
            for o in mo:
                if cols and o['segx'] - cols[-1][-1]['segx'] < 0.5 * sp:
                    cols[-1].append(o)
                else:
                    cols.append([o])
            if any(len(c) > 1 and not mr['libre'] or len({o['dur'] for o in c}) > 1 for c in cols) or any(
                    _seconde(x, y, sp) for c1, c2 in zip(cols, cols[1:]) for x in c1 for y in c2):
                lignes = None
                break
            sans_breve = sans_breve or not any(h.c == 0xE0A0 for o in mo for h in o.get('heads', []))
            lignes.append(sum((c[0]['dur'] for c in cols), F(0)))
        if lignes and sans_breve and len(lignes) >= 2 and len(set(lignes)) == 1 and lignes[0] > mr['duree']:
            delta = lignes[0] - mr['duree']
            mr['duree'] = lignes[0]
            for m2 in mrec[mi + 1:]:
                m2['debut'] += delta
            qdebut += delta
        for k, (objs, *_r) in enumerate(objets):
            mo = sorted((o for o in objs if a < o['segx'] < b), key=lambda o: o['segx'])
            for o in mo:
                if o['kind'] == 'r' and o['dur'] >= 4 and len([x for x in mo if x['kind'] == 'n']) == 0 \
                        and len(mo) == 1:
                    o['dur'] = mr['duree']  # pause = mesure entière
                    o['pause'] = True
            voix = [mo]
            # deux voix sur la portée : des notes hampe en haut et hampe en bas au même instant (même abscisse),
            # ou des silences superposés
            hauts = [o['segx'] for o in mo if o['up'] is True]
            bas_ = [o['segx'] for o in mo if o['up'] is False]
            # une ronde (sans hampe) au même instant qu'une note à hampe : deux voix aussi
            rondes = [o for o in mo if o['kind'] == 'n' and o['up'] is None]
            voisine = {id(o): min((x for x in mo if x['kind'] == 'n' and x['up'] is not None
                                   and abs(x['segx'] - o['segx']) < 2.5 * sp),
                                  key=lambda x: abs(x['segx'] - o['segx']), default=None) for o in rondes}
            # (ou un silence au même instant qu'une note à hampe : il appartient à l'autre voix)
            deux = any(abs(x - y) < 1.5 * sp for x in hauts for y in bas_) or any(
                x is not o and x['kind'] == o['kind'] == 'r' and abs(x['segx'] - o['segx']) < 0.2 * sp for o in mo for x in mo)                 or any(v is not None for v in voisine.values()) or any(
                o['kind'] == 'r' and x['kind'] == 'n' and x['up'] is not None and abs(x['segx'] - o['segx']) < 0.5 * sp
                for o in mo for x in mo)
            # (avec des barres entre les portées, une ligne simple dont seule la dernière note dépasse enjambe la barre)
            plein = report.get(k, F(0)) + sum(o['dur'] for o in mo)
            enjambe = mensur and mo and plein - mo[-1]['dur'] < mr['duree']
            # une pause à côté de notes qui remplissent la mesure à elles seules : l'autre voix se tait
            pauses = [o for o in mo if o['kind'] == 'r' and o['glyphe'] == 0xE4E3]
            reste = [o for o in mo if o not in pauses]
            tue = pauses[0] if len(pauses) == 1 and reste and not (hauts and bas_) and (hauts or bas_) and not rondes \
                and sum(o['dur'] for o in reste) == mr['duree'] else None
            if tue is not None:
                tue['dur'], tue['pause'] = mr['duree'], True
                voix = [reste, [tue]] if hauts else [[tue], reste]
            elif deux or plein > mr['duree'] + F(1, 64) and hauts and bas_ and not enjambe:
                mid = (sst[k].top + sst[k].bottom) / 2
                v1, v2 = [], []
                # une ronde à côté de notes à hampe toutes montantes : ces notes forment la voix du haut et la ronde
                # celle du bas (et inversement), quelle que soit sa hauteur
                for o in mo:
                    if o['up'] is True:
                        v1.append(o)
                    elif o['up'] is False:
                        v2.append(o)
                    elif o['kind'] == 'n' and voisine.get(id(o)) is not None:
                        # ronde : l'autre voix que sa voisine à hampe
                        (v2 if voisine[id(o)]['up'] else v1).append(o)
                    elif o['kind'] == 'n' and o['up'] is None:
                        # accord sans hampe et sans voisin (récitation de psalmodie) : chanté par les deux voix
                        v1.append(o)
                        v2.append(dict(o, partage=True))
                    elif o['kind'] == 'r' and any(x is not o and x['kind'] == 'r' and abs(x['segx'] - o['segx']) < 0.2 * sp
                                                  and abs(x['ys'][0] - o['ys'][0]) < 0.2 * sp and x in v1 for x in mo):
                        v2.append(o)  # deux silences superposés : un par voix
                    elif o['kind'] == 'r' and any(x is not o and x['kind'] == 'r' and abs(x['segx'] - o['segx']) < 0.2 * sp
                                                  and x['ys'][0] >= o['ys'][0] - 0.2 * sp for x in mo):
                        v1.append(o)  # le plus haut (ou le premier) de deux silences empilés : voix du haut
                    elif o['kind'] == 'r' and any(x is not o and x['kind'] == 'r' and abs(x['segx'] - o['segx']) < 0.2 * sp
                                                  for x in mo):
                        v2.append(o)  # le plus bas : voix du bas
                    elif o['kind'] == 'r' and abs(o['ys'][0] - mid) < 0.6 * sp and not any(
                            x is not o and x['kind'] == 'r' and abs(x['segx'] - o['segx']) < 0.2 * sp for x in mo):
                        # silence unique au milieu de la portée : les deux voix se taisent ensemble
                        v1.append(o)
                        v2.append(dict(o, partage=True))
                    elif min(o['ys']) <= mid + 0.5 * sp:
                        v1.append(o)  # silence au-dessus : voix du haut
                    else:
                        v2.append(o)
                voix = [v1, v2]
            for v in voix:
                # carrée de récitation (psalmodie) : sa durée est libre, elle prend ce qui reste de la mesure
                carrees = [o for o in v if o['kind'] == 'n' and o['heads'] and o['heads'][0].c == 0xE0A0]
                reste = mr['duree'] - sum(o['dur'] for o in v if o not in carrees)
                # (pas sous des barres entre les portées : polyphonie ancienne, où la brève a sa durée et peut enjamber la barre)
                # (ni quand la voix dure ainsi autant que la plupart des mesures d'avant : gravure ancienne, 4/2 sous un C barré)
                if len(carrees) == 1 and reste > 0 and not mensur and sum(o['dur'] for o in v) not in (
                        mr['duree'], _duree_habituelle(mesures + mrec[:mi], mr)):
                    carrees[0]['dur'] = reste
                t = report.get(k, F(0)) if len(voix) == 1 else F(0)
                for o in v:
                    o['on'] = t
                    t += o['dur']
                if v and not all(o.get('pause') for o in v):  # une pause prend la durée de la mesure, quelle qu'elle soit
                    totaux.append(t)
            par_portee.append((mo, voix))
        # toutes les voix d'accord sur une autre durée que le chiffrage (mesure coupée en fin de ligne,
        # anacrouse, psalmodie sans chiffrage) : c'est la durée réelle de la mesure
        if totaux and len(set(totaux)) == 1 and totaux[0] != mr['duree'] and totaux[0] > 0:
            delta = totaux[0] - mr['duree']
            mr['duree'] = totaux[0]
            for mo, voix in par_portee:
                for o in mo:
                    if o.get('pause'):
                        o['dur'] = mr['duree']
            for m2 in mrec[mi + 1:]:
                m2['debut'] += delta
            qdebut += delta
        for mo, voix in par_portee:
            for v in voix:
                if v and v[-1]['on'] + v[-1]['dur'] == mr['duree']:
                    for o in v:
                        if not o.get('pause'):
                            grille.setdefault(round(o['segx'] / (0.4 * sp)), o['on'])
        gx = sorted(grille)
        for k, (mo, voix) in enumerate(par_portee):
            fins = []
            for vi, v in enumerate(voix):
                fin_prec = report.get(k, F(0)) if len(voix) == 1 else F(0)
                for o in v:
                    cle_x = round(o['segx'] / (0.4 * sp))
                    # attaques de la grille à cette abscisse ; si plusieurs, celle qui suit la note précédente
                    voisins = [x for x in gx if abs(x - cle_x) <= 1]
                    proche = min(voisins, key=lambda x: (grille[x] != fin_prec, abs(x - cle_x)), default=None)
                    # une pause, centrée dans la mesure, commence avec elle
                    cale = proche is not None and not o.get('pause')
                    o['on'] = grille[proche] if cale else fin_prec
                    fin_prec = o['on'] + o['dur']
                    o['voix'] = str(vi + 1) if len(voix) > 1 else ('1' if o['up'] is not False else '2')
                fins.append(max((o['on'] + o['dur'] for o in v), default=F(0)))
                # une seule voix, où rien ne se superpose (ni note tenue, ni silence d'une autre voix) : une seule étiquette
                # (« 2 » si toutes les hampes descendent) ; des hampes mêlées s'écriraient en deux voix pleines de silences
                if len(voix) == 1 and fins[-1] <= mr['duree'] and all(
                        x['on'] + x['dur'] <= y['on'] for x, y in zip(v, v[1:])):
                    sens = {o['up'] for o in v if o['kind'] == 'n' and o['up'] is not None}
                    for o in v:
                        o['voix'] = '2' if sens == {False} else '1'
            for vi, (v, t) in enumerate(zip(voix, fins)):
                # voix qui se tait en fin de mesure parce que les deux voix se fondent en une seule hampe :
                # l'autre voix, complète, attaque exactement là où elle s'arrête
                fondue = t < mr['duree'] and any(fins[vj] == mr['duree'] and any(o['on'] == t for o in w)
                                                 for vj, w in enumerate(voix) if vj != vi)
                if mensur and len(voix) == 1 and v and t > mr['duree'] and v[-1]['on'] < mr['duree']:
                    suivant[k] = t - mr['duree']  # dernière note qui enjambe la barre
                    continue
                if v and t != mr['duree'] and not fondue and not (mi == 0 and len(mesures) == 0 and t < mr['duree']):
                    alertes.append({'mesure': str(mr['n']), 'portee': idx[k], 'page': pno + 1, 'court': t < mr['duree'],
                                    'texte': f'voix {vi + 1} : {float(t):g} temps au lieu de {float(mr["duree"]):g}'})
            # hauteurs
            objs, alts, arm, cle, changements = objets[k]
            st = sst[k]
            p = idx[k]

            def cle_a(x):
                return next((c for cx, c in reversed(changements) if cx < x), cle)
            dia0 = _ligne_bas(cle_a(min((o['segx'] for o in mo), default=b)))
            macc = {}
            malts = sorted((g for g in alts if a < g.x < b), key=lambda g: g.x)
            if mi > 0:
                # une clé qui change au début de la mesure se grave entre la barre et la nouvelle armure : l'armure se
                # cherche alors aussi juste après la clé ; gravée avant la clé, elle se lit dans l'ancienne clé
                x0 = min((o['segx'] for o in mo), default=b)
                a_arm = max([a] + [cx + 1.5 * sp for cx, _ in changements if a - 0.5 * sp < cx < x0])
                nouvelle, malts = _changement_armure(malts, mo, st, dia0, a_arm, arm, lambda x: _ligne_bas(cle_a(x)))
                if nouvelle is not None:
                    arm = nouvelle
                    objets[k] = (objs, alts, arm, cle, changements)
                    armures[p] = dict(arm)
            for o in sorted(mo, key=lambda o: o['segx']):
                if o['kind'] == 'r':
                    parties[p]['silences'].append({'t': mr['debut'] + o['on'], 'dur': o['dur'], 'voix': o.get('voix', '1'),
                                                   'visible': True, 'po': o.get('po', False), 'mesure': mr['n'],
                                                   'sens': -1 if o.get('voix') == '2' else 1,
                                                   '_x': o['segx'], '_y': o['ys'][0], '_k': k,
                                                   '_pause': bool(o.get('pause')), '_partage': bool(o.get('partage'))})
                    continue
                # colonne de l'accord (les deux voix au même instant) : ses altérations s'étagent à gauche de sa tête la
                # plus à gauche, même pour une tête décalée à droite de la hampe (seconde)
                x_col = min((h2.x for o2 in mo if o2['kind'] == 'n' and abs(o2['segx'] - o['segx']) < 1.5 * sp
                             for h2 in o2['heads']), default=None)
                for h in o['heads']:
                    # (seulement si une clé a été lue : la clé par défaut d'une portée sans clé reconnue n'en dit rien)
                    cle_h = _cle_chantee(cle_a(h.x), parties[p]['nom']) if parties[p]['cle'] else cle_a(h.x)
                    dia = _ligne_bas(cle_h) + round((st.bottom - h.y) / (st.sp / 2))
                    x_ref = min(h.x, x_col) if x_col is not None else h.x
                    devant = [g for g in malts if g.x < h.x and x_ref - g.x < 3.5 * sp and abs(g.y - h.y) < 0.3 * sp]
                    # unisson chromatique (sol et sol♯ au même instant) : têtes côte à côte sur la même ligne, une
                    # altération chacune, dans le même ordre de gauche à droite
                    pareilles = sorted(h2.x for o2 in mo if o2['kind'] == 'n' for h2 in o2['heads']
                                       if abs(h2.y - h.y) < 0.3 * sp and abs(h2.x - h.x) < 1.5 * h.w)
                    if len(pareilles) >= 2 and len(devant) == len(pareilles):
                        devant = devant[pareilles.index(h.x):pareilles.index(h.x) + 1]
                    imprimee = None
                    for g in devant:
                        macc[dia] = imprimee = ALTERATIONS[g.c]
                    # musica ficta (éditions de musique ancienne) : altération gravée au-dessus de la portée, centrée sur
                    # la note, pour cette note seule (pas une altération d'ornement : rien entre elle et la tête ; ni
                    # celle d'un accord chiffré, « B♭ » : aucun mot ne la touche sur sa ligne). Capella la grave en petit,
                    # le milieu à 0,75 interligne de la ligne du haut ; une altération ordinaire y serait à 0,5
                    ficta = [g for g in malts if not devant and g.y < min(st.top - 0.65 * sp, h.y - 0.8 * sp)
                             and abs(g.x + g.w / 2 - (h.x + h.w / 2)) < 0.6 * sp and g.y > st.top - 5 * sp
                             and not any(g2 is not g and g2.c not in TETES and g.y < g2.y < h.y - 0.5 * sp
                                         and abs(g2.x + g2.w / 2 - (h.x + h.w / 2)) < sp for g2 in sg)]
                    if ficta:
                        if mots_page is None:
                            mots_page = page.get_text('words')
                        g = ficta[0]
                        # (le texte de la page rend aussi en « mots » les caractères d'une police musicale : un mot posé
                        # sur un symbole lu ne compte que s'il commence nettement avant l'altération, « B♭ » d'un tenant)
                        if any(w[1] <= g.y <= w[3] and w[2] >= g.x - sp and w[0] <= g.x + g.w + sp and (
                                not any(w[0] - 0.5 <= g2.x + g2.w / 2 <= w[2] + 0.5 and w[1] <= g2.y <= w[3] for g2 in sg)
                                or w[0] < g.x - 0.5 * sp <= g.x + g.w / 2 <= w[2]) for w in mots_page):
                            ficta = []
                    alt = ALTERATIONS[ficta[0].c] if ficta and h.y == min(h2.y for h2 in o['heads']) else macc.get(dia)
                    # arrivée d'une liaison de prolongation : la note tient la précédente de même hauteur (lignes.py
                    # ne colle deux notes de même hauteur sans syllabe que si elles sont liées, chantier L)
                    lie = any(abs(c[2] - h.x) < 1.5 * sp and min(abs(c[1] - h.y), abs(c[3] - h.y)) < 1.5 * sp
                              and _prolongation(c, h, objs, sp) for c in courbes if len(c) == 4)
                    pointille = not lie and any(_tenue_en_pointille(c, h, o, objs, sp) for c in courbes if len(c) == 5)
                    if alt is None:
                        alt = dernieres_alt[p][dia] if lie and dia in dernieres_alt[p] else arm.get(dia % 7, 0)
                    dernieres_alt[p][dia] = alt
                    parties[p]['notes'].append({'t': mr['debut'] + o['on'], 'dur': o['dur'], 'pitch': _midi(dia, alt),
                                                'dia': dia,  # degré imprimé (la♯ n'est pas si♭) : lignes.orthographe
                                                'voix': o.get('voix', '1'),
                                                'sens': -1 if o.get('voix') == '2' else 1,  # voix du haut ou du bas
                                                'accord': o.setdefault('_accord', next(_ACCORDS)), 'paroles': {},
                                                'po': o.get('po', False), 'mesure': mr['n'], 'passage': 1,
                                                **({'liee': True} if lie else {}),
                                                **({'_pointille': True} if pointille else {}),
                                                '_x': h.x + h.w / 2, '_k': k, '_recit': h.c == 0xE0A0,
                                                # dessin (pour les données d'entraînement du lecteur de scans)
                                                '_y': h.y, '_dia': dia, '_imp': imprimee, '_up': o['up']})
    reports.update({idx[k]: d for k, d in suivant.items()})
    # --- anacrouse : première mesure du morceau plus courte que le chiffrage ---------------------------
    if not mesures and mrec:
        m0 = mrec[0]
        fins = [n['t'] + n['dur'] for p in parties for n in p['notes'] + p['silences'] if n['mesure'] == m0['n']]
        reel = max(fins, default=m0['duree']) - m0['debut']
        if 0 < reel < m0['duree']:
            delta = reel - m0['duree']
            m0['duree'] = reel
            for m in mrec[1:]:
                m['debut'] += delta
            for p in parties:
                for n in p['notes'] + p['silences']:
                    if n['mesure'] != m0['n']:
                        n['t'] += delta
            qdebut += delta
    mesures.extend(mrec)
    # (portées des systèmes voisins : une étiquette « S.{ » au-dessus du système suivant n'est pas sous celui-ci)
    toutes = texte_pdf.portees_page(page)
    voisins = (max((p.bottom for p in toutes if p.bottom < sst[0].top), default=None),
               min((p.top for p in toutes if p.top > sst[-1].bottom), default=None))
    _paroles(sst, idx, syl, parties, mrec, voisins, {} if etat_voix is None else etat_voix,
             [''.join(map(str, cles_courantes.get(p, ('G',))[:1])) for p in idx])
    for p in idx:  # après les paroles : une liaison en pointillé n'empêche pas une syllabe de se poser sur son arrivée
        for n in parties[p]['notes']:
            if n.pop('_pointille', False):
                n['liee'] = True
    _textes_fredonne(sst, idx, mrec, page, parties)
    tps = _tempos(sg, sst, mrec, page)
    return qdebut, chiffrage, tps


def _duree_habituelle(avant, mr):
    """Durée réelle la plus fréquente des mesures d'avant qui ont le chiffrage de mr (None s'il n'y en a pas)."""
    durees = Counter(m['duree'] for m in avant if m['ts'] == mr['ts'])
    return durees.most_common(1)[0][0] if durees else None


def _prolongation(c, h, objs, sp):
    """Faux seulement si la courbe c (rectangle englobant) qui finit sur la tête h part d'une ou plusieurs têtes dont
    aucune n'est à la hauteur de h : c'est alors une liaison d'expression entre deux notes différentes (sol -> fa),
    et la note garde l'armure, pas la dernière altération vue sur son degré. Dans le doute (aucune tête au départ :
    liaison venue du système précédent, ou départ mal placé), on la garde pour une liaison de prolongation."""
    depart = [h2 for o in objs if o['kind'] == 'n' for h2 in o['heads']
              if h2.x < h.x - 0.5 * sp and abs(h2.x + h2.w / 2 - c[0]) < 1.5 * sp]
    return not depart or any(abs(h2.y - h.y) < 0.3 * sp for h2 in depart)


def _tenue_en_pointille(c, h, o, objs, sp):
    """Vrai si la courbe en pointillé c relie la tête h (de l'attaque o) à la même hauteur de l'attaque juste avant. Ce
    pointillé dit que la liaison ne vaut que pour certains couplets : ceux qui n'ont pas de syllabe sur h la tiennent
    (« ten-ta-tions »), les autres la rechantent. Ajoutée à la main, elle passe souvent du côté des hampes, loin des têtes."""
    if abs(c[2] - h.x - h.w / 2) > 1.5 * sp or min(abs(c[1] - h.y), abs(c[3] - h.y)) > 4 * sp:
        return False
    # (les mesures suivantes n'ont pas encore de voix : leurs notes sont à droite)
    avant = max((o2 for o2 in objs if o2['kind'] == 'n' and o2['segx'] < o['segx'] and o2.get('voix') == o.get('voix')),
                key=lambda o2: o2['segx'], default={'heads': []})
    return any(abs(h2.y - h.y) < 0.3 * sp and abs(h2.x + h2.w / 2 - c[0]) < 1.5 * sp for h2 in avant['heads'])


def _syllabes_au_depart(notes):
    """Une syllabe posée sur l'arrivée d'une liaison de prolongation passe au départ, s'il n'en a pas dans ce couplet : le
    mot, centré sous les deux têtes, était plus près de la seconde (« pas-sions » se chantait « pa-a-sions »). Un mot qui
    commence après le milieu des deux têtes est bien écrit sous la seconde : il y reste. De même si le mot d'avant couvre le
    départ (« Shallclose my », imprimé collé : le départ a sa syllabe, mal lue)."""
    departs = {(n['voix'], n['pitch'], n['t'] + n['dur']): n for n in notes}

    def au_depart(d, n, v):
        x0, avant = n.get('_bords', {}).get(v, (n['_x'], -1e9))
        return v not in d['paroles'] and x0 < (d['_x'] + n['_x']) / 2 and avant < d['_x']
    for n in sorted((n for n in notes if n.get('liee') and n['paroles']), key=lambda n: n['t'], reverse=True):
        d = departs.get((n['voix'], n['pitch'], n['t']))
        for v in [v for v in n['paroles'] if d is not None and au_depart(d, n, v)]:
            d['paroles'][v] = n['paroles'].pop(v)


def _pend(r, st):
    """Demi-pause dessinée comme une pause, pendue sous une ligne au lieu d'être posée dessus."""
    if r.c != 0xE4E4:
        return False
    lignes = [st.top + i * st.sp for i in range(-3, 8)]
    haut, bas = (min(abs(y - v) for v in lignes) for y in (r.y - r.taille / 8, r.y))
    return haut < 0.2 * st.sp < bas - 0.1 * st.sp


def _pauses_dessinees(objets, mr):
    """Pause et demi-pause ont le même dessin, et MuseScore 4.6 grave la pause d'une mesure entière avec le caractère de la
    demi-pause, décalé pour qu'il pende sous sa ligne (_pend). D'autres polices la décalent aussi : il faut en plus que la
    mesure le dise, le silence étant seul sur sa portée ou à côté de notes qui la remplissent sans lui."""
    a, b = mr['x']
    for objs, *_r in objets:
        mo = [o for o in objs if a < o['segx'] < b]
        for o in mo:
            autres = [x for x in mo if x is not o]
            if o.get('pend') and not {True, False} <= {x['up'] for x in autres} and sum(x['dur'] for x in autres) in (
                    0, mr['duree']):
                o['glyphe'], o['dur'] = 0xE4E3, F(4)


def _objets(st, mine, hampes, polys, sg, taille_tetes, alerte):
    """Accords (têtes groupées par hampe) et silences d'une portée, avec leur durée."""
    sp = st.sp
    tetes = [g for g in mine if g.c in TETES and g.taille > 0.75 * taille_tetes * sp]  # pas les petites notes
    # crochets cherchés dans tout le système : celui d'une note grave à hampe descendante peut être plus près de la
    # portée du dessous (il n'est rattaché qu'au bout de sa hampe)
    crochets = [g for g in sg if g.c in CROCHETS]
    hs_portee = [h for h in hampes if h[2] >= st.top - 7 * sp and h[1] <= st.bottom + 7 * sp]
    def hampes_de(h):
        return [s for s in hs_portee if h.x - 0.3 * sp <= s[0] <= h.x + h.w + 0.3 * sp
                and s[1] - 0.6 * sp <= h.y <= s[2] + 0.6 * sp]
    # récitatif sans hampes (« en psalmodiant ») : presque toutes les noires de la ligne sont sans hampe ; chacune vaut
    # un temps (durée libre), au lieu d'être perdue
    noires = [h for h in tetes if h.c == 0xE0A4]
    recitatif = len(noires) >= 4 and sum(1 for h in noires if not hampes_de(h)) >= 0.8 * len(noires)
    groupes = []
    for h in tetes:
        if TETES[h.c] >= 4 or (recitatif and h.c == 0xE0A4 and not hampes_de(h)):
            for g in groupes:
                # rondes du même accord : l'une au-dessus de l'autre, ou côte à côte quand elles forment une seconde
                # (noires sans hampe, serrées : seulement l'une sur l'autre ou décalées d'une tête)
                if g['hampe'] is None and g['type'] == h.c and ((
                        abs(g['tetes'][0].x - h.x) < 1.2 * sp
                        or (abs(g['tetes'][0].x - h.x) < 1.5 * max(h.w, 1.5 * sp)
                            and min(abs(t.y - h.y) for t in g['tetes']) < 0.6 * sp)) if h.c != 0xE0A4 else (
                        abs(g['tetes'][0].x - h.x) < 0.3 * sp
                        or (abs(g['tetes'][0].x - h.x) < 1.2 * h.w and min(abs(t.y - h.y) for t in g['tetes']) < 0.6 * sp))):
                    g['tetes'].append(h)
                    break
            else:
                groupes.append({'tetes': [h], 'hampe': None, 'type': h.c})
            continue
        cand = hampes_de(h)
        if not cand:
            alerte(f'tête sans hampe à x={h.x:.0f}')
            continue
        cand.sort(key=lambda s: min(abs(s[0] - h.x), abs(s[0] - h.x - h.w)))
        s = cand[0]
        # unisson de deux voix : deux têtes au même endroit, chacune sur sa hampe
        double = next((g for g in groupes if g['hampe'] is s and any(abs(t.y - h.y) < 0.1 * sp and abs(t.x - h.x) < 0.2 * sp
                                                                    for t in g['tetes'])), None)
        if double is not None:
            autres = [c for c in cand[1:] if not any(g['hampe'] is c for g in groupes)
                      and abs(c[0] - s[0]) > 0.3 * sp]
            if not autres:
                continue
            s = autres[0]
        for g in groupes:
            if g['hampe'] is s and g['type'] == h.c:
                g['tetes'].append(h)
                break
        else:
            groupes.append({'tetes': [h], 'hampe': s, 'type': h.c})
    objs = []
    for g in groupes:
        ts, s = g['tetes'], g['hampe']
        w = max(t.w for t in ts)
        if s is None:
            dur, up, segx = TETES[g['type']], None, min(t.x for t in ts)
        else:
            # sens de la hampe : du côté où elle dépasse le plus de l'accord (le milieu d'un accord large, octave ou
            # plus, est loin de sa tête du haut : une hampe descendante y passerait pour montante)
            up = bool(min(t.y for t in ts) - s[1] > s[2] - max(t.y for t in ts))
            segx = s[0] - w if up else s[0]  # tête « normale » : à gauche d'une hampe montante
            dur = TETES[g['type']]
            if g['type'] == 0xE0A4:
                bout = s[1] if up else s[2]
                # un crochet redessiné au même endroit (MuseScore en dessine parfois deux, superposés) compte une fois ;
                # un crochet montant (code SMuFL pair) ne va qu'à une hampe montante, un descendant qu'à une descendante :
                # celui d'une croche de la portée du dessous, hampe montante sous une noire à hampe descendante de la
                # voix du bas, n'est pas le sien
                nf = sum(CROCHETS[c] for c in {(f.c, round(f.x, 1), round(f.y, 1)): f.c for f in crochets
                                               if abs(f.x - s[0]) < 0.6 * sp and abs(f.y - bout) < 3.5 * sp
                                               and (f.c % 2 == 0) == up}.values())
                dur = dur / (2 ** max(nf, _nb_ligatures(s, polys, sp)))
        objs.append({'kind': 'n', 'segx': segx, 'heads': ts, 'dur': dur, 'up': up, 'ys': [t.y for t in ts],
                     'xr': max(t.x for t in ts) + w, 'hampe': s})
    for r in (g for g in mine if g.c in SILENCES):
        objs.append({'kind': 'r', 'segx': r.x, 'xr': r.x + r.w, 'dur': SILENCES[r.c], 'ys': [r.y], 'up': None,
                     'glyphe': r.c, 'pend': _pend(r, st)})
    # points : à droite de l'objet, à hauteur d'une tête (ou d'un silence)
    for dt in (g for g in mine if g.c == POINT):
        cands = [(min(abs(dt.y - y) for y in o['ys']), dt.x - o['xr'], i) for i, o in enumerate(objs)
                 if 0 <= dt.x - o['xr'] < 2.5 * sp and min(abs(dt.y - y) for y in o['ys']) < 0.8 * sp]
        if cands:
            o = objs[min(cands)[2]]
            # un même point peut être redessiné plusieurs fois : on compte les positions distinctes
            o.setdefault('points', defaultdict(list))[round(dt.y)].append(dt.x)
    # unisson de deux voix sur une même tête : le point vaut pour les deux
    for o in objs:
        if 'points' in o and o['kind'] == 'n':
            for x in objs:
                if x is not o and x['kind'] == 'n' and 'points' not in x and x['up'] != o['up']                         and abs(x['segx'] - o['segx']) < 1.5 * sp and x['ys'] and o['ys']                         and min(abs(a - b) for a in x['ys'] for b in o['ys']) < 0.1 * sp:
                    x['points'] = o['points']
    for o in objs:
        if 'points' in o:
            def distincts(xs):
                xs = sorted(xs)
                return 1 + sum(1 for a, b in zip(xs, xs[1:]) if b - a > 0.25 * sp)
            o['dur'] = o['dur'] * (2 - F(1, 2 ** min(2, max(distincts(v) for v in o['points'].values()))))
    # points d'orgue : au-dessus ou au-dessous de l'objet le plus proche
    for f in (g for g in mine if g.c in POINTS_ORGUE):
        o = min(objs, key=lambda o: abs(o['segx'] - f.x) + 0.2 * min(abs(f.y - y) for y in o['ys']), default=None)
        if o is not None and abs(o['segx'] - f.x) < 2 * sp:
            o['po'] = True
    return objs


def _nolets(sg, sst, objets_portees, sp):
    """N-olets : chaque chiffre (le plus souvent 3 pour 2) va à un seul groupe du système, celui dont il est le plus
    près en hauteur (bout des hampes ou ligature, têtes) parmi les groupes de chaque portée qui l'encadrent ; un
    chiffre posé entre deux portées n'est ainsi appliqué qu'une fois. Un objet déjà compté dans un n-olet reste candidat
    (le chiffre de l'autre voix, au-dessous, retrouve le même groupe) mais n'est pas raccourci deux fois."""
    def etendue(o):
        if o['kind'] == 'r':
            return o['ys'][0] - sp, o['ys'][0] + sp
        s = o.get('hampe')
        return min(o['ys'] + ([s[1]] if s else [])), max(o['ys'] + ([s[2]] if s else []))
    nombres = [g for g in sg if g.c in NOLETS or (g.c in CHIFFRES and not any(
        s.top - 0.6 * sp < g.y < s.bottom + 0.6 * sp for s in sst))]
    for n in sorted(nombres, key=lambda g: g.x):
        val = NOLETS.get(n.c, CHIFFRES.get(n.c))
        if val not in (3, 5, 6, 7):
            continue
        meilleur = None
        for st, objs in zip(sst, objets_portees):
            if not (st.top - 6 * sp < n.y < st.bottom + 6 * sp) or abs(n.y - (st.top + st.bottom) / 2) < 2.5 * sp:
                continue
            proches = sorted((o for o in objs if o['kind'] in ('n', 'r')), key=lambda o: abs(o['segx'] - n.x))
            ensembles = [proches]
            # deux voix à cet endroit (une hampe montante et une descendante au même instant ; une seule voix dont
            # les hampes changent de sens avec la hauteur n'en est pas deux) : un groupe par voix
            if any(a['up'] is True and b['up'] is False and abs(a['segx'] - b['segx']) < 1.5 * sp
                   for a in proches[:2 * val] for b in proches[:2 * val]):
                ensembles = [[o for o in proches if o['up'] is not False], [o for o in proches if o['up'] is not True]]
            for ens in ensembles:
                if len(ens) < val:
                    continue
                groupe = _groupe_nolet(ens, val, n.x + n.w / 2, sp)
                large = groupe[-1]['segx'] - groupe[0]['segx']
                # groupe resserré, ou plus large (paroles) mais le chiffre en son milieu ; jamais hors du groupe (le
                # numéro de mesure en tête de système, de la même police que les chiffres de n-olet chez Finale et
                # MuseScore,
                # est avant la première note)
                if not (large < 8 * sp or (large < 15 * sp and groupe[0]['segx'] < n.x < groupe[-1]['segx'])) or not (
                        groupe[0]['segx'] - sp <= n.x <= groupe[-1]['xr'] + sp):
                    continue
                ecart = min(max(haut - n.y, n.y - bas, 0) for haut, bas in map(etendue, groupe))
                if meilleur is None or ecart < meilleur[0]:
                    meilleur = (ecart, groupe, objs, len(ensembles) == 2)
        if meilleur is not None:
            _, groupe, objs, deux = meilleur
            if deux:
                # deux voix au même rythme sous un seul chiffre (SATB serré : le chiffre de l'autre voix est souvent
                # masqué) : l'autre voix, si chacun de ses objets est à l'abscisse d'un objet du groupe, a le même
                # n-olet
                ids = {id(o) for o in groupe}
                pareils = [min((o for o in objs if o['kind'] in ('n', 'r') and id(o) not in ids
                                and o['up'] is not g['up'] and abs(o['segx'] - g['segx']) < 0.5 * sp),
                               key=lambda o: abs(o['segx'] - g['segx']), default=None) for g in groupe]
                if all(o is not None for o in pareils):
                    groupe = groupe + pareils
            base = {3: F(2, 3), 5: F(4, 5), 6: F(4, 6), 7: F(4, 7)}[val]
            for o in groupe:
                if not o.get('nolet'):
                    o['ecrite'] = o['dur']
                    o['dur'] *= base
                    o['nolet'] = True


def _groupe_nolet(ens, val, x, sp):
    """Groupe d'un chiffre de n-olet (abscisse de son milieu x) parmi les objets d'une voix, rangés par distance au
    chiffre : les val plus proches, si leur valeur écrite totale fait val fois une même figure (trois croches, noire et
    croche, croche pointée, double et croche) ; sinon la suite d'objets voisins autour du chiffre qui la fait, la mieux
    centrée sous lui (noire et croche d'un triolet de croches, la croche suivante étant au triolet voisin)."""
    def juste(g):
        u = sum((o.get('ecrite', o['dur']) for o in g), F(0)) / val
        return u > 0 and (u.numerator == 1 or u.denominator == 1) and max(u.numerator, u.denominator) & (
            max(u.numerator, u.denominator) - 1) == 0
    groupe = sorted(ens[:val], key=lambda o: o['segx'])
    if juste(groupe):
        return groupe
    rang = sorted(ens[:2 * val], key=lambda o: o['segx'])
    suites = [rang[i:j] for i in range(len(rang)) for j in range(i + 2, min(len(rang), i + 2 * val) + 1)]
    suites = [s for s in suites if juste(s) and abs((s[0]['segx'] + s[-1]['xr']) / 2 - x) < sp]
    return min(suites, key=lambda s: (abs((s[0]['segx'] + s[-1]['xr']) / 2 - x), len(s)), default=groupe)


MINUSCULE = 0.5  # un texte plus petit que cette part de la taille des paroles n'en est pas une


def _voyelle_au_bord(texte, debut):
    """Le texte commence (h muet compris) ou finit par une voyelle, accents et ponctuation à part."""
    t = [c for c in unicodedata.normalize('NFD', texte.lower()) if c.isalpha()]
    return bool(t) and (t[0] in 'aeiouyœæh' if debut else t[-1] in 'aeiouyœæ')


def _elisions(ligne, types, pose, att, sp):
    """Deux mots chantés sur une seule note (« te‿es-pan-te », « gloi-re‿im-mor- ») : le petit arc est un dessin, le
    texte n'a qu'une espace, et une attaque ne prend qu'une syllabe. La syllabe restée sans note rejoint sa voisine,
    « te‿es », si les deux voyelles se touchent. Seulement une syllabe isolée tout près d'une note, sur une ligne
    dont presque toutes les syllabes ont la leur : un texte serré (psaume, récitation) en perd plusieurs de suite."""
    if 3 * len(pose) < 2 * len(ligne):
        return
    posees = set(pose)

    def lie(i, j):
        a, b = ligne[i], ligne[j]
        ecart = b['x0'] - (2 * a['x'] - a['x0'])
        return (0.2 * a['taille'] < ecart < 0.75 * a['taille'] and not a['lie'] and a['t'][-1] not in '.!?;:'
                and _voyelle_au_bord(a['t'], False) and _voyelle_au_bord(b['t'], True))
    for i, s in enumerate(ligne):
        if i in posees or min((abs(a['_x'] - s['x']) for a in att), default=99 * sp) > 2.6 * sp:
            continue
        g, d = i - 1 if i else None, i + 1 if i + 1 < len(ligne) else None
        if any(k is not None and k not in posees for k in (g, d)):
            continue
        if g is not None and s['x0'] < 2 * ligne[g]['x'] - ligne[g]['x0'] - 0.2 * s['taille']:
            continue  # imprimée par-dessus la précédente : un doublon, pas un mot de plus
        if g is not None and g in pose and lie(g, i):
            a, b = g, i
        elif d is not None and d in pose and lie(i, d):
            a, b = i, d
        else:
            continue
        k = g if b == i else d
        debut, suite = types[a] in ('begin', 'single'), types[b] in ('begin', 'middle')
        ligne[k] = dict(ligne[k], t=ligne[a]['t'] + '‿' + ligne[b]['t'])
        types[k] = ('begin' if debut else 'middle') if suite else ('single' if debut else 'end')
        posees.discard(k)  # une note ne reçoit pas trois mots


def _syllabes_sous(k, sst, syl, style_p, x0, x1, etiquettes_aussi=False):
    """Syllabes écrites entre la portée k et la suivante du système, indications et accords écartés."""
    st = sst[k]
    dessous = sst[k + 1].top if k + 1 < len(sst) else st.bottom + 9 * st.sp
    # styles des paroles de cette portée : celui de la page, et celui d'un mot coupé par un trait d'union plus près
    # d'elle que de la suivante (voix d'hommes aux paroles propres, écrites dans une autre police)
    styles = {style_p} | {texte_pdf.style(s) for s in syl if s['lie'] and x0 - st.sp < s['x'] < x1 + st.sp
                          and 0 < s['y'] - st.bottom < dessous - s['y']}
    mine = []
    for s in syl:
        etiquette = texte_pdf.ETIQUETTE.match(s['t'])
        if etiquettes_aussi and etiquette and s['x'] < x1 + st.sp and st.bottom < s['y'] < dessous - 1.2 * st.sp:
            mine.append(s)  # (écrite plus petit que les paroles, et parfois avant le début de la portée)
            continue
        if style_p and s['taille'] < MINUSCULE * style_p[1]:
            continue  # note du graveur en tout petit (« ranges » sous les ambitus) : elle décalerait les couplets
        # jusqu'à la portée suivante du système, aussi loin qu'elle soit (5 couplets superposés vont à plus de 16
        # interlignes sous la portée)
        if not (x0 - st.sp < s['x'] < x1 + st.sp) or not (st.bottom < s['y'] < dessous - 1.2 * st.sp):
            continue
        if dessous - s['y'] < min(s['y'] - st.bottom, 3 * st.sp) and texte_pdf.style(s) not in styles:
            continue  # plus près de la portée du dessous, et pas dans le style des paroles : accord, indication
        if etiquette:
            continue
        # syllabe reliée par un trait d'union (A-pri-te, Cre-a-tor) : toujours une parole
        gauche = max((o for o in syl if abs(o['y'] - s['y']) < 1 and o['x'] < s['x']), key=lambda o: o['x'],
                     default=None)
        if s['lie'] or (gauche is not None and gauche['lie'] and s['x0'] - gauche['x'] < 250):
            mine.append(s)
            continue
        if texte_pdf.BOUCHE_FERMEE.match(s['t']):
            mine.append(dict(s, muet=True))  # garde le rang de sa ligne, mais ne se chante pas
            continue
        if texte_pdf.indication(s, syl):
            continue
        mine.append(s)
    return mine


def _lignes_paroles(mine, sp):
    """Lignes de paroles [ligne de base, syllabes], de haut en bas, sans les chiffrages d'accords."""
    lignes_y = []
    for s in sorted(mine, key=lambda s: s['y']):
        if lignes_y and s['y'] - lignes_y[-1][0] < sp:
            lignes_y[-1][1].append(s)
        else:
            lignes_y.append([s['y'], [s]])
    # chiffrages d'accords (Fa, Do/Fa, Solm7, A) : une ligne qui en est faite surtout les perd tous ; sur une
    # ligne de paroles, une syllabe qui leur ressemble (« A » italien, « Si » latin) reste une parole, sauf un
    # chiffrage sans ambiguïté (Solm7, Do/Fa, Ré4)
    for ly in lignes_y:
        acc = [s for s in ly[1] if not s['lie'] and texte_pdf.ACCORD.match(s['t'])]
        if 2 * len(acc) < len(ly[1]):
            acc = [s for s in acc if re.search(r'[m0-9#b♯♭/°+]|sus|maj|dim|add', s['t'][1:])]
        # (un chiffrage avec un chiffre, « Ré4 », reste un accord même rattaché par erreur au trait d'union d'une
        # ligne de paroles voisine)
        acc += [s for s in ly[1] if s['lie'] and texte_pdf.ACCORD.match(s['t']) and re.search(r'\d', s['t'][1:])]
        ly[1] = [s for s in ly[1] if not any(s is a for a in acc)]
    return [ly for ly in lignes_y if ly[1]]


def _attaques_de(notes):
    """Une attaque par instant (la note la plus haute de l'accord), de gauche à droite."""
    attaques = {}
    for n in notes:
        if n['t'] not in attaques or n['pitch'] > attaques[n['t']]['pitch']:
            attaques[n['t']] = n
    return sorted(attaques.values(), key=lambda n: n['_x'])


def _pose_ligne(ligne, att, prec, sp):
    """Pose une ligne de paroles sur des attaques : (types des syllabes, {rang de la syllabe: rang de l'attaque}, la ligne
    finit au milieu d'un mot). Chaque attaque prend la syllabe la plus proche (distance à la boîte du mot : un mot long
    aligné à gauche sur une note de récitation la recouvre), une syllabe par attaque."""
    types = []
    for s in ligne:
        types.append(('middle' if prec else 'begin') if s['lie'] else ('end' if prec else 'single'))
        prec = s['lie']
    paires = []
    for i, s in enumerate(ligne):
        bx0, bx1 = s['x0'], 2 * s['x'] - s['x0']
        for j, a in enumerate(att):
            c = a['_x']  # milieu de la tête
            d = max(bx0 - c, c - bx1, 0)
            if d <= 3 * sp:
                paires.append((d, abs(c - s['x']), i, j))
    pose, prise = {}, set()
    for d, _, i, j in sorted(paires):
        if i not in pose and j not in prise:
            pose[i] = j
            prise.add(j)
    _elisions(ligne, types, pose, att, sp)
    return types, pose, prec


def _paroles_nommees(sst, idx, syl, parties, mrec, voisins, etat, cles, style_p, par_portee):
    """Système où des étiquettes (« T.{ », « A&T: ») disent quels pupitres chantent un texte : voix_paroles.nomme. Renvoie
    les rangs des portées dont les paroles sont posées."""
    x0, x1, sp = mrec[0]['x'][0], mrec[-1]['x'][1], sst[0].sp
    credits_ = [s for s in syl if texte_pdf.CREDIT.match(s['t'])]
    syl = [s for s in syl if not (texte_pdf.ETIQUETTE.match(s['t']) and any(
        abs(c['y'] - s['y']) < 4 * s['taille'] for c in credits_))]
    if not etat.get('suite') and not any(texte_pdf.ETIQUETTE.match(s['t']) for s in syl) or any(
            n['_recit'] for ns in par_portee for n in ns):
        etat.clear()
        return set()
    zones = {k: [s for ly in _lignes_paroles(_syllabes_sous(k, sst, syl, style_p, x0, x1, True), 0.35 * sst[k].sp)
                 for s in ly[1]] for k in range(len(sst))}
    # texte au-dessus du système : seulement ce que nomme une étiquette
    haut = max(sst[0].top - 9 * sp, (voisins[0] + sst[0].top) / 2 if voisins[0] is not None else 0)
    zones[-1] = [s for s in syl if haut < s['y'] < sst[0].top and s['x'] < x1 + sp
                 and (texte_pdf.ETIQUETTE.match(s['t']) or texte_pdf.style(s) == style_p)
                 and (texte_pdf.ETIQUETTE.match(s['t']) or not texte_pdf.indication(s, syl))]
    qui = voix_paroles.pupitres([parties[p]['nom'] or '' for p in idx], cles)
    ns = {m['n'] for m in mrec}
    portees = [{'qui': q, 'notes': par_portee[k], 'silences': [s for s in parties[idx[k]]['silences'] if s['mesure'] in ns],
                'lie': parties[idx[k]].setdefault('_lie_fin', {})} for k, q in enumerate(qui)]

    def pose(ligne, notes, prec):
        ligne = [s for s in ligne if not s.get('muet')]
        att = _attaques_de(notes)
        types, places, _ = _pose_ligne(ligne, att, prec, sp)
        return [(att[j]['t'], att[j]['_x'], {'texte': ligne[i]['t'], 'syl': types[i]}) for i, j in sorted(places.items())]
    if not voix_paroles.nomme(zones, portees, mrec, voix_paroles.principal(syl), etat, pose, sp):
        etat.clear()
        return set()
    return {k for k, q in enumerate(qui) if q}


def _paroles(sst, idx, syl, parties, mrec, voisins=(None, None), etat=None, cles=()):
    """Syllabes du texte du PDF posées sous leur note (couplets = lignes successives)."""
    if not mrec:
        return
    x0, x1 = mrec[0]['x'][0], mrec[-1]['x'][1]
    style_p = texte_pdf.style_paroles(syl)
    if voisins[1] is not None:
        # ligne nommée (« S.{ Glory to God ») écrite au-dessus du système suivant : pas sous la dernière portée de celui-ci
        milieu = (sst[-1].bottom + voisins[1]) / 2
        nommees = [s['y'] for s in syl if milieu < s['y'] < voisins[1] and texte_pdf.ETIQUETTE.match(s['t'])]
        syl = [s for s in syl if not any(abs(s['y'] - y) < 1 for y in nommees)]
    par_portee = [[n for n in parties[p]['notes'] if n.get('_k') == k and mrec[0]['n'] <= n['mesure'] <= mrec[-1]['n']]
                  for k, p in enumerate(idx)]
    faites = _paroles_nommees(sst, idx, syl, parties, mrec, voisins, {} if etat is None else etat, cles, style_p, par_portee)
    transmises = []  # syllabes écrites sous une portée qui se tait : à celle du dessous
    for k, st in enumerate(sst):
        p = parties[idx[k]]
        notes = par_portee[k]
        if k in faites:
            transmises = []
            continue
        mine = _syllabes_sous(k, sst, syl, style_p, x0, x1)

        def mesure(s):
            return next((m['n'] for m in mrec if m['x'][0] <= s['x'] <= m['x'][1]), None)
        if transmises and notes:
            siennes, chantees = {mesure(s) for s in mine}, {n['mesure'] for n in notes}
            mine = mine + [s for s in transmises if mesure(s) in chantees and mesure(s) not in siennes]
        transmises = []
        if k + 1 < len(sst) and par_portee[k + 1] and not (
                parties[idx[k + 1]].get('accolade') and not p.get('accolade')):
            chantees, suivantes = ({n['mesure'] for n in ns} for ns in (notes, par_portee[k + 1]))
            transmises = [s for s in mine if mesure(s) in suivantes - chantees and not any(
                s['x0'] - st.sp < n['_x'] < 2 * s['x'] - s['x0'] + st.sp for n in notes)]
            mine = [s for s in mine if not any(s is t for t in transmises)]
        if not notes:
            continue
        att = _attaques_de(notes)
        # mot coupé en fin de système (« ai-ma- » | « ble ») : sa suite, au système suivant, n'est pas un mot seul
        suite_mot, fin_mot = p.get('_lie_fin', {}), {}
        for v, (_, ligne) in enumerate(_lignes_paroles(mine, st.sp)):
            ligne = sorted((s for s in ligne if not s.get('muet')), key=lambda s: s['x'])
            types, pose, fin_mot[v] = _pose_ligne(ligne, att, suite_mot.get(v, False), st.sp)
            recit = None  # note de récitation (psalmodie) en cours : les syllabes suivantes s'y ajoutent
            for i, s in enumerate(ligne):
                if i in pose:
                    a = att[pose[i]]
                    # une voix qui tient sa note (liaison) pendant que l'autre attaque ne prend pas sa syllabe
                    attaquent = any(n['t'] == a['t'] and not n.get('liee') for n in notes)
                    for n in notes:
                        if n['t'] == a['t'] and not (attaquent and n.get('liee')):
                            n['paroles'][v + 1] = {'texte': s['t'], 'syl': types[i]}
                            # (bord gauche de la syllabe, bord droit de celle d'avant)
                            avant = 2 * ligne[i - 1]['x'] - ligne[i - 1]['x0'] if i else -1e9
                            n.setdefault('_bords', {})[v + 1] = s['x0'], avant
                    recit = a if a.get('_recit') else None
                elif recit is not None and s['x'] > recit['_x'] \
                        and not any(recit['_x'] < a['_x'] < s['x0'] for a in att):
                    for n in notes:
                        if n['t'] == recit['t'] and v + 1 in n['paroles']:
                            n['paroles'][v + 1].setdefault('suite', []).append((s['t'], types[i]))
        p['_lie_fin'] = fin_mot
        _syllabes_au_depart(notes)
    deux = [k not in faites and voix_paroles.lignes_de_voix(ns) for k, ns in enumerate(par_portee)]
    for k in range(1, len(sst)):
        if k not in faites and not deux[k]:
            voix_paroles.par_le_rythme(par_portee[k - 1], par_portee[k])


def _tempos(sg, sst, mrec, page):
    """Indications « ♩ = 90 » au-dessus du système : figure de note puis nombre écrit à sa droite."""
    out = []
    spans = []
    for b in texte_pdf.texte_brut(page)['blocks']:
        for ln in b.get('lines', []):
            for s in ln['spans']:
                spans.append((''.join(c['c'] for c in s['chars']), s['origin'][0], s['origin'][1]))
    sp = sst[0].sp
    # « = nombre » dans la bande au-dessus du système ; la figure juste à gauche du signe est reconnue par sa forme,
    # quelle que soit la police (« q » de Finale ou de Sibelius, police sans table, figure dessinée, point de la
    # noire pointée : metronome.figure_pdf) ; à défaut, par son caractère SMuFL
    for eg in metronome.egalites_pdf(page, sst[0].top - 8 * sp, sst[0].top + 0.5 * sp):
        u = metronome.figure_pdf(page, eg)
        if u is None:
            g = next((g for g in sg if g.c in MESURE_TEMPO and 0 < eg['x'] - g.x < 4 * sp
                      and abs(g.y - eg['y']) < 1.5 * sp), None)
            if g is None:
                continue
            u = float(MESURE_TEMPO[g.c])
        mes = next((m_ for m_ in mrec if m_['x'][0] - 3 * sp <= eg['x'] <= m_['x'][1]), mrec[0])
        out.append({'t': mes['debut'], 'qpm': eg['nombre'] * u})
    # « rit. », « accel. », « a tempo » (module agogique) : texte seul sur sa ligne de base dans le système (une
    # ligne de paroles porte bien d'autres syllabes : « Spi-rit. » n'en est pas un), posé au temps (noire) où commence son abscisse
    x0, x1 = mrec[0]['x'][0], mrec[-1]['x'][1]
    haut, bas = sst[0].top - 6 * sp, sst[-1].bottom + 4 * sp
    for txt, x, y in spans:
        if not (haut < y < bas and x0 - sp <= x <= x1) or not agogique.classe(txt)[0]:
            continue
        if sum(1 for _, x2, y2 in spans if abs(y2 - y) < 0.3 * sp and x0 - sp <= x2 <= x1) > 3:
            continue
        mes = next((m_ for m_ in mrec if x <= m_['x'][1]), mrec[-1])
        a, b = mes['x']
        r = min(max((x - a) / max(b - a, 1e-6), 0.0), 1.0)
        out.append({'t': mes['debut'] + int(float(mes['duree']) * r), 'texte': txt.strip()})  # au temps où il commence
    # mots de tempo (« Andante », « Calme et recueilli ») au-dessus du système, hors ligne de paroles : dernier
    # recours de lire_modele quand aucun métronome n'est écrit (metronome.par_les_mots)
    for txt, x, y in spans:
        if not (sst[0].top - 8 * sp < y < sst[0].top and x0 - 15 * sp <= x <= x1) or not metronome.tempo_mots(txt):
            continue
        if sum(abs(y2 - y) < 0.3 * sp and x0 - sp <= x2 <= x1 for _, x2, y2 in spans) > 3:  # ligne de paroles
            continue
        out.append({'t': mrec[0]['debut'], 'mot': txt.strip()})
    return out


def _lignes_texte(page, _cache={}):
    """Lignes de texte de la page : [(texte, bbox)] (lues une fois par page)."""
    if _cache.get('page') is not page:
        out = []
        for b in page.get_text('dict')['blocks']:
            for ln in b.get('lines', []):
                txt = ' '.join(s['text'] for s in ln['spans']).strip()
                if txt:
                    out.append((txt, ln['bbox']))
        _cache.update(page=page, out=out)
    return _cache['out']


def _textes_fredonne(sst, idx, mrec, page, parties):
    """Indications de fredonnement ou de vocalise (« bouche fermée », « b.f. », « hum », « en "Ou" » : fredonne.py)
    écrites dans le système : partie['textes'] += [{t, texte}]. Le texte vaut pour la portée qu'il suit de près (zone
    des paroles, jusqu'à 5 interlignes sous elle), sinon pour celle qu'il précède (jusqu'à 3 interlignes au-dessus) ;
    il commence à la note sous laquelle il commence."""
    sp = sst[0].sp
    x0, x1 = mrec[0]['x'][0], mrec[-1]['x'][1]
    for txt, bbox in _lignes_texte(page):
        if len(txt.split()) > 6 or not fredonne.mode_texte(txt, phrase=True):
            continue  # une ligne de paroles porte bien plus de mots
        xa, ya, _, yb = bbox
        y = (ya + yb) / 2
        if not x0 - 3 * sp <= xa <= x1:
            continue
        dessous = [k for k, st in enumerate(sst) if st.bottom < y <= st.bottom + 5 * sp]
        dessus = [k for k, st in enumerate(sst) if st.top - 3 * sp <= y < st.top]
        k = max(dessous, key=lambda k: sst[k].bottom) if dessous else (
            min(dessus, key=lambda k: sst[k].top) if dessus else None)
        if k is None:
            continue
        # temps : la note sous laquelle le texte commence (la dernière tête à moins d'un interligne et demi après
        # son bord gauche), sinon la première note du système, sinon d'après l'abscisse dans la mesure
        ns = {m_['n'] for m_ in mrec}
        notes = sorted((n for n in parties[idx[k]]['notes'] if n.get('mesure') in ns and '_x' in n),
                       key=lambda n: n['_x'])
        avant = [n for n in notes if n['_x'] <= xa + 1.5 * sp]
        if notes:
            t = (avant[-1] if avant else notes[0])['t']
        else:
            mes = next((m_ for m_ in mrec if xa <= m_['x'][1]), mrec[-1])
            a, b_ = mes['x']
            r = min(max((xa - a) / max(b_ - a, 1e-6), 0.0), 1.0)
            t = mes['debut'] + int(float(mes['duree']) * r)
        parties[idx[k]].setdefault('textes', []).append({'t': t, 'texte': txt})


def _portees_glyphes(gl, portees, supp):
    """Portée de chaque symbole de la page (attribut portee) : la plus proche (systèmes serrés), sauf pour une tête hors
    de cette portée que ses lignes supplémentaires relient à une autre (ronde très grave sous un système, plus près du
    suivant) ; une altération ou un point hors de sa portée la plus proche suit la tête qu'il accompagne."""
    milieux = [(p.top + p.bottom) / 2 for p in portees]
    for g in gl:
        g.portee = min(range(len(portees)), key=lambda i: abs(g.y - milieux[i]))

    def echelle(h, st):
        # toutes les lignes supplémentaires entre la portée et la tête sont là, à l'abscisse de la tête
        sens, bord = (1, st.bottom) if h.y > st.bottom else (-1, st.top)
        n = int(sens * (h.y - bord) / st.sp + 0.25)
        return n >= 1 and all(any(x0 < h.x + h.w and x1 > h.x and abs(y - bord - sens * j * st.sp) < 0.25 * st.sp
                                  for x0, x1, y in supp) for j in range(1, n + 1))

    def dehors(g, marge):
        st = portees[g.portee]
        return not (st.top - marge * st.sp <= g.y <= st.bottom + marge * st.sp)
    tetes = [g for g in gl if g.c in TETES]
    for h in tetes:
        st = portees[h.portee]
        if not dehors(h, 1.2) or echelle(h, st):
            continue
        # la portée voisine de l'autre côté de la tête
        autres = [i for i, p in enumerate(portees) if (p.top > h.y if h.y > st.bottom else p.bottom < h.y)]
        i = min(autres, key=lambda i: abs(h.y - milieux[i]), default=None)
        if i is not None and echelle(h, portees[i]):
            h.portee = i
    for g in gl:
        if (g.c not in ALTERATIONS and g.c != POINT) or not dehors(g, 1):
            continue
        sp = portees[g.portee].sp
        if g.c == POINT:
            cands = [(g.x - h.x - h.w, h) for h in tetes if 0 <= g.x - h.x - h.w < 2.5 * sp and abs(g.y - h.y) < 0.8 * sp]
        else:
            cands = [(h.x - g.x, h) for h in tetes if 0 < h.x - g.x < 3.5 * sp and abs(g.y - h.y) < 0.3 * sp]
        if cands:
            g.portee = min(cands, key=lambda c: c[0])[1].portee


def _lignes_supp(page, sp, _cache={}):
    """Traits horizontaux courts de la page (lignes supplémentaires) : [(x0, x1, y)]."""
    if _cache.get('page') is not page or _cache.get('sp') != sp:  # la page elle-même (un id peut être réutilisé)
        out = []
        for d in texte_pdf.traces(page):
            for it in d['items']:
                if it[0] == 'l' and abs(it[1].y - it[2].y) < 0.3 and 1.0 * sp < abs(it[1].x - it[2].x) < 4 * sp:
                    out.append((min(it[1].x, it[2].x), max(it[1].x, it[2].x), it[1].y))
                elif it[0] == 're' and it[1].height < 0.4 * sp and 1.0 * sp < it[1].width < 4 * sp:
                    out.append((it[1].x0, it[1].x1, (it[1].y0 + it[1].y1) / 2))
        _cache.update(page=page, sp=sp, out=out)
    return _cache['out']


def _tempo_image(chemin):
    """Indication « figure = nombre » au-dessus du premier système lue sur le rendu de la page 1, quand le texte du
    PDF n'en donne aucune (texte converti en contours par Finale ou un pilote d'impression) : même lecture que pour
    un scan (metronome.lit_image). [{t: 0, qpm}] ou []."""
    try:
        with pymupdf.open(str(chemin)) as doc:
            pix = doc[0].get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
        gris = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
        cession.cede()
        lus = metronome.lit_image(gris)
    except Exception:  # noqa: BLE001 - lecteur de texte absent ou page illisible : pas de tempo
        return []
    return [{'t': F(0), 'qpm': lus[0]['qpm']}] if lus else []


def _sans_parties_separees(modele):
    """PDF qui contient la partition puis, à la suite, les parties séparées de ses voix (une ou deux portées, chacune
    depuis le début) : lues bout à bout, la pièce se chanterait plusieurs fois. Ne garde que la partition. Il faut que
    tout ce qui la suit se découpe en blocs de même longueur, chacun commençant une page et recopiant, notes et paroles,
    des portées de la partition, moins nombreuses qu'elle (un couplet repris à moins de voix a d'autres paroles)."""
    mes = modele['mesures']
    longueurs = [n for n in range(1, len(mes) // 2 + 1) if len(mes) % n == 0
                 and all(mes[a]['page'] != mes[a - 1]['page'] for a in range(n, len(mes), n))]
    if not longueurs:
        return
    # (comparées mesure par mesure : une mesure lue trop courte dans une partie ne décale pas toute la suite)
    rang, temps = {}, [m['debut'] for m in mes]
    for k, p in enumerate(modele['portees']):
        for x in p['notes']:
            i = bisect.bisect_right(temps, x['t']) - 1
            rang.setdefault(i, {}).setdefault(k, {})[x['t'] - temps[i], x['pitch'], x['dur']] = x.get('paroles') or {}

    def bloc(a, n):
        """Portées qui chantent dans les n mesures depuis la a-ième : {portée: {note: paroles}}."""
        out = {}
        for i in range(n):
            for k, notes in rang.get(a + i, {}).items():
                out.setdefault(k, {}).update({(i,) + x: v for x, v in notes.items()})
        return out

    def recopie(b, ref):
        communes = b.keys() & ref.keys()
        return len(communes) >= 0.9 * max(len(b), len(ref)) and sum(b[x] == ref[x] for x in communes) >= 0.8 * len(communes)
    for n in longueurs:
        partition = bloc(0, n)
        if all(0 < len(b) < len(partition) and all(any(recopie(v, ref) for ref in partition.values()) for v in b.values())
               for b in (bloc(a, n) for a in range(n, len(mes), n))):
            fin = mes[n]['debut']
            modele['mesures'] = mes[:n]
            for p in modele['portees']:
                for cle in ('notes', 'silences', 'textes'):
                    p[cle] = [x for x in p[cle] if x['t'] < fin]
            for cle in ('tempos', 'indications'):
                modele[cle] = [x for x in modele[cle] if x['t'] < fin]
            modele['alertes'] = [a for a in modele['alertes'] if not a.get('mesure') or int(a['mesure']) <= n]
            return


def _boites(mes):
    """Place de chaque mesure sur l'image de sa page, au format de doute.places (fractions de la largeur et de la
    hauteur de la page) : {'page', 'x0', 'x1' (la mesure), 'sx0', 'sx1', 'y0', 'y1' (le système, paroles comprises),
    'portees', 'ratio'}. Le système s'arrête avant les portées du système voisin."""
    par_page = defaultdict(list)
    for m in mes:
        if not any(c is m['cadre'] for c in par_page[m['page']]):
            par_page[m['page']].append(m['cadre'])
    out = []
    for m in mes:
        c, sp = m['cadre'], m['cadre']['sp']
        haut, bas = c['portees'][0][0], c['portees'][-1][1]
        # (un système voisin est au-dessus ou au-dessous, et partage une partie de la largeur)
        voisins = [v for v in par_page[m['page']] if v is not c and v['x0'] < c['x1'] and v['x1'] > c['x0']]
        y0 = max([haut - 4 * sp] + [v['portees'][-1][1] + sp for v in voisins if v['portees'][-1][1] < haut])
        y1 = min([bas + 7 * sp] + [v['portees'][0][0] - sp for v in voisins if v['portees'][0][0] > bas])
        y0, y1 = min(y0, haut - 0.5 * sp), max(y1, bas + 0.5 * sp)
        L, H = c['page']

        def rect(x0, a, x1, b):
            q = pymupdf.Rect(x0, a, x1, b) * c['tourne']
            return [round(min(1.0, max(0.0, float(v))), 5) for v in (q.x0 / L, q.y0 / H, q.x1 / L, q.y1 / H)]
        x0, h0, x1, h1 = rect(m['x'][0], y0, m['x'][1], y1)
        sx0, _, sx1, _ = rect(c['x0'], y0, c['x1'], y1)
        out.append({'page': m['page'], 'x0': x0, 'x1': x1, 'sx0': sx0, 'sx1': sx1, 'y0': h0, 'y1': h1,
                    'portees': [rect(c['x0'], a, c['x1'], b)[1::2] for a, b in c['portees']], 'ratio': round(L / H, 5)})
    return out


def lire_modele(chemin):
    """Lecture vectorielle convertie au modèle commun (voir lecture.py), ou None si le PDF ne s'y prête pas."""
    r = lit(chemin)
    if r is None:
        return None
    mes = r['mesures']
    fin = mes[-1]
    # dernière mesure de la pièce : incomplète permise
    alertes = [a for a in r['alertes'] if not (a.get('court') and a.get('mesure') == str(fin['n']))]
    boites = _boites(mes)
    mesures = [{'n': m['n'], 'num': str(m['n']), 'orig': i, 'passage': 1, 'debut': m['debut'], 'duree': m['duree'],
                'ts': m['ts'], 'page': m['page'], 'ytop': m['ytop'], 'xsys': m['xsys'], 'sp': m['sp'],
                'boite': boites[i]}
                for i, m in enumerate(mes)]
    # rang du système (dans l'ordre de lecture) : sert à placer les titres de parties (module parties)
    sy = -1
    for i, m in enumerate(mesures):
        if not i or (m['page'], m['ytop']) != (mesures[i - 1]['page'], mesures[i - 1]['ytop']):
            sy += 1
        m['sys'] = sy
    portees = []
    for p in r['parties']:
        notes = [{k: v for k, v in n.items() if not k.startswith('_')} for n in p['notes']]
        notes.sort(key=lambda n: (n['t'], -n['pitch']))
        cle = 'G8b' if p['cle'] == 'G' and TENOR.match((p['nom'] or '').strip()) else p['cle'] or 'G'
        portees.append({'nom': p['nom'], 'cle': cle, 'armure': p.get('fifths', 0), 'notes': notes,
                        'silences': [{k: v for k, v in n.items() if not k.startswith('_')} for n in p['silences']],
                        'instrument': '', 'textes': p.get('textes', []),
                        **({'accolade': True} if p.get('accolade') and r['a_part'] else {})})
    for a in alertes:
        a.pop('court', None)
    tempos = sorted({t['t']: t for t in r['tempos'] if 'qpm' in t}.values(), key=lambda t: t['t'])
    cession.cede()
    if not tempos:
        tempos = _tempo_image(chemin)
        cession.cede()
    if not tempos:
        tempos = metronome.par_les_mots([{'t': t['t'], 'texte': t['mot']} for t in r['tempos'] if 'mot' in t])
    indications = [{'t': t['t'], 'texte': t['texte']} for t in r['tempos'] if 'texte' in t]
    modele = {'titre': None, 'source': 'PDF numérique (lecture exacte)', 'mesures': mesures, 'tempos': tempos,
              'portees': portees, 'alertes': alertes, 'reprises': False, 'tetes_vues': r['tetes_vues'],
              'indications': indications}
    _sans_parties_separees(modele)
    fredonne.applique(modele)
    cession.cede()
    return agogique.applique(modele)


def fiabilite(modele, portees=None):
    """Part des mesures (portée par portée) dont chaque voix remplit exactement la mesure ; portees : rangs des
    seules portées à compter (toutes sinon). Une alerte sans portée compte toujours."""
    total = len(modele['mesures']) * max(1, len(modele['portees']) if portees is None else len(portees))
    fausses = len({(a['mesure'], a['portee']) for a in modele['alertes'] if a.get('mesure')
                   and (portees is None or a['portee'] is None or a['portee'] in portees)})
    return 1 - fausses / max(1, total)
