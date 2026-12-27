"""Petit graveur de partitions de test : fabrique un PDF « de logiciel » dont on connaît la vérité exacte.

Les partitions de la chorale restent hors du dépôt ; pour éprouver le lecteur vectoriel sans elles, on grave ici
des pièces minuscules avec PyMuPDF, dans une police musicale fabriquée à la volée (fontTools). Chaque « saveur » de
police imite un encodage réel rencontré dans la base : SMuFL (Leland), Sonata (Finale, Mac / Windows / zone F0xx /
« Symbol décalé d'un cran »), MuseScore 2 (zone privée E1xx, taille nominale fausse), LilyPond (noms de glyphes
CFF), Sibelius (point dans Opus Special). Les tables de codes ci-dessous sont écrites d'après les polices, pas
recopiées du lecteur : casser une table du lecteur fait échouer les tests.

Unités : tout est en interlignes (sp) ; 1 em de police = 4 interlignes (convention SMuFL).
"""
import io
import math
from dataclasses import dataclass, field
from fractions import Fraction as F
from functools import lru_cache

import pymupdf
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

SP = 6.0       # interligne en points
EM = 1000      # unités par em ; 1 interligne = EM / 4
U = EM / 4

# --- symboles : nom interne -> code SMuFL --------------------------------------------------------
SMUFL = {'noire': 0xE0A4, 'blanche': 0xE0A3, 'ronde': 0xE0A2, 'carree': 0xE0A0, 'cle_sol': 0xE050, 'cle_fa': 0xE062,
         'cle_sol8p': 0xE057,  # clé de sol au « (8) » entre parenthèses (MuseScore 3)
         'c_barre': 0xE08B,  # chiffrage ¢
         'diese': 0xE262, 'bemol': 0xE260, 'becarre': 0xE261, 'point': 0xE1E7, 'crochet_haut': 0xE240,
         'crochet_bas': 0xE241, 'pause': 0xE4E3, 'demi_pause': 0xE4E4, 'soupir': 0xE4E5, 'demi_soupir': 0xE4E6,
         **{f'chiffre{i}': 0xE080 + i for i in range(10)}, **{f'nolet{i}': 0xE880 + i for i in range(10)}}
# octets des polices de type Sonata (Maestro de Finale, Opus de Sibelius) : documentation des polices Sonata
SONATA = {'noire': 0xCF, 'blanche': 0xFA, 'ronde': 0x77, 'carree': 0x57, 'cle_sol': 0x26, 'cle_fa': 0x3F,
          'diese': 0x23, 'bemol': 0x62, 'becarre': 0x6E, 'point': 0x2E, 'crochet_haut': 0x6A, 'crochet_bas': 0x4A,
          'pause': 0xB7, 'demi_pause': 0xEE, 'soupir': 0xCE, 'demi_soupir': 0xE4,
          **{f'chiffre{i}': 0x30 + i for i in range(10)}}
# police MScore de MuseScore 2 (zone privée)
MUSESCORE2 = {'noire': 0xE12D, 'blanche': 0xE12C, 'ronde': 0xE12B, 'carree': 0xE12A, 'cle_sol': 0xE19E,
              'cle_fa': 0xE19C, 'diese': 0xE10E, 'bemol': 0xE114, 'becarre': 0xE113, 'point': 0xE127,
              'crochet_haut': 0xE190, 'crochet_bas': 0xE194, 'pause': 0xE100, 'demi_pause': 0xE101,
              'soupir': 0xE107, 'demi_soupir': 0xE109, **{f'chiffre{i}': 0x30 + i for i in range(10)}}
# noms des glyphes de la police Feta / Emmentaler de LilyPond
LILYPOND = {'noire': 'noteheads.s2', 'blanche': 'noteheads.s1', 'ronde': 'noteheads.s0', 'carree': 'noteheads.sM1',
            'cle_sol': 'clefs.G', 'cle_fa': 'clefs.F', 'diese': 'accidentals.sharp', 'bemol': 'accidentals.flat',
            'becarre': 'accidentals.natural', 'point': 'dots.dot', 'crochet_haut': 'flags.u3',
            'crochet_bas': 'flags.d3', 'pause': 'rests.0', 'demi_pause': 'rests.1', 'soupir': 'rests.2',
            'demi_soupir': 'rests.3',
            **{f'chiffre{i}': n for i, n in enumerate(['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven',
                                                        'eight', 'nine'])}}
# encodage de la police Symbol (Adobe) pour les octets utiles au « Symbol décalé »
SYMBOL_ADOBE = {0x22: '∀', 0x24: '∃', 0x27: '∋', 0x2A: '∗', 0x2D: '−', 0x40: '≅', 0x49: 'Ι', 0x51: 'Θ', 0x61: 'α',
                0x69: 'ι', 0x71: 'θ'}


def _ellipse(pen, cx, cy, rx, ry, sens=1, n=28):
    pts = [(cx + rx * math.cos(2 * math.pi * k / n), cy + sens * ry * math.sin(2 * math.pi * k / n)) for k in range(n)]
    pen.moveTo(pts[0])
    for p in pts[1:]:
        pen.lineTo(p)
    pen.closePath()


def _rect(pen, x0, y0, x1, y1):
    pen.moveTo((x0, y0))
    pen.lineTo((x0, y1))
    pen.lineTo((x1, y1))
    pen.lineTo((x1, y0))
    pen.closePath()


# dessin et chasse (en unités) de chaque symbole ; y = 0 sur la ligne de base, y > 0 vers le haut
CHASSE = {'noire': 296, 'blanche': 296, 'ronde': 400, 'carree': 420, 'cle_sol': 660, 'cle_fa': 680, 'cle_sol8p': 660, 'diese': 250,
          'bemol': 230, 'becarre': 180, 'point': 100, 'crochet_haut': 260, 'crochet_bas': 260, 'pause': 300,
          'accolade': 80, 'demi_pause': 300, 'soupir': 270, 'demi_soupir': 250, 'texte3': 300, 'c_barre': 300}


