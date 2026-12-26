"""Paroles et silences voix par voix d'un chœur serré (rapport 25) : une étiquette (« T.{ »,
« ATB.{ », « A&T: ») dit qui chante un texte ; sans étiquette, le texte des basses n'est pas celui des ténors qui chantent au
rythme des femmes ; la pause d'une voix la fait taire (voix_paroles.py, vectoriel._pauses_dessinees)."""
from fractions import Fraction as F

import graveur as G
import pytest
from graveur import Mesure, Note as N, Silence as R
from moteur import fredonne, lignes, voix_paroles

SOUS, DESSUS, MILIEU = 7.2, -3.0, 9.0  # ligne de base d'un texte, en interlignes sous le haut de sa portée


def voix(hauteurs, valeurs, textes=(), y=SOUS, etiquette='', police='helv'):
    """Une voix dont les paroles sont des textes libres. « la- » : le mot continue. etiquette : devant le premier."""
    out = []
    for i, (h, v) in enumerate(zip(hauteurs.split(), valeurs)):
        ann = []
        t = textes[i] if i < len(textes) else ''
        if t:
            ann.append((-0.2, y, t.rstrip('-'), police, 8))
            if t.endswith('-'):
                ann.append((2.6, y, '-', police, 8))
        if t and etiquette and not any(textes[:i]):
            ann.append((-0.5 - 1.1 * len(etiquette), y, etiquette, police, 6.5))
        out.append(N((h,), F(v), annotations=tuple(ann)))
    return out


def choeur(*systemes, ecart=16.0):
    return G.Partition([G.Portee('S A', 'G'), G.Portee('T B', 'F')],
                       [G.Systeme([0, 1], [Mesure(m, largeur=32) for m in s]) for s in systemes], ecart_portees=ecart)


def chante(modele, couplet=1):
    st = lignes.structure_auto(modele)
    return {n: [e.get('texte') or (e.get('fredonne') and '(' + e['fredonne'] + ')') or '~' for e in x['evts'] if e['pitch']]
            for n, x in lignes.toutes(modele, st, couplet).items()}


NOIRES, BLANCHES = (1, 1, 1, 1), (2, 2)
S, A, T, B = 'C5 D5 E5 D5', 'E4 F4 G4 F4', 'E3 F3 G3 F3', 'C3 D3 C3 D3'
S2, A2, T2, B2 = 'C5 D5', 'E4 F4', 'E3 F3', 'C3 D3'


@pytest.mark.parametrize('silence', [R(F(4), pause=True, decalage=-1), R(F(4), pause=True, pendue=True)])
def test_pause_d_une_voix_a_cote_de_l_autre(lire, silence):
    # les basses se taisent : elles ne doublent pas les ténors
    m = lire(choeur([[[voix(S, NOIRES, ('na', 'me', 'ni', 'to')), voix(A, NOIRES)], [voix(T, NOIRES), [silence]]],
                     [[voix(S, NOIRES, ('ra', 'se', 'vi', 'zo')), voix(A, NOIRES)], [voix(T, NOIRES), voix(B, NOIRES)]]]))
    assert not m['alertes'] and [x['duree'] for x in m['mesures']] == [4, 4]
    c = chante(m)
    assert c['Ténor'] == ['na', 'me', 'ni', 'to', 'ra', 'se', 'vi', 'zo'] and c['Basse'] == ['ra', 'se', 'vi', 'zo']


def test_demi_pause_pendue_dans_une_voix_incomplete(lire):
    # une demi-pause décalée après une blanche reste une demi-pause
    m = lire(choeur([[[voix(S, NOIRES), voix(A, NOIRES)], [voix(T2, BLANCHES)]]]))
    objets = [([{'kind': 'n', 'segx': 1, 'dur': F(2), 'up': True}, {'kind': 'r', 'segx': 2, 'dur': F(2), 'up': None,
                                                                    'pend': True, 'glyphe': 0xE4E4}],)]
    from moteur import vectoriel
    vectoriel._pauses_dessinees(objets, {'x': (0, 9), 'duree': F(4)})
    assert m and objets[0][0][1]['dur'] == 2


def test_etiquettes_au_dessus_et_entre_les_portees(lire):
    m = lire(choeur([[[voix(S, NOIRES, ('Sing', 'al-', 'le-', 'lu'), DESSUS, 'S.{'),
                       voix(A2, BLANCHES, ('Glo-', 'ry'), SOUS, 'ATB.{')], [voix(T2, BLANCHES), voix(B2, BLANCHES)]]]))
    c = chante(m)
    assert c['Soprano'] == ['Sing', 'al', 'le', 'lu']
    assert c['Alto'] == c['Ténor'] == c['Basse'] == ['Glo', 'ry']


