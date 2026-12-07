"""Tempo écrit (chantier N) : « figure = nombre » lu sur un PDF gravé (figure reconnue par sa forme, quelle que soit
la police : blanche = 2 noires, noire pointée = 1,5), sur une image de scan, tempo de départ, tempo par défaut d'un
mot (« Andante »)."""
from fractions import Fraction as F

import numpy as np
import pymupdf
import pytest

import graveur as G
from graveur import Mesure, Note as N
from moteur import agogique, metronome, vectoriel


# --- figure dessinée -------------------------------------------------------------------------------------------

def _figure(genre, pointee=False, T=48):
    """Image (vrai = encre) d'une figure de métronome dessinée à la main, hampe montante, signe égal au bord droit :
    ligne du signe égal, corps du texte."""
    h, w = int(2.45 * T), int(2.6 * T)
    ink = np.zeros((h, w), bool)
    ligne = int(1.7 * T)
    yy, xx = np.mgrid[:h, :w]
    cx, cy, rx, ry = int(1.3 * T), ligne + int(0.1 * T), 0.3 * T, 0.2 * T
    d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    ink |= d <= 1
    if genre in ('blanche', 'ronde'):
        ink &= ~(((xx - cx) / (rx - 4)) ** 2 + ((yy - cy) / (ry - 4)) ** 2 <= 1)
    xh = int(cx + rx) - 2
    if genre != 'ronde':
        ink[cy - int(1.4 * T):cy, xh:xh + 3] = True  # hampe
    if genre == 'croche':
        for k in range(int(0.5 * T)):
            y = cy - int(1.4 * T) + k
            ink[y:y + 3, xh + 3 + k // 2:xh + 6 + k // 2] = True
    if pointee:
        px = int(cx + rx + 0.25 * T)
        ink |= ((xx - px) ** 2 + (yy - cy) ** 2) <= (0.07 * T) ** 2
    return ink, ligne, T


@pytest.mark.parametrize('genre, pointee, attendu', [('noire', False, 1.0), ('blanche', False, 2.0),
                                                       ('croche', False, 0.5), ('noire', True, 1.5),
                                                       ('blanche', True, 3.0), ('ronde', False, 4.0)])
def test_figure_reconnue_par_sa_forme(genre, pointee, attendu):
    ink, ligne, T = _figure(genre, pointee)
    assert metronome.figure(ink, ligne=ligne, taille=T) == attendu


def test_pas_de_figure_sans_tete():
    ink = np.zeros((120, 120), bool)
    ink[20:90, 100:103] = True  # parenthèse, lettre « l » : un trait sans tête
    assert metronome.figure(ink, ligne=80, taille=48) is None


def test_nombre_et_variantes():
    assert metronome.nombre('= 62') == 62
    assert metronome.nombre('= c. 80') == 80
    assert metronome.nombre('≈ 90') == 90
    assert metronome.nombre('= env. 69') == 69
    assert metronome.nombre('= 440') is None  # diapason


# --- PDF gravé -------------------------------------------------------------------------------------------------

def _piece(annotations=()):
    ms = [Mesure([[[N(('C5',), F(2)), N(('D5',), F(2))]]]) for _ in range(4)]
    ms[0] = Mesure([[[N(('C5',), F(2), annotations=annotations), N(('D5',), F(2))]]])
    return G.Partition([G.Portee('Soprano')], [G.Systeme([0], ms)])


def _ajoute_figure(src, dst, genre, pointee=False, couleur=(0, 0, 0)):
    """Dessine en traits (pas en caractère : police inconnue, contours) la figure à gauche du « = » du PDF."""
    doc = pymupdf.open(str(src))
    page = doc[0]
    r = page.search_for('=')[0]
    s = r.height
    cx, cy = r.x0 - (0.8 if pointee else 0.55) * s, r.y1 - 0.3 * s
    tete = pymupdf.Rect(cx - 0.3 * s, cy - 0.2 * s, cx + 0.3 * s, cy + 0.2 * s)
    sh = page.new_shape()
    sh.draw_oval(tete)
    sh.finish(color=couleur, fill=None if genre == 'blanche' else couleur, width=0.12 * s)
    sh.draw_line((tete.x1 - 0.05 * s, cy), (tete.x1 - 0.05 * s, cy - 1.3 * s))
    sh.finish(color=couleur, width=0.08 * s)
    if pointee:
        sh.draw_circle((tete.x1 + 0.2 * s, cy), 0.07 * s)
        sh.finish(color=couleur, fill=couleur)
    sh.commit()
    doc.save(str(dst))
    return dst


@pytest.mark.parametrize('genre, pointee, qpm', [('noire', False, 62.0), ('blanche', False, 124.0),
                                                 ('noire', True, 93.0)])
def test_metronome_lu_dans_un_pdf_figure_dessinee(tmp_path, genre, pointee, qpm):
    src = G.grave(_piece(annotations=((-0.5, -3.0, '= 62', 'helv', 10.0),)), tmp_path / 'a.pdf')
    m = vectoriel.lire_modele(str(_ajoute_figure(src, tmp_path / 'b.pdf', genre, pointee)))
    assert [(t['t'], t['qpm']) for t in m['tempos'] if not t.get('deduit')] == [(0, qpm)]


def test_metronome_cache_pas_lu(tmp_path):
    # figure blanche (invisible) : le nombre seul n'est pas une indication de tempo
    src = G.grave(_piece(annotations=((-0.5, -3.0, '= 62', 'helv', 10.0),)), tmp_path / 'a.pdf')
    m = vectoriel.lire_modele(str(_ajoute_figure(src, tmp_path / 'b.pdf', 'noire', couleur=(1, 1, 1))))
    assert not [t for t in m['tempos'] if not t.get('deduit')]


def test_mot_de_tempo_en_dernier_recours(lire):
    m = lire(_piece(annotations=((-0.5, -3.0, 'Andante', 'tiit', 10.0),)))
    assert [(t['t'], t['qpm'], t.get('mot')) for t in m['tempos']] == [(0, 80.0, True)]


def test_lit_image_d_un_scan(tmp_path):
    """Même indication lue sur l'image de la page (scan) ; le lecteur de texte est remplacé par un faux qui lit
    « = 62 »."""
    src = G.grave(_piece(annotations=((-0.5, -3.0, '= 62', 'helv', 10.0),)), tmp_path / 'a.pdf')
    pdf = _ajoute_figure(src, tmp_path / 'b.pdf', 'blanche')
    with pymupdf.open(str(pdf)) as doc:
        pix = doc[0].get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
    gris = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
    lus = metronome.lit_image(gris, lecteur=lambda ims: [[(c, 0, 0, 99) for c in '= 62'] for _ in ims])
    assert [x['qpm'] for x in lus] == [124.0]


# --- tempo de départ, correction des scans, mots ----------------------------------------------------------------

def test_depart_premier_tempo_ecrit():
    # indication posée au-dessus de la mesure qui suit une levée : vaut dès le début
    assert metronome.depart([{'t': F(1), 'qpm': 70.0}, {'t': F(20), 'qpm': 90.0}]) == 70.0
    assert metronome.depart([{'t': F(0), 'qpm': 60.0, 'deduit': True}]) == metronome.DEFAUT
    assert metronome.depart([]) == metronome.DEFAUT


def test_rampe_avant_tout_tempo_part_du_premier_tempo_ecrit():
    mes = [{'debut': F(4 * i), 'duree': F(4), 'n': i + 1} for i in range(8)]
    t = agogique.rampes([{'t': F(16), 'qpm': 60.0}], [{'t': F(4), 'texte': 'rit.'}], mes, [], F(32))
    assert t[0]['qpm'] == 60.0 and t[0].get('progressif')


def test_corrige_scan_image_d_abord_et_chiffre_perdu_ecarte():
    part = {'tempos': [{'t': F(0), 'qpm': 7.0}, {'t': F(16), 'qpm': 100.0}], 'indications': [],
            'mesures': [{'debut': F(0), 'duree': F(4), 'n': 1}]}
    metronome.corrige_scan(part, lus=[])
    assert [(t['t'], t['qpm']) for t in part['tempos']] == [(16, 100.0)]  # « 7 » pour 70 : écarté
    part['tempos'] = [{'t': F(0), 'qpm': 150.0}]
    metronome.corrige_scan(part, lus=[{'qpm': 75.0}])  # le point de la noire pointée lu sur l'image
    assert [(t['t'], t['qpm']) for t in part['tempos']] == [(0, 75.0)]


def test_tempo_des_mots():
    assert metronome.tempo_mots('Andante sostenuto') == 80
    assert metronome.tempo_mots('Allegro moderato') == 108  # le plus précis l'emporte
    assert metronome.tempo_mots('Calme et recueilli') == 63
    assert metronome.tempo_mots('Refrain') is None
    assert metronome.par_les_mots([{'t': F(8), 'texte': 'rit.'}, {'t': F(12), 'texte': 'Lent'}]) == \
        [{'t': 0, 'qpm': 60.0, 'mot': True}]


def test_lit_image_signe_egal_fondu_ligne_lue_entiere():
    """Petit corps scanné : les deux traits du « = » se fondent en un ; la ligne entière est lue, et le « = » y est
    repéré par sa position (faux lecteur de texte : lettres régulièrement espacées sur la ligne)."""
    sp, top = 20, 400
    gris = np.full((700, 900), 255, np.uint8)
    for k in range(5):
        gris[top + k * sp:top + k * sp + 2, 50:850] = 0  # portée
    T = 24
    ym = top - 2 * sp
    ink, ligne, _ = _figure('noire', pointee=True, T=T)
    y0, x0 = int(ym - ligne), 200
    gris[y0:y0 + ink.shape[0], x0:x0 + ink.shape[1]][ink] = 0
    xe = x0 + ink.shape[1]
    gris[int(ym) - 2:int(ym) + 2, xe + 2:xe + 14] = 0  # « = » fondu en un trait
    gris[int(ym) - 10:int(ym) + 8, xe + 20:xe + 32] = 0  # « 5 »
    gris[int(ym) - 10:int(ym) + 8, xe + 36:xe + 48] = 0  # « 4 »
    # lecteur de texte factice : la ligne lue « J. = 54 », le « = » à sa vraie place
    pos = {'J': (x0, x0 + 10), '.': (x0 + 12, x0 + 14), ' ': (0, 0), '=': (xe + 2, xe + 14), '5': (xe + 20, xe + 32),
           '4': (xe + 36, xe + 48)}

    def lecteur(ims):
        return [[(c, *pos[c], 99) for c in 'J. = 54'] for _ in ims]
    assert [x['qpm'] for x in metronome.lit_image(gris, lecteur=lecteur)] == [81.0]