def _dessine(pen, nom, k=1.0):
    """k : échelle du dessin dans l'em (MuseScore 2 : taille nominale double, dessin moitié)."""
    def E(cx, cy, rx, ry, sens=1):
        _ellipse(pen, k * cx, k * cy, k * rx, k * ry, sens)

    def R(x0, y0, x1, y1):
        _rect(pen, k * x0, k * y0, k * x1, k * y1)
    if nom == 'noire':
        E(148, 0, 148, 125)
    elif nom == 'blanche':
        E(148, 0, 148, 125)
        E(148, 0, 85, 45, -1)
    elif nom == 'ronde':
        E(200, 0, 200, 125)
        E(200, 0, 80, 50, -1)
    elif nom == 'carree':
        R(0, -125, 420, 125)
    elif nom in ('cle_sol', 'cle_fa', 'cle_sol8p'):
        R(0, -250 if nom == 'cle_fa' else -400, 600, 250 if nom == 'cle_fa' else 500)
    elif nom == 'point':
        E(50, 0, 50, 50)
    elif nom == 'crochet_haut':
        R(0, -450, 240, 0)
    elif nom == 'crochet_bas':
        R(0, 0, 240, 450)
    elif nom == 'pause':
        R(0, -125, 300, 0)
    elif nom == 'demi_pause':
        R(0, 0, 300, 125)
    elif nom == 'soupir':
        R(0, -350, 250, 350)
    elif nom == 'demi_soupir':
        R(0, -250, 230, 150)
    elif nom in ('diese', 'bemol', 'becarre'):
        R(0, -300, CHASSE[nom] - 20, 300)
    elif nom.startswith(('chiffre', 'nolet')):
        R(0, -125, 220, 125)
    elif nom == 'accolade':
        R(0, 0, 60, 1000)
    elif nom == 'texte3':
        R(0, 0, 260, 700)
    elif nom == 'c_barre':
        R(0, -250, 260, 250)
    else:
        raise ValueError(nom)


def _chasse(nom):
    return 240 if nom.startswith(('chiffre', 'nolet')) else CHASSE[nom]


def _construit(nom_police, carte, k=1.0, cff=False):
    """Police TrueType (ou CFF) : carte = {code Unicode: nom de symbole}. En CFF, les glyphes portent leur nom de
    symbole tel que donné (noms LilyPond)."""
    glyphes = ['.notdef'] + sorted(set(carte.values()))
    fb = FontBuilder(EM, isTTF=not cff)
    fb.setupGlyphOrder(glyphes)
    fb.setupCharacterMap(carte)
    metriques = {}
    if cff:
        dessins = {}
        for g in glyphes:
            base = NOM_DE_LILY.get(g, g) if g != '.notdef' else 'point'
            pen = T2CharStringPen(int(k * _chasse(base)), None)
            _dessine(pen, base, k)
            dessins[g] = pen.getCharString()
        fb.setupCFF(nom_police.replace(' ', ''), {'FullName': nom_police}, dessins, {})
    else:
        dessins = {}
        for g in glyphes:
            pen = TTGlyphPen(None)
            _dessine(pen, g if g != '.notdef' else 'point', k)
            dessins[g] = pen.glyph()
        fb.setupGlyf(dessins)
    for g in glyphes:
        base = NOM_DE_LILY.get(g, g) if g != '.notdef' else 'point'
        metriques[g] = (int(k * _chasse(base)), 0)
    fb.setupHorizontalMetrics(metriques)
    fb.setupHorizontalHeader(ascent=int(800 * k), descent=int(-200 * k))
    ps = nom_police.replace(' ', '')
    # nom complet = nom PostScript : le PDF nomme alors la police comme le texte qu'elle écrit (« Emmentaler-20 »)
    fb.setupNameTable({'familyName': nom_police, 'styleName': 'Regular', 'psName': ps, 'fullName': ps})
    fb.setupOS2()
    fb.setupPost()
    b = io.BytesIO()
    fb.save(b)
    return b.getvalue()


NOM_DE_LILY = {v: k for k, v in LILYPOND.items()}
SYMBOLES = [k for k in SMUFL if not k.startswith('nolet')]


def _symbole_decale(octet):
    """Caractère affiché par un PDF « Symbol décalé d'un cran » pour un octet de la police Sonata."""
    c = octet - 1
    if c in SYMBOL_ADOBE:
        return SYMBOL_ADOBE[c]
    if c < 0x80:
        return chr(c)
    return bytes([octet]).decode('mac_roman')


@dataclass(frozen=True)
class Saveur:
    """Une façon d'écrire les symboles : police, codes, échelle du dessin, police du point et du chiffre de n-olet."""
    police: str
    codes: tuple          # ((symbole, code Unicode affiché), ...)
    echelle: float = 1.0  # dessin dans l'em (taille nominale = 4 sp / échelle)
    cff: bool = False
    police_point: str = ''          # police annexe du point de prolongation (Sibelius : Opus Special)
    code_point: int = 0
    police_nolet: str = ''          # police de texte du chiffre de n-olet ('' : glyphe SMuFL de la police musicale)


def _codes(table, conv):
    return tuple((s, conv(table[s])) for s in SYMBOLES if s in table)


SAVEURS = {
    'smufl': Saveur('Leland', _codes(SMUFL, lambda c: c) + (('nolet3', SMUFL['nolet3']),)),
    'sonata_windows': Saveur('Maestro', _codes(SONATA, lambda b: ord(bytes([b]).decode('cp1252')))),
    'sonata_mac': Saveur('Maestro', _codes(SONATA, lambda b: ord(bytes([b]).decode('mac_roman')))),
    'sonata_f0': Saveur('Maestro', _codes(SONATA, lambda b: 0xF000 + b)),
    'sonata_decale': Saveur('Maestro', _codes(SONATA, lambda b: ord(_symbole_decale(b)))),
    'musescore2': Saveur('MScore', _codes(MUSESCORE2, lambda c: c), echelle=0.5),
    'lilypond': Saveur('Emmentaler-20', tuple((s, 0xF400 + i) for i, s in enumerate(x for x in SYMBOLES if x in LILYPOND)),
                       cff=True),
    'sibelius_aa': Saveur('OpusStd', _codes(SONATA, lambda b: ord(bytes([b]).decode('cp1252'))),
                          police_point='OpusSpecialStd', code_point=0xAA),
    'sibelius_f0aa': Saveur('OpusStd', _codes(SONATA, lambda b: ord(bytes([b]).decode('cp1252'))),
                            police_point='OpusSpecialStd', code_point=0xF0AA),
    'sibelius_tm': Saveur('OpusStd', _codes(SONATA, lambda b: ord(bytes([b]).decode('cp1252'))),
                          police_point='OpusSpecialStd', code_point=0x2122),
    'sibelius_helsinki': Saveur('HelsinkiStd', _codes(SONATA, lambda b: ord(bytes([b]).decode('cp1252'))),
                                police_point='HelsinkiSpecialStd', code_point=0x2122),
}


