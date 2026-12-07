"""Tests des corrections du chantier 06d (jeu de réglage externe PDMX) : liaisons d'expression et altérations, clé de
sol au « (8) » entre parenthèses. Ils s'appuient sur la suite B2 (graveur.py, fixture lire) et échouent avec le moteur
d'avant 06d."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N


def hauteurs(modele, portee=0):
    return [(F(n['t']), int(n['pitch'])) for n in sorted(modele['portees'][portee]['notes'], key=lambda n: F(n['t']))]


def test_liaison_d_expression_ne_porte_pas_l_alteration(lire):
    # fa♯ imprimé dans la mesure 1 ; mesure 2 : sol lié par une liaison d'expression à un fa sans altération. Ce fa
    # est naturel (l'altération ne vaut que dans sa mesure) ; seule une liaison de prolongation (même hauteur) la
    # prolonge au-delà de la barre
    m1 = Mesure([[[N(('F#4',), F(1)), N(('G4',), F(1)), N(('A4',), F(1)), N(('B4',), F(1))]]])
    m2 = Mesure([[[N(('G4',), F(1), liaison=True), N(('F4',), F(1)), N(('E4',), F(1)), N(('D4',), F(1))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))


def test_liaison_de_prolongation_garde_l_alteration(lire):
    # fa♯ lié par-dessus la barre à un fa sans altération imprimée : c'est le même fa♯
    m1 = Mesure([[[N(('G4',), F(1)), N(('A4',), F(1)), N(('B4',), F(1)), N(('F#4',), F(1), liaison=True)]]])
    m2 = Mesure([[[N(('F#4',), F(1), sans_alteration=True), N(('G4',), F(1)), N(('A4',), F(1)), N(('B4',), F(1))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert (F(4), 66) in hauteurs(m) or (F(3), 66) in hauteurs(m) and F(4) not in dict(hauteurs(m)), hauteurs(m)
    assert all(h != 65 for _, h in hauteurs(m)), hauteurs(m)


def test_cle_de_sol_au_huit_entre_parentheses(lire):
    # MuseScore 3 grave parfois la clé de sol octaviée avec son « 8 » entre parenthèses (SMuFL E057). Le lecteur doit
    # la reconnaître comme une clé : sinon la portée n'a pas de clé lue, son armure n'est pas lue, et un ténor ne
    # descend pas d'une octave (convention chorale de la clé de sol simple sous un nom de ténor)
    m1 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1)), N(('E5',), F(1)), N(('C5',), F(1))]]])
    part = G.Partition([G.Portee('Ténor', 'G8p')], [G.Systeme([0], [m1])])
    m = lire(part)
    assert [h for _, h in hauteurs(m)] == [60, 62, 64, 60], hauteurs(m)


def test_initiales_collees_d_un_nom_de_deux_mots(lire):
    # premier système : « Canto » et « Basso Continuo » ; ensuite « C » et « BC » : « BC » abrège « Basso Continuo »
    # (une initiale par mot), ce n'est pas un nouveau pupitre
    def mesure(h1, h2):
        return Mesure([[[N((h1,), F(4))]], [[N((h2,), F(4))]]])
    part = G.Partition([G.Portee('Canto'), G.Portee('Basso Continuo', 'F')],
                       [G.Systeme([0, 1], [mesure('C5', 'C3'), mesure('D5', 'D3')]),
                        G.Systeme([0, 1], [mesure('E5', 'E3'), mesure('F5', 'F3')], noms=('C', 'BC'))])
    m = lire(part)
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_changement_de_chiffrage_imprime_sur_une_autre_portee(lire):
    # MuseScore n'imprime parfois un changement de chiffrage (3/4) que sur les portées qui chantent dans la mesure :
    # la portée du haut, qui se tait, n'en a pas
    S = G.Silence
    m1 = Mesure([[[N(('C5',), F(2))]], [[N(('C4',), F(2))]]], chiffrage=(2, 4))
    m2 = Mesure([[[S(F(3), pause=True)]], [[N(('D4',), F(1)), N(('E4',), F(1)), N(('F4',), F(1))]]],
                chiffrage=(3, 4), chiffrage_portees=(1,))
    m3 = Mesure([[[N(('C5',), F(2), points=1)]], [[N(('G4',), F(2), points=1)]]])
    part = G.Partition([G.Portee('Soprano'), G.Portee('Alto')], [G.Systeme([0, 1], [m1, m2, m3])], chiffrage=(2, 4))
    m = lire(part)
    assert [x['ts'] for x in m['mesures']] == [[2, 4], [3, 4], [3, 4]], [x['ts'] for x in m['mesures']]
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_precaution_avant_la_barre_ne_vaut_pas_pour_la_mesure(lire):
    # chiffrage de précaution gravé avant la barre de fin du système ; sur une portée qui se tait (pause), il vient
    # après le silence : ce n'est pas le chiffrage de la mesure, il vaut pour le système suivant
    S = G.Silence
    m1 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1))]], [[S(F(2), pause=True)]]])
    m2 = Mesure([[[N(('E5',), F(1)), N(('F5',), F(1))]], [[S(F(2), pause=True)]]], precaution=(3, 4),
                precaution_avant_barre=True)
    m3 = Mesure([[[N(('G5',), F(2), points=1)]], [[S(F(3), pause=True)]]], chiffrage=(3, 4))
    part = G.Partition([G.Portee('Soprano'), G.Portee('Alto')],
                       [G.Systeme([0, 1], [m1, m2]), G.Systeme([0, 1], [m3])], chiffrage=(2, 4))
    m = lire(part)
    assert [x['ts'] for x in m['mesures']] == [[2, 4], [2, 4], [3, 4]], [x['ts'] for x in m['mesures']]


def test_chiffrage_entre_fin_et_debut_de_reprise(lire):
    # « :|| C ||: » : le nouveau chiffrage est gravé entre la barre de fin de reprise et celle de début de reprise
    m1 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1))]]], reprise_fin=True)
    m2 = Mesure([[[N(('E5',), F(1)), N(('F5',), F(1)), N(('G5',), F(2))]]], chiffrage=(4, 4), reprise_debut=True)
    m3 = Mesure([[[N(('C5',), F(4))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2, m3])], chiffrage=(2, 4))
    m = lire(part)
    assert [x['ts'] for x in m['mesures'] if x.get('passage', 1) == 1] == [[2, 4], [4, 4], [4, 4]], m['mesures']


def test_accord_a_l_octave_hampe_descendante(lire):
    # accord large (octave) à hampe descendante : la hampe part de la tête du haut. Comparée au milieu de l'accord, elle
    # passait pour montante ; le crochet descendant de la croche n'était alors pas le sien (croche lue noire)
    m1 = Mesure([[[N(('A2', 'A3'), F(1, 2), hampe='bas'), N(('A2', 'A3'), F(1), hampe='bas'),
                   N(('A2', 'A3'), F(1, 2), hampe='bas'), N(('D3', 'A3'), F(1), hampe='bas'),
                   N(('D3', 'A3'), F(1), hampe='bas')]]])
    part = G.Partition([G.Portee('Basse', 'F')], [G.Systeme([0], [m1])])
    m = lire(part)
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_armure_gravee_avant_un_changement_de_cle(lire):
    # incipit d'édition ancienne : nouvelle armure (fa♯) puis nouvelle clé (sol), dans cet ordre ; le dièse est posé
    # pour l'ancienne clé (fa, sur la 4e ligne) et se lit dans celle-ci, pas dans la nouvelle
    m1 = Mesure([[[N(('C3',), F(4))]]])
    m2 = Mesure([[[N(('F#4',), F(1), sans_alteration=True), N(('G4',), F(1)), N(('A4',), F(1)),
                   N(('F#4',), F(1), sans_alteration=True)]]],
                armure=(('F3', 'diese'),), cles=((0, 'G'),), armure_avant_cle=True)
    part = G.Partition([G.Portee('Alto', 'F')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_armure_apres_changement_de_cle(lire):
    # ordre habituel : nouvelle clé, puis l'armure posée pour elle (fa♯ sur la 5e ligne de la clé de sol)
    m1 = Mesure([[[N(('C3',), F(4))]]])
    m2 = Mesure([[[N(('F#4',), F(1), sans_alteration=True), N(('G4',), F(1)), N(('A4',), F(1)),
                   N(('F#5',), F(1), sans_alteration=True)]]],
                armure=(('F5', 'diese'),), cles=((0, 'G'),))
    part = G.Partition([G.Portee('Alto', 'F')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_chiffrage_grave_en_fin_de_mesure_vaut_pour_la_suivante(lire):
    # MuseScore 4 grave le nouveau chiffrage à la fin de la mesure qui précède le changement (avant une barre de
    # reprise), après toutes ses notes ; la mesure suivante n'en a pas d'autre
    m1 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1))]]])
    m2 = Mesure([[[N(('E5',), F(2))]]], precaution=(4, 4), precaution_avant_barre=True)
    m3 = Mesure([[[N(('F5',), F(1)), N(('G5',), F(1)), N(('A5',), F(2))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2, m3])], chiffrage=(2, 4))
    m = lire(part)
    assert [x['ts'] for x in m['mesures']] == [[2, 4], [2, 4], [4, 4]], [x['ts'] for x in m['mesures']]
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_paroles_en_cyrillique(lire):
    # une syllabe est un texte qui contient une lettre, de n'importe quelle écriture (ici le cyrillique)
    m1 = Mesure([[[N(('C5',), F(1), paroles={1: ('Го', 'begin')}), N(('D5',), F(1), paroles={1: ('спо', 'middle')}),
                   N(('E5',), F(1), paroles={1: ('ди', 'end')}), N(('C5',), F(1), paroles={1: ('ми', 'begin')})]]])
    m2 = Mesure([[[N(('D5',), F(2), paroles={1: ('луй', 'end')}), N(('C5',), F(2), paroles={1: ('нас', 'single')})]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert not G.ecarts(m, part), chr(10).join(G.ecarts(m, part))


def test_pause_multiple(lire):
    # pause de 8 mesures (barre épaisse, « 8 » au-dessus) : 8 mesures de silence, les notes suivantes après elles
    m1 = Mesure([[[N(('C5',), F(4))]]])
    m2 = Mesure([[[]]], pause_multiple=8)
    m3 = Mesure([[[N(('D5',), F(2)), N(('E5',), F(2))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1, m2, m3])])
    m = lire(part)
    assert len([x for x in m['mesures'] if x.get('passage', 1) == 1]) == 10, len(m['mesures'])
    assert hauteurs(m) == [(F(0), 72), (F(36), 74), (F(38), 76)], hauteurs(m)


def test_incipit_colle_a_la_musique_sans_barre(lire):
    # incipit (pause dans l'ancien chiffrage) puis, sans barre, le nouveau chiffrage et la musique : le chiffrage
    # gravé entre les silences de l'incipit et les notes marque une barre invisible
    S = G.Silence
    m1 = Mesure([[[S(F(4), pause=True)]], [[S(F(4), pause=True)]]], sans_barre_fin=True)
    m2 = Mesure([[[N(('D5',), F(4)), N(('C5',), F(1)), N(('A4',), F(1))]], [[N(('F4',), F(4)), N(('G4',), F(2))]]],
                chiffrage=(3, 2))
    m3 = Mesure([[[N(('C5',), F(4)), N(('B4',), F(2))]], [[N(('A4',), F(4)), N(('G4',), F(2))]]])
    part = G.Partition([G.Portee('Canto'), G.Portee('Alto')], [G.Systeme([0, 1], [m1, m2, m3])], chiffrage=(2, 2))
    m = lire(part)
    assert [x['ts'] for x in m['mesures']] == [[2, 2], [3, 2], [3, 2]], [x['ts'] for x in m['mesures']]
    assert hauteurs(m) == [(F(4), 74), (F(8), 72), (F(9), 69), (F(10), 72), (F(14), 71)], hauteurs(m)


def test_mesure_plus_longue_que_son_chiffrage(lire):
    # mesure trop pleine (deux blanches en 2/4, sans autre chiffrage) : chaque portée est une ligne simple, de même
    # durée sur toutes les portées ; c'est la durée de la mesure (et non deux voix coupées pour tenir dans 2/4)
    m1 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1))]], [[N(('A4',), F(1)), N(('B4',), F(1))]]])
    m2 = Mesure([[[N(('E5',), F(2), hampe='bas'), N(('G4',), F(2), hampe='haut')]],
                 [[N(('C4',), F(2), hampe='haut'), N(('B4',), F(2), hampe='bas')]]])
    m3 = Mesure([[[N(('F5',), F(2))]], [[N(('A4',), F(2))]]])
    part = G.Partition([G.Portee('Soprano'), G.Portee('Alto')], [G.Systeme([0, 1], [m1, m2, m3])], chiffrage=(2, 4))
    m = lire(part)
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_deux_voix_a_la_seconde_ne_font_pas_une_ligne(lire):
    # la tête de la seconde voix, à la seconde de la première au même instant, est décalée à droite (après le point) :
    # ce n'est pas une ligne simple de 8 temps, la mesure garde ses 4 temps
    m1 = Mesure([[[N(('D5',), F(2), points=1), N(('G5',), F(1))],
                  [N(('C5',), F(1), decale=1.9), N(('C5',), F(1)), N(('B4',), F(2))]],
                 [[N(('B4',), F(2), points=1), N(('E5',), F(1))],
                  [N(('A4',), F(1), decale=1.9), N(('A4',), F(1)), N(('G4',), F(2))]]])
    m2 = Mesure([[[N(('C5',), F(4))]], [[N(('A4',), F(4))]]])
    part = G.Partition([G.Portee('Soprano'), G.Portee('Alto')], [G.Systeme([0, 1], [m1, m2])])
    m = lire(part)
    assert [x['duree'] for x in m['mesures']] == [4, 4], [x['duree'] for x in m['mesures']]
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))