def test_texte_d_un_pupitre_qui_continue_au_systeme_suivant(lire):
    # « T.{ how den- » en italique, puis « ly the » sans étiquette : aux ténors ; les femmes et les basses ont leur texte
    s1 = [[[voix(S, NOIRES, ('na', 'me', 'ni', 'to')), voix(A, NOIRES)],
           [voix(T, NOIRES, ('', '', 'how', 'den-'), -3.4, 'T.{', 'heit'), voix(B2, BLANCHES, ('gu', 'vu'))]]]
    s2 = [[[voix(S, NOIRES, ('ra', 'se', 'vi', 'zo')), voix(A, NOIRES)],
           [voix(T2, BLANCHES, ('ly', 'the'), -3.4, police='heit'), voix(B, NOIRES, ('wa', 'xe', 'ty', 'ze'))]]]
    m = lire(choeur(s1, s2))
    c = chante(m)
    assert c['Soprano'] == c['Alto'] == ['na', 'me', 'ni', 'to', 'ra', 'se', 'vi', 'zo']
    assert c['Ténor'][2:] == ['how', 'den', 'ly', 'the']
    assert c['Basse'] == ['gu', 'vu', 'wa', 'xe', 'ty', 'ze']
    ly = [n['paroles'][1] for n in m['portees'][1]['notes'] if n['paroles'] and n['paroles'][1]['texte'] in ('den', 'ly')]
    assert [x['syl'] for x in ly] == ['begin', 'end']


def test_couplets_sous_une_seule_etiquette(lire):
    m1 = [[voix(S, NOIRES, ('na', 'me', 'ni', 'to'), DESSUS, 'S:'), voix(A2, BLANCHES, ('gu', 'vu'), SOUS, 'A&T:')],
          [voix(T2, BLANCHES), voix(B, NOIRES, ('wa', 'xe', 'ty', 'ze'))]]
    m1[0][1] = [N(n.hauteurs, n.valeur, annotations=n.annotations + ((-0.2, SOUS + 2, t, 'helv', 8),))
                for n, t in zip(m1[0][1], ('ka', 'lo'))]
    m = lire(choeur([m1]))
    assert chante(m, 1)['Alto'] == chante(m, 1)['Ténor'] == ['gu', 'vu']
    assert chante(m, 2)['Alto'] == chante(m, 2)['Ténor'] == ['ka', 'lo']
    assert chante(m)['Soprano'] == ['na', 'me', 'ni', 'to'] and chante(m)['Basse'] == ['wa', 'xe', 'ty', 'ze']


def test_fredonnement_de_pupitres_nommes(lire):
    m = lire(choeur([[[voix(S, NOIRES, ('na', 'me', 'ni', 'to'), SOUS, 'S.{'),
                       voix(A2, BLANCHES, ('Hum',), SOUS + 2.4, 'ATB.{')], [voix(T2, BLANCHES), voix(B2, BLANCHES)]]]))
    c = chante(m)
    assert c['Soprano'] == ['na', 'me', 'ni', 'to']
    assert c['Alto'] == c['Ténor'] == c['Basse'] == ['(m)', '(m)']


def test_texte_des_basses_pas_aux_tenors(lire):
    # sans étiquette : les ténors chantent au rythme des femmes, les basses ont leur texte
    m = lire(choeur([[[voix(S, NOIRES, ('na', 'me', 'ni', 'to')), voix(A, NOIRES)],
                      [voix(T, NOIRES), voix(B2, BLANCHES, ('gu', 'vu'))]]]))
    c = chante(m)
    assert c['Ténor'] == ['na', 'me', 'ni', 'to'] and c['Basse'] == ['gu', 'vu']


def test_mots_perdus_sous_la_portee_des_hommes(lire):
    # un mot égaré sous les basses n'est pas leur texte : elles gardent celui des femmes, noté entre les portées
    m = lire(choeur([[[voix(S, NOIRES, ('na', 'me', 'ni', 'to')), voix(A2, BLANCHES, ('gu', 'vu'), SOUS + 2.4, 'A:')],
                      [voix(T, NOIRES), voix(B, NOIRES)]],
                     [[voix(S, NOIRES, ('ra', 'se', 'vi', 'zo')), voix(A, NOIRES)],
                      [voix(T, NOIRES), voix(B, NOIRES, ('', '', 'xe', ''))]]]))
    c = chante(m)
    assert c['Alto'][:2] == ['gu', 'vu'] and c['Ténor'] == c['Basse'] == ['na', 'me', 'ni', 'to', 'ra', 'se', 'vi', 'zo']