@lru_cache(maxsize=None)
def police(saveur_nom):
    s = SAVEURS[saveur_nom]
    if s.cff:
        carte = {code: LILYPOND[sym] for sym, code in s.codes}
    else:
        carte = {code: sym for sym, code in s.codes}
    return pymupdf.Font(fontbuffer=_construit(s.police, carte, s.echelle, s.cff))


@lru_cache(maxsize=None)
def police_annexe(nom, code, symbole):
    """Police d'un seul symbole (point de Sibelius, chiffre de n-olet en police de texte)."""
    return pymupdf.Font(fontbuffer=_construit(nom, {code: symbole}))


# --- partition -------------------------------------------------------------------------------------
PAS = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
DEGRE = 'CDEFGAB'


def midi(nom):
    """'C4' -> 60, 'Bb3' -> 58, 'F#5' -> 78."""
    alt = nom.count('#') - nom.count('b')
    return 12 * (int(nom[-1]) + 1) + PAS[nom[0]] + alt


def diatonique(nom):
    return int(nom[-1]) * 7 + DEGRE.index(nom[0])


@dataclass
class Note:
    hauteurs: tuple            # ('C5',) ou accord ('E4', 'C5')
    valeur: F                  # valeur écrite : 4 ronde, 2 blanche, 1 noire, 1/2 croche
    points: int = 0
    paroles: dict = field(default_factory=dict)   # {couplet: (texte, 'begin'|'middle'|'end'|'single')}
    nolet: int = 0             # 3 : triolet (le groupe est formé par les notes consécutives marquées)
    carree: bool = False       # tête carrée sans hampe (récitation de psalmodie)
    hampe: str = ''            # 'haut' / 'bas' / '' (selon la voix)
    cachees: tuple = ()        # hauteurs dont la tête est imprimée en blanc (invisibles sur la page)
    trace: bool = True         # False : ni gravée ni attendue (place tenue dans la voix, accord partagé)
    suite: tuple = ()          # syllabes en plus, à droite d'une note de récitation : ((texte, syl), ...)
    annotations: tuple = ()    # textes libres : ((dx sp, y sp sous le haut de la portée, texte, police, taille), ...)
    liaison: bool = False      # courbe de cette note à la note suivante de la même voix (même dans la mesure suivante) ;
                               # 'pointillé' : au trait, en tirets, du côté des hampes (liaison de certains couplets)
    sans_alteration: bool = False  # altération de la hauteur non imprimée (note d'arrivée d'une liaison de prolongation)
    decale: float = 0.0        # tête décalée vers la droite (sp) : seconde voix à la seconde d'une autre au même instant
    ficta: str = ''            # altération éditoriale ('diese', 'bemol', 'becarre') gravée au-dessus de la portée, sur
                               # la note (musica ficta) ; la hauteur la contient déjà, sans altération devant la tête
    ficta_haut: float = 1.5    # hauteur de son milieu au-dessus de la ligne du haut, en interlignes

    @property
    def duree(self):
        if self.carree:
            return self.valeur  # récitation : durée libre, celle qu'on lui donne
        d = self.valeur * (2 - F(1, 2 ** self.points))
        return d * F(2, 3) if self.nolet == 3 else d


@dataclass
class Silence:
    valeur: F
    decalage: float = 0.0      # en interlignes, vers le haut (silences empilés de deux voix)
    pause: bool = False        # pause de mesure entière (glyphe de pause, durée = la mesure)
    pendue: bool = False       # pause gravée avec le caractère de la demi-pause, pendu sous la ligne du milieu (MuseScore 4.6)
    trace: bool = True

    @property
    def duree(self):
        return self.valeur


@dataclass
class Mesure:
    portees: list              # par portée : liste de voix (liste d'évènements) ; [] = portée vide
    chiffrage: tuple = None    # (3, 4) affiché au début de la mesure
    precaution: tuple = None   # chiffrage de précaution affiché après la dernière barre du système
    chiffrage_portees: tuple = ()  # portées où le chiffrage de la mesure est imprimé (vide : toutes)
    precaution_avant_barre: bool = False  # précaution gravée avant la barre de fin (MuseScore, avant une reprise)
    reprise_fin: bool = False  # barre de reprise (avec ses deux points) à la fin de la mesure
    reprise_debut: bool = False  # barre de début de reprise ||: au début de la mesure, après son chiffrage
    armure: tuple = ()         # nouvelle armure au début de la mesure : ((position, 'diese'|'bemol'), ...), la position
                               # étant le nom de la note sur laquelle l'altération est posée, dans la clé où on la grave
    cles: tuple = ()           # changements de clé au début de la mesure : ((portée, 'G'|'F'), ...)
    armure_avant_cle: bool = False  # armure gravée avant le changement de clé (lue alors dans l'ancienne clé)
    pause_multiple: int = 0    # pause de N mesures : barre épaisse sur la ligne du milieu, N au-dessus (portées vides)
    sans_barre_fin: bool = False  # pas de barre à la fin de la mesure (incipit d'édition ancienne collé à la musique)
    fin_serree: float = 0.0    # distance (sp) de la dernière attaque à la barre de fin (0 : espacement normal)
    largeur: float = 0.0       # largeur imposée (sp), hors clé et chiffrage
    incipit: bool = False      # incipit d'édition ancienne : gravé, mais ne se chante pas (absent de la vérité)


@dataclass
class Portee:
    nom: str = ''
    cle: str = 'G'             # 'G', 'F', ou 'G8p' (clé de sol au « (8) » entre parenthèses, sonne comme 'G')


