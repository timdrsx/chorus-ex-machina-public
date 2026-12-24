"""Paroles des scans (chantier 05b) : découpage d'une ligne lue, placement par programmation dynamique, bandes de
texte repérées sur l'image, lignes parasites, texte connu, décodage contraint par le lexique. Tout est fabriqué ici
(lettres, images, lexique) : aucun modèle ni partition n'est nécessaire."""
import math
import os
import sys
from pathlib import Path

import numpy as np
import pytest

# la copie cassée par tests/outils/mutations.py (CHORUS_APPLI) si elle est donnée, sinon appli/
sys.path.insert(0, os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parents[1] / 'appli'))
from moteur import decodage_ctc, paroles_homr as H, place_paroles as P, texte_connu as T  # noqa: E402


def lettres(texte, x0=0, pas=10, espace=10):
    """Lettres lues fabriquées : une lettre tous les « pas » pixels, une espace de « espace » pixels de plus."""
    out, x = [], x0
    for c in texte:
        if c == ' ':
            out.append((' ', x, x + pas, 90))
            x += pas + espace
        else:
            out.append((c, x, x + pas, 90))
            x += pas
    return out


def textes(syl):
    return [(t, sy) for t, _, sy in syl]


# --- découpage ------------------------------------------------------------------------------------

def test_decoupe_mots_syllabes_et_traits_isoles():
    _, syl = P.segmente(lettres('Jé - sus, Jé-sus ma vie'))
    assert textes(syl) == [('Jé', 'begin'), ('sus,', 'end'), ('Jé', 'begin'), ('sus', 'end'), ('ma', 'single'),
                           ('vie', 'single')]


def test_decoupe_ponctuation_collee_au_mot_suivant():
    _, syl = P.segmente(lettres('sus,Jé-sus'))
    assert [t for t, _ in textes(syl)] == ['sus,', 'Jé', 'sus']


def test_decoupe_espace_oubliee_par_le_lecteur():
    """Le lecteur colle « de Dieu qui » : un pas bien plus grand que les autres entre deux lettres est une espace."""
    ls = lettres('Agneau') + [(c, 200 + 10 * i, 210 + 10 * i, 90) for i, c in enumerate('de')] + \
        [(c, 320 + 10 * i, 330 + 10 * i, 90) for i, c in enumerate('Dieu')]
    # aucune espace écrite entre « Agneau », « de » et « Dieu »
    ls = [(c, a, b, k) for c, a, b, k in ls]
    _, syl = P.segmente(ls)
    assert [t for t, _, _ in syl] == ['Agneau', 'de', 'Dieu']


def test_decoupe_numero_de_couplet_et_traits_verticaux():
    numero, syl = P.segmente(lettres('2. l Seigneur'))
    assert numero == 2
    assert [t for t, _, _ in syl] == ['Seigneur']


def _lexique():
    from moteur import ocr_paroles
    mots = {'la': 400, 'foi': 26, 'nous': 448, 'dit': 90, 'ne': 110, 'voient': 8, "qu'un": 11, 'que': 200, 'tu': 200,
            'es': 46, 'en': 300, 'sa': 96, 'me': 200, 'mais': 40, 'jours': 9, 'grande': 12}
    mots = {ocr_paroles.forme(m): n for m, n in mots.items()}
    return ocr_paroles.Lexique(dict(mots, pré=46, sent=30, tou=20, espré=4, gre=14, at=31), mots)


def test_mots_colles_par_le_lecteur_separes_sur_leurs_notes():
    """« la foinous dit » : l'espace oubliée est rendue, chaque mot a sa note."""
    ls = lettres('mais la foinous dit que tu')
    notes = [20, 70, 115, 150, 205, 255, 300]  # mais la foi nous dit que tu
    out = P.decolle(ls, 0, notes, 20, _lexique())
    assert ''.join(c for c, *_ in out) == 'mais la foi nous dit que tu'
    # une seule note sous « foinous » : rien ne prouve deux syllabes chantées, le texte reste entier
    assert P.decolle(ls, 0, [20, 70, 132, 205, 255, 300], 20, _lexique()) == ls
    # la note libre est loin du mot (mélisme) : entier aussi
    assert P.decolle(ls, 0, [20, 70, 115, 188, 205, 255, 300], 20, _lexique(), saut=3.0, ecart_max=3.5) == ls
    # « nous » prendrait la note de « dit »
    assert P.decolle(ls, 0, [20, 70, 115, 176, 255, 300], 20, _lexique()) == ls