def test_melisme_des_tenors_sur_leur_propre_texte(lire):
    # le texte des femmes n'a pas le rythme des ténors : rien ne change, ils ont celui de leur portée
    m = lire(choeur([[[voix(S2, BLANCHES, ('na', 'me')), voix(A2, BLANCHES)],
                      [voix(T, NOIRES), voix(B2, BLANCHES, ('gu', 'vu'))]]]))
    c = chante(m)
    assert c['Ténor'] == ['gu', '~', 'vu', '~'] and c['Basse'] == ['gu', 'vu']


def test_texte_sous_une_portee_qui_se_tait(lire):
    # les femmes se taisent : le texte écrit entre les portées est aux hommes, sans déborder sur la mesure suivante
    pause = [[R(F(4), pause=True)]]  # une portée d'une seule voix
    hommes = [voix(T, NOIRES, ('na', 'me', 'ni', 'to'), -5.0), voix(B, NOIRES)]
    m = lire(choeur([[pause, hommes], [[voix(S, NOIRES, ('ra', 'se', 'vi', 'zo')), voix(A, NOIRES)], pause]]))
    c = chante(m)
    assert c['Ténor'] == c['Basse'] == ['na', 'me', 'ni', 'to']
    assert c['Soprano'] == c['Alto'] == ['ra', 'se', 'vi', 'zo']


def test_ligne_nommee_au_dessus_du_systeme_suivant(lire):
    # « S.{ » écrit au-dessus du deuxième système n'est pas sous les basses du premier
    s1 = [[[voix(S, NOIRES, ('na', 'me', 'ni', 'to')), voix(A, NOIRES)], [voix(T, NOIRES), voix(B, NOIRES)]]]
    s2 = [[[voix(S, NOIRES, ('ra', 'se', 'vi', 'zo'), DESSUS, 'S.{'), voix(A2, BLANCHES, ('gu', 'vu'))],
           [voix(T2, BLANCHES), voix(B2, BLANCHES)]]]
    p = choeur(s1, s2)
    c = chante(lire(p))
    assert c['Basse'] == c['Ténor'] == ['na', 'me', 'ni', 'to', 'gu', 'vu']
    assert c['Soprano'] == ['na', 'me', 'ni', 'to', 'ra', 'se', 'vi', 'zo']


def test_une_portee_par_pupitre_garde_les_pistes(lire):
    m = lire(choeur([[[voix(S, NOIRES, ('na', 'me', 'ni', 'to'), DESSUS, 'S.{'), voix(A2, BLANCHES, ('gu', ''), SOUS, 'ATB.{')],
                      [voix(T2, BLANCHES), voix(B2, BLANCHES)]]]))
    avant = chante(m)
    neuve, st = lignes.separe(m)
    apres = {n: [e.get('texte') or '~' for e in x['evts'] if e['pitch']] for n, x in lignes.toutes(neuve, st, 1).items()}
    assert avant == apres and avant['Alto'] == ['gu', '~']


def test_credits_en_tete_de_page(lire):
    # « T: Martin » et « M: Dupont » au-dessus de la musique : l'auteur du texte n'est pas une étiquette de ténors
    haut = voix(S, NOIRES, ('na', 'me', 'ni', 'to'))
    haut[0] = N(haut[0].hauteurs, haut[0].valeur, annotations=haut[0].annotations + (
        (0, -5, 'T:', 'helv', 8), (2.5, -5, 'Martin', 'helv', 8), (14, -5, 'M:', 'helv', 8), (17, -5, 'Dupont', 'helv', 8)))
    c = chante(lire(choeur([[[haut, voix(A, NOIRES)], [voix(T, NOIRES), voix(B, NOIRES)]]])))
    assert all(v == ['na', 'me', 'ni', 'to'] for v in c.values())


def test_etiquette_en_plusieurs_mots(lire):
    # « S, A & B : » : trois mots, une seule étiquette
    haut = voix(S, NOIRES, ('na', 'me', 'ni', 'to'))
    haut[0] = N(haut[0].hauteurs, haut[0].valeur, annotations=haut[0].annotations + tuple(
        (x, SOUS, t, 'helv', 6.5) for x, t in ((-6.2, 'S,'), (-4.8, 'A'), (-3.6, '&'), (-2.4, 'B :'))))
    c = chante(lire(choeur([[[haut, voix(A2, BLANCHES)], [voix(T2, BLANCHES, ('gu', 'vu'), -4.4, 'T:'), voix(B, NOIRES)]]])))
    assert c['Soprano'] == c['Basse'] == ['na', 'me', 'ni', 'to'] and c['Alto'] == ['na', 'ni'] and c['Ténor'] == ['gu', 'vu']