@dataclass
class Systeme:
    portees: list              # indices des portées de la partition présentes dans ce système
    mesures: list
    barres_traversantes: bool = True   # barres d'un seul trait sur tout le système (sinon une par portée)
    etiquettes: bool = True
    noms: tuple = ()                   # étiquettes propres à ce système (abrégées : « BC »), sinon les noms des portées
    mensurstrich: bool = False         # barres tracées seulement entre les portées (éditions de musique ancienne) : une
                                       # note peut alors enjamber la barre (la suite de la voix commence par une place
                                       # tenue, Note(trace=False), de la durée qui dépasse)
    accolade: tuple = ()               # (première, dernière) portée du système réunies par une accolade « { »
    accolade_style: str = 'caractere'  # 'caractere' géant (MuseScore, Sibelius ; sa taille n'est qu'approchée), 'trace'
                                       # (MuseScore 2), 'moities' (Finale), 'polygones' (Finale
                                       # en petits traits, le ventre un peu plus à gauche que la pointe) ; 'crochet' : un crochet « [ » à la place
    noms_dessus: tuple = ()            # pupitres écrits au-dessus du début de chaque portée (« SA »), '' : rien
    tessiture: str = ''                # étendue des voix avant la musique (« Ranges: ») : ce texte est gravé au-dessus,
                                       # têtes sans hampe, sans chiffrage, absente de la vérité (en tête de partition)
    titre: str = ''                    # titre gravé au-dessus du système, à gauche, en gras (partie de messe)


@dataclass
class Partition:
    portees: list
    systemes: list
    saveur: str = 'smufl'
    chiffrage: tuple = (4, 4)        # None : aucun chiffrage gravé (musique sans mesure)
    paroles_italiques: tuple = (2,)    # couplets écrits en italique
    nolet_texte: str = ''              # police de texte du chiffre de n-olet ('' : glyphe de la police musicale)
    ecart_portees: float = 11.0        # interlignes entre deux portées d'un système
    ecart_couplets: float = 2.2        # interlignes entre deux lignes de paroles
    lignes_irregulieres: tuple = ()    # décalage (en sp) de chaque ligne de portée, pour éprouver la tolérance
    trait_intercale: bool = False      # long trait horizontal entre deux lignes de portée (soufflet, ligature)
    chiffrage_signe: str = ''          # 'c_barre' : le chiffrage du début gravé en signe (¢) au lieu de chiffres


# --- gravure ---------------------------------------------------------------------------------------
X0 = 80.0
LARG_TETE = 296 / U   # interlignes


class _Page:
    def __init__(self, doc, part):
        self.doc, self.part = doc, part
        # A4, élargie au besoin pour que le plus long système tienne sur une ligne
        larg = max([595.0] + [X0 + sum(_largeurs(sy)) + 3 * SP + 40 for sy in part.systemes])
        self.page = doc.new_page(width=larg, height=842)
        self.ecrits = {}   # (police, couleur) -> TextWriter
        # tracés, faits après le texte : le lecteur déduit la découpe d'un texte des tracés qui le suivent (voir
        # texte_pdf._decoupe) ; un texte écrit après tous les tracés hériterait de la découpe suivante
        self.traits = []

    def glyphe(self, sym, x, y, cachee=False):
        s = SAVEURS[self.part.saveur]
        codes = dict(s.codes)
        if sym.startswith('nolet'):
            fnt, code = police(self.part.saveur), codes.get(sym, codes['chiffre' + sym[5:]])
        elif sym == 'point' and s.police_point:
            fnt, code = police_annexe(s.police_point, s.code_point, 'point'), s.code_point
        else:
            fnt, code = police(self.part.saveur), codes[sym]
        taille = 4 * SP / s.echelle
        self._ecrit(fnt, (1, 1, 1) if cachee else (0, 0, 0), (x, y), chr(code), taille)

    def texte(self, x, y, txt, nom='helv', taille=10.0, seul=False):
        fnt = pymupdf.Font(nom) if nom in ('helv', 'heit', 'hebo', 'tiro', 'tiit', 'tibi') else             police_annexe(nom, ord(txt), 'texte3')
        self._ecrit(fnt, (0, 0, 0), (x, y), txt, taille, seul)

    def _ecrit(self, fnt, couleur, pos, txt, taille, seul=False):
        """seul : texte dans son propre bloc (chiffre de n-olet, indication), comme l'écrivent les logiciels."""
        cle = (id(fnt), couleur) if not seul else (len(self.ecrits), 'seul')
        if cle not in self.ecrits:
            self.ecrits[cle] = (pymupdf.TextWriter(self.page.rect, color=couleur), fnt)
        self.ecrits[cle][0].append(pos, txt, font=fnt, fontsize=taille)

    def trait(self, x0, y0, x1, y1, ep=0.6):
        self.traits.append(lambda: self.page.draw_line((x0, y0), (x1, y1), color=(0, 0, 0), width=ep))

    def plein(self, rect):
        self.traits.append(lambda: self.page.draw_rect(rect, color=None, fill=(0, 0, 0)))

    def courbe(self, p0, p1, creux=1.2 * SP):
        """Liaison : croissant plein sous deux têtes, fait de deux courbes de Bézier (comme les logiciels)."""
        def dessine():
            sh = self.page.new_shape()
            (x0, y0), (x1, y1) = p0, p1
            dx = (x1 - x0) / 3
            sh.draw_bezier((x0, y0), (x0 + dx, y0 + creux), (x1 - dx, y1 + creux), (x1, y1))
            sh.draw_bezier((x1, y1), (x1 - dx, y1 + 0.7 * creux), (x0 + dx, y0 + 0.7 * creux), (x0, y0))
            sh.finish(color=None, fill=(0, 0, 0), closePath=True)
            sh.commit()
        self.traits.append(dessine)

    def courbe_pointillee(self, p0, p1, creux=1.2 * SP):
        (x0, y0), (x1, y1) = p0, p1
        dx = (x1 - x0) / 3
        self.traits.append(lambda: self.page.draw_bezier(
            (x0, y0), (x0 + dx, y0 - creux), (x1 - dx, y1 - creux), (x1, y1), color=(0, 0, 0), width=0.7, dashes='[3.5 3.5] 0'))

    def fin(self):
        for tw, _ in self.ecrits.values():
            tw.write_text(self.page)
        for t in self.traits:
            t()


def _y_note(nom, cle, bas):
    ref = diatonique('E4') if cle.startswith('G') else diatonique('G2')
    return bas - (diatonique(nom) - ref) * SP / 2


def _attaques(mesure):
    ts = set()
    for voix_list in mesure.portees:
        for v in voix_list:
            t = F(0)
            for e in v:
                ts.add(t)
                t += e.duree
    return sorted(ts)


def _largeur(mesure):
    return 3 + 4.2 * max(1, len(_attaques(mesure)))