def test_mot_colle_separe_malgre_une_syllabe_lointaine():
    """« mais » tient à près de 3 interlignes de sa note ; recalée après la coupe, la ligne la perdait et la coupe était
    refusée, alors que « foi » et « nous » ont chacun leur note (lecture dans le navigateur)."""
    out = P.decolle(lettres('mais la foinous dit que tu'), 0, [-40, 55, 125, 170, 210, 275, 315], 20, _lexique(),
                    saut=3.0, ecart_max=3.5)
    assert ''.join(c for c, *_ in out) == 'mais la foi nous dit que tu'


def test_coupe_d_un_mot_colle():
    lex = _lexique()
    assert P.coupe_connue('foinous', lex) == [3]
    assert P.coupe_connue("nevoientqu'un", lex) == [2, 8]
    assert P.coupe_connue('nous', lex) is None  # un mot
    assert P.coupe_connue('great', lex) is None  # « gre », « at » : des syllabes, pas des mots
    # une syllabe n'est admise qu'à côté d'un trait d'union ; une syllabe rare du lexique n'empêche pas la coupe
    assert P.coupe_connue('espré', lex) is None
    assert P.coupe_connue('espré', lex, continue_=True) == [2]
    assert P.coupe_connue('tougrande', lex) is None
    assert P.coupe_connue('tougrande', lex, suite=True) == [3]


def test_mot_colle_avant_un_trait_d_union_isole():
    ls = lettres('que tu espré - sent en la')
    out = P.decolle(ls, 0, [15, 60, 100, 125, 200, 250, 300], 20, _lexique())
    assert ''.join(c for c, *_ in out) == 'que tu es pré - sent en la'


def test_ligne_d_une_autre_langue_jamais_coupee():
    """« same » n'est pas « sa me » : les autres mots de la ligne ne sont pas de la langue du lexique."""
    ls = lettres('light of same star with la')
    notes = [25, 80, 120, 140, 195, 255, 305]
    assert P.decolle(ls, 0, notes, 20, _lexique()) == ls


# --- placement ------------------------------------------------------------------------------------

def test_placement_ordre_une_syllabe_par_attaque_et_melisme():
    att = [0, 100, 200, 300, 400]
    # la 3e attaque est un mélisme (pas de syllabe dessous)
    syl = [2, 98, 305, 395]
    assert P.place(syl, att, 20) == {0: 0, 1: 1, 2: 3, 3: 4}


def test_placement_deux_syllabes_ne_vont_pas_sur_la_meme_attaque():
    assert sorted(P.place([95, 105], [100, 300], 20).values()) == [0]


def test_placement_syllabe_trop_loin_laissee():
    assert P.place([0, 1000], [0, 200], 20) == {0: 0}


def test_placement_recale_une_ligne_decalee():
    """Une ligne entière décalée de 1,2 interligne (calage du système faux) : la syllabe sous l'avant-dernière
    attaque tomberait sur l'attaque voisine ; le décalage médian de la ligne la remet en place."""
    att = [0, 80, 160, 240, 260, 320]
    syl = [x + 24 for x in (0, 80, 160, 240, 320)]  # interligne de 20 px
    assert P.place(syl, att, 20)[3] == 4  # sans recalage : la mauvaise attaque
    assert P.place_recale(syl, att, 20) == {0: 0, 1: 1, 2: 2, 3: 3, 4: 5}


def test_fusion_garde_les_syllabes_d_audiveris_que_le_lecteur_n_a_pas_vues():
    lues = [('Jé', 100, 'begin'), ('sus', 200, 'end')]
    aud = [{'x': 90, 'w': 20, 'h': 20, 'v': 'Je', 'syl': 'begin'}, {'x': 290, 'w': 20, 'h': 20, 'v': 'ma', 'syl': 'single'}]
    out = P.fusionne(lues, aud)
    assert [(t, a) for t, _, _, a in out] == [('Jé', 'Je'), ('sus', ''), ('ma', 'ma')]