def _m(zone, syl, qui=''):
    m = voix_paroles.Morceau(zone, 0, qui)
    m.syl = syl
    return m


def _s(t, x, y=0.0, lie=False, **k):
    return dict({'t': t, 'x': x + 1, 'x0': x, 'y': y, 'lie': lie, 'taille': 10, 'police': 'helv'}, **k)


@pytest.mark.parametrize('ys, attendu', [((0, 0, 0), ['je', 'dé', 'sire']), ((0, 1.5, 3), ['je', 'dé', 'sire']),
                                         ((0, 4.5, 4.5), ['je', 'dé', 'sire']), ((0, 9, 9), ['je'])])
def test_ligne_nommee_poussee_a_la_main(ys, attendu):
    # la fin d'un texte nommé, un peu plus haut ou plus bas, reste à ses voix ; un couplet de dessous, non
    syl = [_s('T:', 0)] + [_s(t, x, y, lie) for t, x, y, lie in zip(('je', 'dé', 'sire'), (10, 30, 50), ys, (True, True, False))]
    m = next(m for m in voix_paroles.morceaux(0, syl, ('helv', 10)) if m.qui)
    assert m.qui == 'T' and [s['t'] for s in m.syl] == attendu


def _reste(m, commun, attaques):
    """Abscisse où le ténor reprend le texte commun écrit au-dessus de sa portée."""
    notes = [[{'t': F(t), '_x': 10 * t, 'sens': 1, 'mesure': 1, 'paroles': {}} for t in ts] for ts in attaques]
    portees = [{'qui': q, 'notes': ns, 'silences': []} for q, ns in zip('ST', notes)]
    voix_ = [voix_paroles.voix_de(p['notes'], [], p['qui']) for p in portees]

    def pose(syl, _notes, _prec):
        chantees = {n['t'] for n in notes[0]}
        return [(F(int(s['x0'] // 10)), s['x0'], {'syl': 'single'}) for s in syl if s['x0'] // 10 in chantees]
    voix_paroles._rend_le_reste([m, commun], portees, voix_, pose)
    return m.fin


def test_texte_nomme_puis_texte_commun():
    huit = range(8)
    commun = _m(0, [_s('la', 10 * t) for t in huit])
    # « B: ne méprisez pas ... » sous la portée : la suite est au-dessus ; sans les points, rien ne le dit
    points = _m(1, [_s('pas', 20)], 'T')
    points.points = True
    assert _reste(points, commun, (huit, range(2, 8))) == 30
    assert _reste(_m(1, [_s('pas', 20)], 'T'), commun, (huit, range(2, 8))) is None
    # texte nommé entre les portées ; un mot coupé ne s'arrête pas ; un autre rythme non plus
    assert _reste(_m(0, [_s('pas', 20)], 'T'), commun, (huit, range(2, 8))) == 30
    assert _reste(_m(0, [_s('pas', 20, lie=True)], 'T'), commun, (huit, range(2, 8))) is None
    assert _reste(_m(0, [_s('pas', 20)], 'T'), commun, (range(0, 8, 2), (2, 3, 4, 5, 6, 7))) is None
    # une seule attaque ensuite : il faut que le texte nommé finisse par une ponctuation
    court = _m(0, [_s('la', x) for x in (0, 60)])
    assert _reste(_m(0, [_s('pas,', 20)], 'T'), court, (huit, (2, 6))) == 60
    assert _reste(_m(0, [_s('pas', 20)], 'T'), court, (huit, (2, 6))) is None


def test_altos_qui_rejoignent_le_texte_commun(lire):
    # « A: gu » puis la fin de la phrase de tous
    c = chante(lire(choeur([[[voix(S, NOIRES, ('na', 'me', 'ni', 'to')), voix('E4 F4 G4', (2, 1, 1), ('gu',), SOUS + 2.4, 'A:')],
                              [voix(T, NOIRES), voix(B, NOIRES)]]])))
    assert c['Alto'] == ['gu', 'ni', 'to'] and c['Soprano'] == c['Ténor'] == c['Basse'] == ['na', 'me', 'ni', 'to']


def test_texte_du_dessus_seulement_a_son_rythme():
    assert voix_paroles.prefere({0, 1, 2, 3}, {0, 2}, {0, 2}, {0, 1, 2, 3})
    assert not voix_paroles.prefere({0, 1, 2, 3}, {0}, {0}, {0, 1, 2})  # une syllabe manque : pas de preuve
    assert not voix_paroles.prefere({0, 1, 2, 3}, {0, 1, 2, 3}, {0, 2}, {0, 1, 2, 3})  # l'autre voix aussi


def test_phrase_entiere_aux_tenors(lire):
    # deuxième mesure : « Sei-gneur, que » a trois syllabes pour quatre noires, les ténors gardent la langue des femmes
    m = lire(choeur([[[voix(S, NOIRES, ('na', 'me', 'ni', 'to')), voix(A, NOIRES)],
                      [voix(T, NOIRES), voix(B2, BLANCHES, ('gu', 'vu'))]],
                     [[voix(S, NOIRES, ('ra', '', 'vi', 'zo')), voix(A, NOIRES)],
                      [voix(T, NOIRES), voix(B2, BLANCHES, ('wa', 'xe'))]]]))
    c = chante(m)
    assert c['Ténor'] == ['na', 'me', 'ni', 'to', 'ra', '~', 'vi', 'zo'] and c['Basse'] == ['gu', 'vu', 'wa', 'xe']


def test_deux_lignes_deux_voix():
    # deux lignes sous une portée, chacune au rythme d'une voix : leurs deux textes, pas deux couplets
    def notes(haut, bas, l1, l2):
        ns = [{'t': t, 'sens': s, 'paroles': {}} for s, ts in ((1, haut), (-1, bas)) for t in ts]
        for v, ligne in ((1, l1), (2, l2)):
            for n in ns:
                if n['t'] in ligne:
                    n['paroles'][v] = {'texte': f'{v}{n["t"]}', 'syl': 'single'}
        return ns
    haut, bas = (0, 1, 2, 3, 4, 5, 6, 7), (0, 2, 4, 6, 9, 11)
    ns = notes(haut, bas, haut, bas)
    assert voix_paroles.lignes_de_voix(ns)
    assert all(n['propres'] and [x['texte'][0] for x in n['paroles'].values()] == ['1' if n['sens'] > 0 else '2'] for n in ns)
    assert not voix_paroles.lignes_de_voix(notes(haut, haut, haut, haut))  # deux couplets


def test_paroles_par_voix_apres_l_editeur(lire, tmp_path):
    # le fichier corrigé ne dit ni les mélismes décidés voix par voix, ni les passages fredonnés : la structure, si
    from moteur import lecture
    m = lire(choeur([[[voix(S, NOIRES, ('na', 'me', 'ni', 'to'), SOUS, 'S.{'),
                       voix(A2, BLANCHES, ('Hum',), SOUS + 2.4, 'ATB.{')], [voix(T2, BLANCHES), voix(B2, BLANCHES)]],
                     [[voix(S, NOIRES, ('ra', 'se', 'vi', 'zo'), DESSUS, 'S.{'), voix(A2, BLANCHES, ('gu', ''), SOUS, 'ATB.{')],
                      [voix(T2, BLANCHES), voix(B2, BLANCHES)]]]))
    neuve, st = lignes.separe(m)
    lignes.musicxml_portees(neuve, tmp_path / 'lu.musicxml')
    relue = lecture.lire_musicxml(tmp_path / 'lu.musicxml', 'corrigé')

    def dit(p):
        return {n: [e.get('texte') or e.get('fredonne') or '~' for e in x['evts'] if e['pitch']]
                for n, x in lignes.toutes(p, st, 1).items()}
    assert dit(relue) == dit(neuve) and dit(neuve)['Alto'] == ['m', 'm', 'gu', '~']


def test_hum_ble_n_est_pas_une_bouche_fermee():
    def n(v, t, texte, syl):
        return {'t': F(t), 'dur': F(1), 'pitch': 60 + v, 'voix': str(v), 'paroles': {2: {'texte': texte, 'syl': syl}}}
    part = {'portees': [{'notes': [n(v, t, x, s) for t, x, s in ((0, 'hum', 'begin'), (1, 'ble', 'end')) for v in (1, 2)]}]}
    assert fredonne.applique(part) == 0
    assert all(x['paroles'] for x in part['portees'][0]['notes'])


@pytest.mark.parametrize('texte, qui', [('T.{', 'T'), ('SA.{', 'SA'), ('ATB.{', 'ATB'), ('A&T:', 'AT'), ('T :', 'T'),
                                        ('Hommes :', 'TB'), ('Ténor:', 'T'), ('Tous:', 'SATB'), ('Solo:', '')])
def test_lettres(texte, qui):
    assert voix_paroles.lettres(texte) == qui