def grave(part, chemin):
    """Grave la partition dans le PDF `chemin` (un système par bande, une page de plus quand elle est pleine)."""
    doc = pymupdf.open()
    pg = _Page(doc, part)
    cles = pg.cles = {}  # clés en vigueur, d'une page à l'autre
    y = 70.0
    for sysi, sy in enumerate(part.systemes):
        hauteur = (len(sy.portees) - 1) * part.ecart_portees * SP + 4 * SP
        if y + hauteur + 14 * SP > 800:
            pg.fin()
            pg = _Page(doc, part)
            pg.cles = cles
            y = 70.0
        if sy.titre:
            pg.texte(X0 - 20, y - 6 * SP, sy.titre, nom='hebo', taille=13)
        _grave_systeme(pg, part, sy, y, not sy.tessiture and all(x.tessiture for x in part.systemes[:sysi]))
        y += hauteur + 14 * SP
    pg.fin()
    _noms_postscript(doc)
    doc.save(str(chemin))
    doc.close()
    return chemin


def _noms_postscript(doc):
    """PyMuPDF nomme une police intégrée « Famille Regular » ; les logiciels de gravure lui donnent son nom PostScript,
    le même que celui que rapporte le texte (« Emmentaler-20 »). On rétablit ce nom."""
    vus = set()
    for page in doc:
        for xref, _ext, _typ, nom, *_ in page.get_fonts():
            if xref in vus or not nom.endswith(' Regular'):
                continue
            vus.add(xref)
            ps = '/' + nom[:-len(' Regular')].replace(' ', '')
            doc.xref_set_key(xref, 'BaseFont', ps)
            desc = doc.xref_get_key(xref, 'DescendantFonts')
            if desc[0] == 'array':
                for ref in desc[1].strip('[]').split(' 0 R'):
                    if ref.strip():
                        doc.xref_set_key(int(ref), 'BaseFont', ps)


def _largeurs(sy):
    larg = []
    for k, m in enumerate(sy.mesures):
        w = (m.largeur or _largeur(m)) * SP
        if k == 0:
            w += 9 * SP           # clé (et chiffrage) avant les notes de la première mesure
        elif m.chiffrage:
            w += 3 * SP
        if m.reprise_debut:
            w += 3 * SP
        if m.armure or m.cles:
            w += (3.5 if m.cles else 0.5) * SP + 1.1 * SP * len(m.armure)
        larg.append(w)
    return larg


def _grave_accolade(pg, style, y0, y1):
    """Accolade (ou crochet) à gauche des portées, de la ligne du haut de la première à celle du bas de la dernière."""
    x0, x1, ym = X0 - 2.0 * SP, X0 - 0.6 * SP, (y0 + y1) / 2
    if style == 'caractere':
        # deux interlignes de moins que sa vraie hauteur : MuseScore l'étire, seul son pied est exact
        pg._ecrit(police_annexe('BravuraText', 0xE000, 'accolade'), (0, 0, 0), (x0, y1), chr(0xE000), y1 - y0 - 2 * SP)
        return

    def dessine(*bouts):
        sh = pg.page.new_shape()
        for ya, yb in bouts:  # du bout replié à droite (ya) à la pointe de gauche (yb), puis retour, un peu plus épais
            h = yb - ya
            xm = (x0 + x1) / 2
            sh.draw_bezier((x1, ya), (xm - 2, ya + h / 3), (x1, ya + 2 * h / 3), (x0, yb))
            sh.draw_bezier((x0, yb), (x1 + 2, ya + 2 * h / 3), (xm, ya + h / 3), (x1, ya))
        sh.finish(color=None, fill=(0, 0, 0), closePath=True)
        sh.commit()
    if style == 'trace':
        pg.traits.append(lambda: dessine((y0, ym), (y1, ym)))
    elif style == 'moities':
        pg.traits.append(lambda: dessine((y0, ym)))
        pg.traits.append(lambda: dessine((y1, ym)))
    elif style == 'polygones':
        # contour relevé sur une édition Heritage Music Press (Finale) : (largeur, hauteur) de 0 à 1, bout -> pointe
        dehors = [(.58, 0), (.3, .048), (.12, .106), (.05, .136), (0, .2), (.04, .276), (.22, .466), (.58, .694), (.7, .826),
                  (.65, .91), (.51, .952), (.13, 1)]
        dedans = [(.39, .986), (.79, .932), (.95, .858), (1, .796), (.92, .694), (.77, .584), (.57, .466), (.28, .276),
                  (.22, .17), (.26, .106), (.38, .048)]

        def moitie(ya, yb):
            def f():
                sh = pg.page.new_shape()
                sh.draw_polyline([(x0 + u * (x1 - x0), ya + v * (yb - ya)) for u, v in dehors + dedans + dehors[:1]])
                sh.finish(color=None, fill=(0, 0, 0), closePath=True)
                sh.commit()
            return f
        pg.traits += [moitie(y0, ym), moitie(y1, ym)]
    elif style == 'crochet':
        def crochet():
            sh = pg.page.new_shape()
            a, b, e = y0 - SP, y1 + SP, 0.5 * SP
            sh.draw_bezier((x1 + 3, a), (x1, a + 2), (x0 + e, a + 3), (x0, a + 3))
            sh.draw_line((x0, a + 3), (x0, b - 3))
            sh.draw_bezier((x0, b - 3), (x0 + e, b - 3), (x1, b - 2), (x1 + 3, b))
            sh.draw_line((x1 + 3, b), (x0 + e, b - 5))
            sh.draw_line((x0 + e, b - 5), (x0 + e, a + 5))
            sh.finish(color=None, fill=(0, 0, 0), closePath=True)
            sh.commit()
        pg.traits.append(crochet)
    else:
        raise ValueError(style)