def test_calage_par_les_accords():
    # un accord du livre sans attaque en face (900) ne doit pas déplacer le calage
    g = {'interligne': 20.0, 'accords': {0: [105.0, 305.0, 505.0, 900.0]}}
    par = {(0, 0, '1'): [(0.0, None), (100.0, None), (200.0, None)]}
    assert P.calage_accords(par, 0, g) == pytest.approx(105.0)


# --- lignes qui ne sont pas des paroles -------------------------------------------------------------

def test_lignes_de_nuances_et_d_accords():
    syl = lambda *ts: [(t, 0, 'single') for t in ts]  # noqa: E731
    assert P.nuances(syl('mf', 'p', 'cresc.'))
    assert not P.nuances(syl('Je', 'te', 'sui', 'vrai'))
    assert P.accords(syl('La', 'Mi', 'Fa#m', 'Ré'))
    assert P.accords(syl('Am', 'D7', 'G'))
    assert not P.accords(syl('la', 'la', 'la', 'Mi', 'nuit'))
    # accords français abîmés par le lecteur : les basses imposées trahissent la ligne (ténors et basses la chantaient)
    assert P.accords(syl('Fatr', 'Dotto/Mi', 'Bé', 'Si', 'La', 'Bé', 'SiraZ/Mi', 'Mi'))
    assert not P.accords(syl('et/ou', 'Si', 'tu', 'viens', 'à', 'moi'))


def test_accords_francais_en_minuscules_ou_en_capitales():
    """« la m Ré mi m » au-dessus d'un système, lu sous la portée du bas du précédent : basses et ténors le chantaient."""
    syl = lambda *m: [(t, 0, 'single') for t in m]  # noqa: E731
    assert P.accords(syl('la', 'm', 'mi', 'm.', 'si', 'm'))
    assert P.accords(syl('(si', 'm)', 'mi', 'm', 'la', 'm', 'do'))
    assert P.accords(syl('FA', 'Rém', 'SIb', 'DO', 'FA'))
    # de vraies paroles faites des mêmes syllabes, et un « m » isolé par le lecteur
    assert not P.accords(syl('la', 'la', 'la', 'la'))
    assert not P.accords(syl('do', 'mi', 'ne', 'mi', 'se', 're', 're'))
    assert not P.accords(syl('DO', 'MI', 'NE', 'FA', 'MI', 'LI', 'A'))
    assert not P.accords(syl('do', 'mi', 'la', 'm', 'si', 're', 'do', 'mi'))
    assert not P.accords(syl('mi', 'm', 'la', 'm', 'our', 'du', 'ciel'))


def test_bande_ressemble_a_des_paroles():
    syl = [(t, 0, 'single') for t in ('Gloi', 're', 'à', 'Dieu')]
    assert P.ressemble_paroles(syl, lettres('Gloire à Dieu'))
    assert not P.ressemble_paroles(syl[:2], lettres('Gloire'))
    faible = [(c, a, b, 20) for c, a, b, _ in lettres('Gloire à Dieu')]
    assert not P.ressemble_paroles(syl, faible)


def test_confiance_d_une_bande_sur_ses_lettres_seules():
    """Du bruit lu avec assurance dans ses points et ses chiffres n'est pas une ligne de paroles."""
    syl = [(t, 0, 'single') for t in ('me', 'im', 'Psuo')]
    bruit = [(c, 0, 0, 40 if c.isalpha() else 99) for c in '5.me.i.mPsuo......']
    assert not P.ressemble_paroles(syl, H.confiance_sur(bruit))
    assert P.ressemble_paroles(syl, H.confiance_sur([(c, 0, 0, 90 if c.isalpha() else 20)
                                                     for c in 'me - - - im - - - Psuo']))


# --- bandes de texte repérées sur l'image ----------------------------------------------------------------