def _grave_systeme(pg, part, sy, y_haut, premier):
    tops = [y_haut + i * part.ecart_portees * SP for i in range(len(sy.portees))]
    bas = [t + 4 * SP for t in tops]
    larg = _largeurs(sy)
    x1 = X0 + sum(larg) + (3 * SP if any(m.precaution for m in sy.mesures) else 0)
    # lignes de portée (avec, au besoin, un léger désordre et un trait intercalé)
    for i, t in enumerate(tops):
        for li in range(5):
            dy = part.lignes_irregulieres[li] * SP if part.lignes_irregulieres else 0
            pg.trait(X0, t + li * SP + dy, x1, t + li * SP + dy, 0.5)
        if part.trait_intercale:
            pg.trait(X0 + 20, t + 1.5 * SP, X0 + 140, t + 1.5 * SP, 0.4)
        nom = sy.noms[i] if sy.noms else part.portees[sy.portees[i]].nom
        if sy.etiquettes and nom:
            # une étiquette longue (« Basso Continuo ») finit avant la portée, comme dans les logiciels
            pg.texte(min(X0 - 60, X0 - 8 - pymupdf.Font('helv').text_length(nom, 10)), t + 2.4 * SP, nom)
        if sy.noms_dessus and sy.noms_dessus[i]:
            pg.texte(X0 + 5 * SP, t - 2 * SP, sy.noms_dessus[i], 'tiro')
    if sy.tessiture:
        pg.texte(X0 - 30, tops[0] - 5 * SP, sy.tessiture, 'tiro')
    if sy.accolade:
        _grave_accolade(pg, sy.accolade_style, tops[sy.accolade[0]], bas[sy.accolade[1]])
    # trait de début de système (relie les portées)
    pg.trait(X0, tops[0], X0, bas[-1], 0.8)
    pg.liaisons = {}  # (portée, voix) -> départ de la liaison en cours (x, y)
    if not hasattr(pg, 'cles'):
        pg.cles = {}  # portée de la partition -> clé en vigueur (changements de clé)
    xs = X0
    for k, m in enumerate(sy.mesures):
        a = xs
        b = xs + larg[k]
        debut = a + (9 * SP if k == 0 else (3 * SP if m.chiffrage else 0)) + (3 * SP if m.reprise_debut else 0)
        if m.armure or m.cles:
            # armure et changement de clé, dans l'ordre demandé, juste après la barre
            xa = debut + 0.5 * SP
            for i, t in enumerate(tops):
                p = sy.portees[i]
                ancienne = pg.cles.get(p, part.portees[p].cle)
                nouvelle = dict(m.cles).get(i)
                x = xa
                for etape in (('armure', 'cle') if m.armure_avant_cle else ('cle', 'armure')):
                    if etape == 'cle' and nouvelle:
                        sym = {'G': 'cle_sol', 'G8p': 'cle_sol8p'}.get(nouvelle, 'cle_fa')
                        pg.glyphe(sym, x, bas[i] - (SP if nouvelle.startswith('G') else 3 * SP))
                        x += 3.0 * SP
                    elif etape == 'armure':
                        cle_arm = ancienne if (m.armure_avant_cle or not nouvelle) else nouvelle
                        for pos, alt in m.armure:
                            pg.glyphe(alt, x, _y_note(pos, cle_arm, bas[i]))
                            x += 1.1 * SP
                if nouvelle:
                    pg.cles[p] = nouvelle
            debut += (3.5 if m.cles else 0.5) * SP + 1.1 * SP * len(m.armure)
        if k == 0:
            for i, t in enumerate(tops):
                cle = pg.cles.get(sy.portees[i], part.portees[sy.portees[i]].cle)
                sym = {'G': 'cle_sol', 'G8p': 'cle_sol8p'}.get(cle, 'cle_fa')
                pg.glyphe(sym, a + 0.5 * SP, bas[i] - (SP if cle.startswith('G') else 3 * SP))
        ch = m.chiffrage or (part.chiffrage if (k == 0 and premier) else None)
        if ch:
            xc = a + (4 * SP if k == 0 else 0.6 * SP)
            for i, t in enumerate(tops):
                if part.chiffrage_signe and not m.chiffrage:
                    pg.glyphe(part.chiffrage_signe, xc, t + 2 * SP)
                elif not m.chiffrage_portees or i in m.chiffrage_portees:
                    _chiffrage(pg, ch, xc, t)
        if m.reprise_debut:
            # ||: : barre épaisse, barre fine, deux points, après le chiffrage (MuseScore, après un :||)
            xr = debut - 2.6 * SP
            for t, bb in zip(tops, bas):
                pg.plein(pymupdf.Rect(xr, t, xr + 0.5 * SP, bb))
                pg.trait(xr + 0.9 * SP, t, xr + 0.9 * SP, bb, 0.8)
                pg.glyphe('point', xr + 1.3 * SP, t + 1.5 * SP)
                pg.glyphe('point', xr + 1.3 * SP, t + 2.5 * SP)
        if m.pause_multiple:
            for t in tops:
                pg.traits.append(lambda t=t, a=debut, b=b: pg.page.draw_line((a + 0.5 * SP, t + 2 * SP),
                                                                           (b - 1.5 * SP, t + 2 * SP),
                                                                           color=(0, 0, 0), width=0.7 * SP))
                for n, c in enumerate(str(m.pause_multiple)):
                    pg.glyphe(f'chiffre{c}', (debut + b) / 2 - 1.2 * SP + n * 1.0 * SP, t - 1.5 * SP)
        _grave_mesure(pg, part, sy, m, debut, b, tops, bas)
        # barre de fin de mesure
        if m.sans_barre_fin:
            pass
        elif sy.mensurstrich:
            for bb, t2 in zip(bas, tops[1:]):
                pg.trait(b, bb, b, t2, 0.8)
        elif sy.barres_traversantes:
            pg.trait(b, tops[0], b, bas[-1], 0.8)
        else:
            for t, bb in zip(tops, bas):
                pg.trait(b, t, b, bb, 0.8)
        if m.reprise_fin:
            # barre épaisse + points de reprise, comme une fin de reprise
            for t, bb in zip(tops, bas):
                pg.plein(pymupdf.Rect(b + 0.5 * SP, t, b + 1.0 * SP, bb))
                pg.glyphe('point', b - 0.9 * SP, t + 1.5 * SP)
                pg.glyphe('point', b - 0.9 * SP, t + 2.5 * SP)
        if m.precaution:
            for t in tops:
                _chiffrage(pg, m.precaution, b - 2.2 * SP if m.precaution_avant_barre else b + 1.2 * SP, t)
        xs = b


def _chiffrage(pg, ch, x, top):
    for j, ligne in enumerate((str(ch[0]), str(ch[1]))):
        for n, c in enumerate(ligne):
            pg.glyphe(f'chiffre{c}', x + n * 1.0 * SP, top + (1 if j == 0 else 3) * SP)


def _grave_mesure(pg, part, sy, m, a, b, tops, bas):
    att = _attaques(m)
    pas = (b - a - 2 * SP) / max(1, len(att))
    xt = {t: a + 1.5 * SP + i * pas for i, t in enumerate(att)}
    if m.fin_serree and att:
        xt[att[-1]] = b - m.fin_serree * SP
    for i, voix_list in enumerate(m.portees):
        cle = pg.cles.get(sy.portees[i], part.portees[sy.portees[i]].cle)
        n_voix = len(voix_list)
        for vi, v in enumerate(voix_list):
            t = F(0)
            groupes_nolet = []
            for e in v:
                x = xt[t]
                if not e.trace:
                    pass
                elif isinstance(e, Silence):
                    _silence(pg, e, x, tops[i], bas[i], a, b)
                else:
                    x += e.decale * SP
                    sens = e.hampe or (('haut' if vi == 0 else 'bas') if n_voix > 1 else '')
                    yt = _note(pg, e, x, cle, tops[i], bas[i], 'aucune' if sy.tessiture else sens)
                    # liaison : de la tête la plus basse de la note de départ à celle de cette note
                    yb = max(_y_note(h, cle, bas[i]) for h in e.hauteurs)
                    xm = x + LARG_TETE * SP / 2
                    if (i, vi) in pg.liaisons:
                        x0, y0, trait = pg.liaisons.pop((i, vi))
                        if trait == 'pointillé':
                            pg.courbe_pointillee((x0 + SP, y0 - 2.5 * SP), (xm, yb - 2.5 * SP))
                        else:
                            pg.courbe((x0, y0 + 0.7 * SP), (xm, yb + 0.7 * SP))
                    if e.liaison:
                        pg.liaisons[(i, vi)] = (xm, yb, e.liaison)
                    if e.nolet:
                        if groupes_nolet and groupes_nolet[-1][-1][2] == t:
                            groupes_nolet[-1].append((x, yt, t + e.duree))
                        else:
                            groupes_nolet.append([(x, yt, t + e.duree)])
                    for couplet, (txt, syl) in e.paroles.items():
                        _parole(pg, part, x, bas[i], couplet, txt, syl)
                    for k, (txt, syl) in enumerate(e.suite):
                        # syllabes de récitation : à droite de la note, espacées comme du texte
                        _parole(pg, part, x + (4.0 + 4.5 * k) * SP, bas[i], 1, txt, syl)
                    for dx, dy, txt, nom, taille in e.annotations:
                        pg.texte(x + dx * SP, tops[i] + dy * SP, txt, nom, taille, seul=True)
                t += e.duree
            for g in groupes_nolet:
                xm = (g[0][0] + g[-1][0]) / 2 + LARG_TETE * SP / 2
                ym = min(tops[i] - 2.5 * SP, min(p[1] for p in g) - 1.5 * SP)
                if part.nolet_texte:
                    fnt = police_annexe(part.nolet_texte, 0x33, 'texte3') if part.nolet_texte not in ('tibi', 'tiit') \
                        else pymupdf.Font(part.nolet_texte)
                    pg._ecrit(fnt, (0, 0, 0), (xm - 0.6 * SP, ym), '3', 9.0, seul=True)
                else:
                    pg.glyphe('nolet3', xm - 0.6 * SP, ym)


def _silence(pg, e, x, top, bas, a, b):
    mid = top + 2 * SP
    if e.pause or e.valeur == 4:
        # pause : centrée dans la mesure, pendue sous la 4e ligne
        xp = (a + b) / 2 - 0.6 * SP if e.pause else x
        if e.pendue:
            pg.glyphe('demi_pause', xp, mid + 0.6 * SP)
        else:
            pg.glyphe('pause', xp, top + SP - e.decalage * SP)
        return
    sym = {2: 'demi_pause', 1: 'soupir', F(1, 2): 'demi_soupir'}[e.valeur]
    pg.glyphe(sym, x, mid - e.decalage * SP)


def _note(pg, e, x, cle, top, bas, sens):
    """Têtes, hampe, crochet, points ; renvoie le y du haut de la note (pour le chiffre de n-olet)."""
    ys = sorted(_y_note(h, cle, bas) for h in e.hauteurs)
    sym = 'carree' if e.carree else {4: 'ronde', 2: 'blanche'}.get(e.valeur, 'noire')
    w = (420 if e.carree else (400 if sym == 'ronde' else 296)) / U * SP
    for h, yh in zip(sorted(e.hauteurs, key=lambda h: -_y_note(h, cle, bas)), sorted(ys, reverse=True)):
        pg.glyphe(sym, x, yh, cachee=h in e.cachees)
        if h in e.cachees:
            continue
        # lignes supplémentaires
        k = 1
        while yh <= top - k * SP + 0.01:
            pg.trait(x - 0.4 * SP, top - k * SP, x + w + 0.4 * SP, top - k * SP, 0.5)
            k += 1
        k = 1
        while yh >= bas + k * SP - 0.01:
            pg.trait(x - 0.4 * SP, bas + k * SP, x + w + 0.4 * SP, bas + k * SP, 0.5)
            k += 1
        if e.ficta and yh == ys[0]:
            pg.glyphe(e.ficta, x + LARG_TETE * SP / 2 - CHASSE[e.ficta] / U * SP / 2, top - e.ficta_haut * SP)
        if not e.sans_alteration and not e.ficta and ('#' in h or (len(h) == 3 and h[1] == 'b') or h.startswith(('Bn', 'En'))):
            alt = 'diese' if '#' in h else ('bemol' if h[1] == 'b' else 'becarre')
            pg.glyphe(alt, x - 1.1 * SP, yh)
        for p in range(e.points):
            # point dans l'interligne : une tête sur une ligne le reçoit au-dessus
            sur_ligne = abs(((bas - yh) / SP) - round((bas - yh) / SP)) < 0.1
            pg.glyphe('point', x + w + (0.5 + 0.6 * p) * SP, yh - (SP / 2 if sur_ligne else 0))
    haut = ys[0]
    if e.valeur >= 4 or e.carree or sens == 'aucune':
        return haut
    if not sens:
        sens = 'haut' if (ys[0] + ys[-1]) / 2 > top + 2 * SP else 'bas'
    if sens == 'haut':
        xh = x + w - 0.06 * SP
        y0, y1 = ys[-1] - 0.2 * SP, ys[0] - 3.5 * SP
        pg.trait(xh, y0, xh, y1, 0.7)
        if e.valeur == F(1, 2):
            pg.glyphe('crochet_haut', xh - 0.05 * SP, y1)
        haut = y1
    else:
        xh = x + 0.06 * SP
        y0, y1 = ys[0] + 0.2 * SP, ys[-1] + 3.5 * SP
        pg.trait(xh, y0, xh, y1, 0.7)
        if e.valeur == F(1, 2):
            pg.glyphe('crochet_bas', xh - 0.05 * SP, y1)
    return haut