def _page_avec_paroles(avec_texte=True):
    from PIL import Image
    il = 20
    a = np.full((400, 1000), 255, np.uint8)
    for k in range(5):  # portée de 50 à 130
        a[50 + k * il, 50:950] = 0
    for x in range(100, 900, 80):  # hampes qui descendent sous la portée
        a[130:230, x:x + 3] = 0
    if avec_texte:
        for x in range(100, 880, 30):  # « lettres » entre y = 180 et 200
            a[180:200, x:x + 18] = 0
    g = {'interligne': float(il), 'portees': [(50.0, 130.0, 50.0, 950.0)], 'lignes': {}}
    return Image.fromarray(a), g


def test_bande_de_paroles_reperee_sous_la_portee():
    page, g = _page_avec_paroles()
    b = P.bandes(page, g)
    assert len(b.get(0, [])) == 1
    y0, y1 = b[0][0]
    assert 175 <= y0 <= 182 and 198 <= y1 <= 205


def test_les_hampes_ne_font_pas_une_bande():
    page, g = _page_avec_paroles(avec_texte=False)
    assert P.bandes(page, g) == {}


def test_bande_deja_vue_par_audiveris_ecartee():
    page, g = _page_avec_paroles()
    g['lignes'] = {(0, 0): [{'haut': 180, 'h': 20}]}
    assert P.bandes(page, g) == {}


# --- bande resserrée avant la lecture (syllabes très espacées) --------------------------------------------

def _bande_espacee():
    """Bande haute de 40 : trois « syllabes » de 30 de large à x = 100, 500 et 560, un trait de prolongation de 150
    à 480 et un trait d'union court (12) de 535 à 547."""
    from PIL import Image
    a = np.full((40, 900), 255, np.uint8)
    for x in (100, 500, 560):
        a[10:30, x:x + 30] = 0
    a[27:29, 150:480] = 0
    a[19:21, 538:550] = 0
    return Image.fromarray(a)


def test_bande_resserree_grands_blancs_reduits_petits_gardes():
    from moteur import ocr_paroles as O
    im, xs = O.resserre(_bande_espacee())
    a = np.asarray(im) < 128
    plein = np.flatnonzero(a.any(0))
    trous = np.diff(plein)
    assert trous.max() <= 0.6 * 40 + 1  # le grand blanc, prolongation effacée, ne fait plus que 0,6 hauteur
    assert im.width < 250 and len(xs) == im.width
    assert a[20, np.searchsorted(xs, 543)]  # le trait d'union reste
    assert not a[28, np.searchsorted(xs, 160):np.searchsorted(xs, 470)].any()  # la prolongation est effacée
    # une ligne ordinaire n'est pas touchée entre ses syllabes
    assert np.searchsorted(xs, 560) - np.searchsorted(xs, 530) == 30


def test_lettres_d_une_bande_resserree_rendues_a_leur_place():
    from moteur import ocr_paroles as O

    def lit(images):
        # lecteur factice : une lettre par pavé d'encre
        out = []
        for im in images:
            x = np.flatnonzero((np.asarray(im)[12:16] < 128).any(0))
            blocs = np.split(x, np.flatnonzero(np.diff(x) > 1) + 1)
            out.append([(c, int(b[0]), int(b[-1]), 90.0) for c, b in zip('abc', blocs)])
        return out
    lues = O.lit_resserre([_bande_espacee()], lit)[0]
    assert [(c, a, b) for c, a, b, _ in lues] == [('a', 100, 129), ('b', 500, 529), ('c', 560, 589)]


def test_bande_vide_resserree_sans_erreur():
    from PIL import Image
    from moteur import ocr_paroles as O
    im, xs = O.resserre(Image.new('L', (300, 20), 255))
    assert im.width == len(xs) >= 1


# --- texte connu --------------------------------------------------------------------------------------

def _ligne(texte):
    out = []
    for w in texte.split():
        p = w.split('-')
        out += [(x, 'single' if len(p) == 1 else 'begin' if i == 0 else 'end' if i == len(p) - 1 else 'middle')
                for i, x in enumerate(p)]
    return out


def test_texte_connu_corrige_les_lettres_sans_toucher_aux_syllabes():
    nv = T.corrige_ligne(_ligne('A-gnus De-l qui tol-iis pec-ca-ta mun-di,'), T.latin())
    assert nv == ['A', 'gnus', 'De', 'i', 'qui', 'tol', 'lis', 'pec', 'ca', 'ta', 'mun', 'di,']