def _parole(pg, part, x, bas, couplet, txt, syl):
    y = bas + 3.2 * SP + (couplet - 1) * part.ecart_couplets * SP
    nom = 'heit' if couplet in part.paroles_italiques else 'helv'
    f = pymupdf.Font(nom)
    w = f.text_length(txt, 10)
    xc = x + LARG_TETE * SP / 2
    pg.texte(xc - w / 2, y, txt, nom)
    if syl in ('begin', 'middle'):
        # trait d'union entre cette syllabe et la suivante
        pg.texte(xc + w / 2 + 3, y, '-', nom)


def grave_textes(chemin, textes):
    """Ajoute des textes libres [(x, y, texte, police pymupdf, taille)] à la première page d'un PDF gravé."""
    doc = pymupdf.open(str(chemin))
    page = doc[0]
    for x, y, txt, nom, taille in textes:
        page.insert_text((x, y), txt, fontname=nom, fontsize=taille)
    doc.saveIncr()
    doc.close()


# --- vérité --------------------------------------------------------------------------------------
def attendu(part):
    """Vérité de la partition, dans les termes du modèle de lecture : par portée de la partition, notes
    [(début, durée, hauteur MIDI)] et silences [(début, durée)] (un par voix), et paroles
    {(début, hauteur): {couplet: texte}} (celles d'une attaque valent pour toutes ses notes)."""
    notes = {i: [] for i in range(len(part.portees))}
    silences = {i: [] for i in range(len(part.portees))}
    paroles = {i: {} for i in range(len(part.portees))}
    debut = F(0)
    ch = part.chiffrage
    for sy in part.systemes:
        for m in sy.mesures:
            ch = m.chiffrage or ch
            if m.incipit or sy.tessiture:
                continue
            duree_mesure = F(4 * ch[0], ch[1]) if ch else F(4)  # sans chiffrage (Kyrie, psalmodie)
            longueurs = []
            for i, voix_list in enumerate(m.portees):
                p = sy.portees[i]
                for v in voix_list:
                    t = F(0)
                    for e in v:
                        d = duree_mesure if isinstance(e, Silence) and e.pause else e.duree
                        if not e.trace:
                            pass
                        elif isinstance(e, Silence):
                            silences[p].append((debut + t, d))
                        else:
                            for h in e.hauteurs:
                                if h in e.cachees:
                                    continue
                                notes[p].append((debut + t, d, midi(h)))
                            if e.paroles:
                                paroles[p][debut + t] = {c: tx for c, (tx, _) in e.paroles.items()}
                        t += d
                    longueurs.append(t)
            # (barres entre les portées : une note qui enjambe la barre ne change pas la durée de la mesure)
            debut += duree_mesure if sy.mensurstrich and ch else (max(longueurs) if longueurs else duree_mesure)
            ch = m.precaution or ch
    # les paroles écrites sous une portée valent pour toutes les notes qui attaquent à cet instant (deux voix)
    paroles = {p: {(t, h): paroles[p][t] for t, _d, h in notes[p] if t in paroles[p]} for p in notes}
    return {'notes': {k: sorted(v) for k, v in notes.items()}, 'silences': {k: sorted(v) for k, v in silences.items()},
            'paroles': paroles}


def lu(modele, portee):
    """Même forme que `attendu`, pour une portée du modèle lu."""
    p = modele['portees'][portee]
    notes = sorted((F(n['t']), F(n['dur']), int(n['pitch'])) for n in p['notes'])
    silences = sorted((F(s['t']), F(s['dur'])) for s in p['silences'])
    paroles = {(F(n['t']), int(n['pitch'])): {c: x['texte'] for c, x in n['paroles'].items()}
               for n in p['notes'] if n['paroles']}
    return {'notes': notes, 'silences': silences, 'paroles': paroles}


def ecarts(modele, part, paroles=True):
    """Différences entre la lecture et la vérité, portée par portée (liste vide : lecture exacte)."""
    if modele is None:
        return ['PDF illisible pour le lecteur vectoriel']
    at = attendu(part)
    out = []
    if len(modele['portees']) != len(part.portees):
        out.append(f"{len(modele['portees'])} portées lues au lieu de {len(part.portees)} : "
                   f"{[p['nom'] for p in modele['portees']]}")
    for i in range(min(len(modele['portees']), len(part.portees))):
        l = lu(modele, i)
        for k in ('notes', 'silences') + (('paroles',) if paroles else ()):
            if l[k] != at[k][i]:
                out.append(f'portée {i} ({part.portees[i].nom or "sans nom"}), {k} :\n  lu      {_court(l[k])}\n'
                           f'  attendu {_court(at[k][i])}')
    return out


def _court(x):
    """Fractions écrites 1/2 au lieu de Fraction(1, 2), pour des messages d'échec lisibles."""
    return str(x).replace('Fraction', '').replace(', ', ',')


def double_copie(source, cible, decalage=(3.0, 4.0)):
    """Page « placée deux fois » (mise en page d'un livret) : deux copies entières de la page source, chacune
    découpée à sa moitié ; la seconde est décalée de quelques points. Hors de sa découpe, chaque copie est absente de
    l'image mais présente dans le texte et les tracés du PDF."""
    src = pymupdf.open(str(source))
    r = src[0].rect
    doc = pymupdf.open()
    page = doc.new_page(width=r.width, height=r.height)
    haut = pymupdf.Rect(r.x0, r.y0, r.x1, r.y0 + r.height / 2)
    bas = pymupdf.Rect(r.x0, r.y0 + r.height / 2, r.x1, r.y1)
    page.show_pdf_page(haut, src, 0, clip=haut)
    dx, dy = decalage
    page.show_pdf_page(bas + (dx, dy, dx, dy), src, 0, clip=bas)
    doc.save(str(cible))
    doc.close()
    src.close()
    return cible