def test_texte_connu_ne_touche_pas_un_texte_voisin_mais_different():
    # « in aeternum » n'est pas « in saeculum » : la fenêtre ne s'étend pas sur un texte différent
    assert T.corrige_ligne(_ligne('Quo-ni-am in ae-ter-num mi-se-ri-cor-di-a e-jus.'), T.latin()) is None
    assert T.corrige_ligne(_ligne('Je chan-te-rai pour toi tout au long de mes jours'), T.latin()) is None


def test_texte_connu_fenetre_trop_courte():
    # « Mariq gratia » ressemble à « Maria gratia » mais la fenêtre ne compte que 10 lettres : pas assez sûr
    assert T.corrige_ligne(_ligne('Ma-riq gra-ti-a Jé-sus'), T.latin()) is None


def test_texte_connu_kyrie_repete_pas_pris_pour_christe():
    assert T.corrige_ligne(_ligne('Ky-ri-e e-le-i-son Ky-ri-e e-le-i'), T.latin()) is None


# --- décodage contraint par le lexique -------------------------------------------------------------------

class _Lex:
    syl = {'dieu': 50, 'de': 80, 'te': 60}


def _matrice(lettres_probas, alphabet):
    """Colonnes : [lettre la plus probable (proba), seconde (proba)], un blanc entre deux lettres."""
    idx = {c: i for i, c in enumerate(alphabet)}
    cols = []
    for choix in lettres_probas:
        v = np.full(len(alphabet), 1e-4)
        for c, p in choix:
            v[idx[c]] = p
        cols.append(v / v.sum())
        b = np.full(len(alphabet), 1e-4)
        b[0] = 1
        cols.append(b / b.sum())
    return np.log(np.array(cols))


def test_decodage_ctc_corrige_une_lettre_douteuse_vers_le_lexique():
    alphabet = ['', 'D', 'i', 'c', 'e', 'u', 't', 'd', ' ']
    dec = decodage_ctc.Decodeur(_Lex, alphabet)
    logp = _matrice([[('D', .9)], [('i', .9)], [('c', .5), ('e', .4)], [('u', .9)]], alphabet)
    assert ''.join(c for c, _, _ in dec.decode(logp)) == 'Dieu'


class _LexTe:
    syl = {'de': 80, 'te': 5000}


def test_decodage_ctc_garde_une_syllabe_connue():
    alphabet = ['', 'D', 'i', 'c', 'e', 'u', 't', 'd', ' ']
    dec = decodage_ctc.Decodeur(_LexTe, alphabet)
    # « de » est connu : même si « te » est presque aussi probable, on garde la lecture
    logp = _matrice([[('d', .5), ('t', .45)], [('e', .9)]], alphabet)
    assert ''.join(c for c, _, _ in dec.decode(logp)) == 'de'


def test_ctc_forward_somme_des_chemins():
    # deux colonnes, une lettre « a » : chemins a-, -a, aa -> P = pa1*pb2 + pb1*pa2 + pa1*pa2
    logp = np.log(np.array([[0.4, 0.6], [0.3, 0.7]]))
    attendu = 0.6 * 0.3 + 0.4 * 0.7 + 0.6 * 0.7
    assert decodage_ctc.ctc_log(logp, [1]) == pytest.approx(math.log(attendu))


# --- plusieurs lecteurs ---------------------------------------------------------------------------------

def test_lecteurs_rapproches_par_la_position():
    syl = [('Jé', 100, 'begin', ''), ('sus', 200, 'end', ''), ('ma', 400, 'single', '')]
    autre = [('sus', 205, 'single'), ('Je', 96, 'single'), ('loin', 700, 'single')]
    # « loin » est à 15 interlignes de « ma » : pas en face
    assert P.rapproche_lecteurs(syl, [autre], 20) == [['Je'], ['sus'], ['']]


def test_vote_entre_lecteurs():
    from moteur import ocr_paroles

    class Lex:
        syl, mots, langue = {'dieu': 5, 'dicu': 6}, {}, None

        def syllabe(self, t):
            return math.log(1 + self.syl.get(ocr_paroles.forme(t), 0))

        def mot(self, s):
            return 0.0
    # Audiveris « Dicu », PP-OCR « Dicu », le second lecteur « Dieu » ; un lexique qui préfère à peine « dicu » :
    # deux lecteurs d'accord l'emportent sur un seul
    cands = [['Dieu', 'Dicu', 'Dieu']]
    assert ocr_paroles.choisit(cands, ['single'], Lex(), accord=0.0) == ['Dicu']
    assert ocr_paroles.choisit(cands, ['single'], Lex(), accord=P.ACCORD_LECTEURS) == ['Dieu']


# --- traits d'union (chantier D) ---------------------------------------------------------------------

def _ligne_avec_traits():
    """Ligne de paroles fabriquée (interligne 20) : « lettres » de 16 x 20 pixels (minuscules entre y = 20 et 40),
    un trait d'union entre la 1re et la 2e syllabe (x 60-70, à mi-hauteur), un trait de prolongation sur la ligne
    de base après la 3e (x 170-260), un point sur la ligne de base, un accent au-dessus des lettres et un long trait à
    mi-hauteur (soufflet, trait de prolongation mal placé : x 360-460)."""
    from PIL import Image
    a = np.full((60, 500), 255, np.uint8)
    for x in (10, 30, 90, 110, 130, 150, 300, 320):
        a[20:40, x:x + 16] = 0
    a[28:33, 60:71] = 0  # trait d'union : 11 x 5, presque un pavé (scan à 150 dpi)
    a[38:40, 170:260] = 0  # trait de prolongation
    a[36:40, 280:284] = 0  # point
    a[12:15, 92:100] = 0  # accent
    a[29:31, 360:460] = 0  # long trait à mi-hauteur
    return Image.fromarray(a)


def test_trait_d_union_vu_sur_l_image():
    xs = P.traits_union(_ligne_avec_traits(), 20.0)
    assert len(xs) == 1 and 60 <= xs[0] <= 71


def test_trait_vu_lie_deux_syllabes_que_le_lecteur_a_separees():
    """Le lecteur écrit « dou ce » : le trait vu sur l'image entre les deux syllabes en fait un seul mot."""
    ls = lettres('dou ce ma', pas=10, espace=20)
    _, syl = P.segmente(ls)
    assert [sy for _, _, sy in syl] == ['single', 'single', 'single']
    _, syl = P.segmente(ls, tirets=[38])  # entre « u » (x 20-30) et « c » (x 50-60)
    assert textes(syl) == [('dou', 'begin'), ('ce', 'end'), ('ma', 'single')]


def test_trait_en_fin_de_ligne_le_mot_continue():
    """« Jé- » en fin de système reste « begin » (lu par le lecteur ou vu sur l'image)."""
    _, syl = P.segmente(lettres('ma vie Jé-'))
    assert textes(syl)[-1] == ('Jé', 'begin')
    ls = lettres('ma vie Jé')
    fin = ls[-1][2]
    _, syl = P.segmente(ls, tirets=[fin + 15], fin_ligne=50)
    assert textes(syl)[-1] == ('Jé', 'begin')
    _, syl = P.segmente(ls, tirets=[fin + 80], fin_ligne=50)  # trop loin : autre chose
    assert textes(syl)[-1] == ('Jé', 'single')


def test_mot_continue_au_systeme_suivant():
    import xml.etree.ElementTree as ET

    def ly(sy):
        e = ET.Element('lyric')
        ET.SubElement(e, 'syllabic').text = sy
        return e
    s0 = [ly('single'), ly('begin')]
    s1 = [ly('single'), ly('single')]
    s2 = [ly('begin'), ly('end')]
    s3 = [ly('begin'), ly('end')]
    P.continue_mots({(0, '1', 1): {0: s0, 1: s1}, (0, '1', 2): {4: s2, 6: s3}})
    assert [e.findtext('syllabic') for e in s1] == ['end', 'single']
    assert s3[0].findtext('syllabic') == 'begin'  # systèmes non consécutifs : rien
