"""Retour d'un choriste (Joy to the World, 2026-12-23) : voix d'hommes chantées sur « o ». Leur portée n'a de paroles
propres que pour une entrée décalée ; le reste est écrit sous la portée du haut, au même rythme."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N
from moteur import lignes


def note(t, pitch, dur=1, **paroles):
    """paroles : c1='la', c2='na-' (couplet 1, couplet 2 ; « - » : le mot continue ; « -x » : il finit)."""
    ly = {}
    for k, x in paroles.items():
        ly[int(k[1:])] = {'texte': x.strip('-'), 'syl': 'begin' if x.endswith('-') else
                          'end' if x.startswith('-') else 'single'}
    return {'t': F(t), 'dur': F(dur), 'pitch': pitch, 'voix': '1', 'paroles': ly, 'po': False,
            'mesure': 1 + int(t) // 4, 'passage': 1}


def partition(haut, bas, n=4):
    def portee(nom, cle, notes):
        return {'nom': nom, 'cle': cle, 'armure': 0, 'notes': notes, 'silences': [], 'instrument': ''}
    return {'mesures': [{'n': k + 1, 'orig': k, 'num': str(k + 1), 'passage': 1, 'debut': F(4 * k), 'duree': F(4),
                         'sys': 0} for k in range(n)],
            'portees': [portee('Soprano', 'G', haut), portee('Basse', 'F', bas)]}


def chante(p, nom='Basse', **kw):
    st = lignes.structure_auto(p)
    return st, [(e['t'], e['pitch'], e.get('texte')) for e in lignes.toutes(p, st, **kw)[nom]['evts'] if e['pitch']]


def test_paroles_propres_a_un_passage_le_reste_repris():
    haut = [note(t, 72, c1=f'h{t}') for t in range(16)]
    bas = [note(t, 50 + t % 2, **({'c1': f'b{t}'} if 8 <= t < 12 else {})) for t in range(16)]
    st, evts = chante(partition(haut, bas))
    assert st[1]['paroles_de'] == 0 and st[0]['paroles_de'] is None
    assert [e[2] for e in evts] == [f'b{t}' if 8 <= t < 12 else f'h{t}' for t in range(16)]


def test_vocalise_sous_les_paroles_non_reprise():
    # « Ah » tenu en rondes sous des noires qui ont des paroles : la vocalise reste une vocalise
    haut = [note(t, 72, c1=f'h{t}') for t in range(32)]
    bas = [note(t, 50, c1='Ah') for t in range(4)] + [note(4 * k, 50 + k, 4) for k in range(1, 8)]
    st, evts = chante(partition(haut, bas, 8))
    assert st[1]['paroles_de'] is None
    assert all(e[2] is None for e in evts[4:])


def test_syllabes_tombees_pendant_une_note_tenue():
    # mesure 2 : « Lord is » sur une blanche pointée et une noire ; mesure 3 : « hea-ven » sur une seule blanche
    haut = [note(t, 72, c1='la') for t in range(4)] + [note(4, 72, 2, c1='Lord'), note(6, 71, 2, c1='is'),
            note(8, 72, c1='hea-'), note(9, 71, c1='-ven'), note(10, 71, 2, c1='and')] + [
            note(t, 72, c1='lo') for t in range(12, 16)]
    bas = [note(t, 50) for t in range(4)] + [note(4, 50, 3), note(7, 52), note(8, 50, 2), note(10, 48, 2)] + [
        note(t, 50, c1='mi') for t in range(12, 16)]
    st, evts = chante(partition(haut, bas))
    assert st[1]['paroles_de'] == 0
    assert evts[4:9] == [(F(4), 50, 'Lord'), (F(7), 52, 'is'), (F(8), 50, 'hea'), (F(9), 50, 'ven'), (F(10), 48, 'and')]


def test_debut_de_mot_tombe_entre_deux_notes():
    # « nos cam-pagnes » sur noire pointée, croche, blanche ; l'autre voix, sans paroles
    # écrites, chante noire, noire, blanche : « cam » va sur sa deuxième noire
    haut = [note(t, 72, c1='la') for t in range(4)] + [note(4, 72, F(3, 2), c1='nos'), note(F(11, 2), 71, F(1, 2), c1='cam-'),
            note(6, 72, 2, c1='-pagnes')] + [note(t, 72, c1='lo') for t in range(8, 12)]
    bas = [note(t, 50) for t in range(4)] + [note(4, 50), note(5, 48), note(6, 47, 2)] + [note(t, 50) for t in range(8, 12)]
    _, evts = chante(partition(haut, bas, 3))
    assert evts[4:7] == [(F(4), 50, 'nos'), (F(5), 48, 'cam'), (F(6), 47, 'pagnes')]


def test_syllabe_tombee_au_rythme_different_ailleurs():
    # le reste de la partition est en rondes sous des noires (pas le même rythme) : la syllabe n'est pas perdue pour autant
    haut = [note(t, 72, c1=f'h{t}') for t in range(16)] + [note(16, 72, F(3, 2), c1='nos'),
            note(F(35, 2), 71, F(1, 2), c1='mon-'), note(18, 72, 2, c1='-tagnes')]
    bas = [note(4 * k, 50 + k, 4) for k in range(4)] + [note(16, 50), note(17, 48), note(18, 47, 2)]
    _, evts = chante(partition(haut, bas, 5))
    assert [e[2] for e in evts] == ['h0', 'h4', 'h8', 'h12', 'nos', 'mon', 'tagnes']


def test_syllabe_tombee_juste_avant_une_attaque_libre():
    # « -ri- » une double croche avant l'attaque suivante, sans syllabe elle aussi : c'est elle qui la chante
    haut = [note(0, 72, F(7, 4), c1='Glo-'), note(F(7, 4), 71, F(5, 4), c1='-ri-'), note(3, 72, c1='-a')] + [
        note(t, 72, c1='lo') for t in range(4, 8)]
    bas = [note(0, 50), note(1, 48), note(2, 47), note(3, 45)] + [note(t, 50) for t in range(4, 8)]
    _, evts = chante(partition(haut, bas, 2))
    assert [e[2] for e in evts[:4]] == ['Glo', None, 'ri', 'a']


def test_entree_apres_un_silence_au_milieu_d_une_syllabe():
    # « Re-garde » : les femmes commencent sur le temps, les hommes un temps plus tard, sur leur propre « Re- »
    haut = [note(t, 72, c1='la') for t in range(4)] + [note(4, 72, 2, c1='Re-'), note(6, 71, c1='-gar-'),
                                                       note(7, 72, c1='-de')]
    bas = [note(t, 50) for t in range(4)] + [note(5, 50), note(6, 48), note(7, 47)]
    _, evts = chante(partition(haut, bas, 2))
    assert [e[2] for e in evts[4:]] == ['Re', 'gar', 'de']


def test_melisme_d_un_couplet_non_comble_par_le_premier():
    # couplet 2 : « re-peat » avec un mélisme là où le couplet 1 a une syllabe ; le refrain (couplet 1 seul) reste
    haut = [note(0, 72, c1='hea-', c2='peat'), note(1, 71, c1='-ven'), note(2, 72, 2, c1='and', c2='the'),
            note(4, 72, 2, c1='sing', c2='joy'), note(6, 74, 2, c1='Glo-'), note(8, 72, 4, c1='-ria')]
    p = partition(haut, [], 3)
    _, evts = chante(p, 'Soprano', couplet=2)
    assert [e[2] for e in evts] == ['peat', None, 'the', 'joy', 'Glo', 'ria']


def test_note_tenue_ne_prend_pas_la_syllabe_de_l_autre_voix():
    v1 = [note(0, 72, c1='sing'), dict(note(1, 72), liee=True)]
    v2 = [dict(note(0, 60, c1='sing'), voix='2'), dict(note(1, 62, c1='heavn'), voix='2')]
    haut, bas = lignes.construit({'nom': '', 'notes': v1 + v2, 'silences': []}, 2)
    assert [(e['t'], e['dur'], e['texte']) for e in haut] == [(F(0), F(2), 'sing')]
    assert [e['texte'] for e in bas] == ['sing', 'heavn']


def test_texte_minuscule_ne_decale_pas_les_couplets(lire):
    def m(*mots, **kw):
        return Mesure([[[N(('C5',), F(1), paroles={1: (x, 'single'), 2: (x + 'e', 'single')}, **(kw if i == 0 else {}))
                         for i, x in enumerate(mots)]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [
        m('Joy', 'to', 'the', 'world', annotations=((0, 5.5, 'ranges', 'heit', 2.8),)), m('Let', 'earth', 'her', 'King')])])
    e = G.ecarts(lire(part), part)
    assert not e, '\n'.join(e)


def test_couplets_d_une_autre_police_sous_la_derniere_portee(lire):
    # paroles propres des hommes, en Times sous la dernière portée : leurs trois couplets sont lus
    haut = [N(('C5',), F(1), paroles={k: (x, 'single') for k in (1, 3)}) for x in ('Joy', 'to', 'all', 'the')]
    mots = (('na', 'so', 'won'), ('ture', 'und', 'ders'), ('and', 'joy', 'of'), ('sing', 'loud', 'His'))
    bas = [N(('C3',), F(1), annotations=tuple((0, 7 + 2.2 * k, t, 'tiro', 10) for k, t in enumerate(ts))
             + (((2.2, 7, '-', 'tiro', 10),) if i == 0 else ())) for i, ts in enumerate(mots)]
    haut2 = [N(('C5',), F(1), paroles={k: (x, 'single') for k in (1, 3)}) for x in ('world', 'of', 'men', 'who')]
    bas2 = [N(('C3',), F(1)) for _ in range(4)]
    part = G.Partition([G.Portee('Femmes'), G.Portee('Hommes', 'F')],
                       [G.Systeme([0, 1], [Mesure([[haut2], [bas2]]), Mesure([[haut], [bas]])])])
    lues = [n['paroles'] for n in lire(part)['portees'][1]['notes'] if n['mesure'] == 2]
    assert [tuple(p[k]['texte'] for k in (1, 2, 3)) for p in lues] == list(mots)


def test_texte_propre_d_une_voix_divisee_garde():
    # « la joie, (dans la joie,) les pluies » : la réponse, sur la deuxième ligne de paroles, n'est pas un mélisme
    haut = [note(0, 72, c1='joie'), note(1, 71, c2='dans'), note(2, 72, c2='la'), note(3, 71, c2='joie'),
            note(4, 72, 4, c1='Les')]
    _, evts = chante(partition(haut, [], 2), 'Soprano')
    assert [e[2] for e in evts] == ['joie', 'dans', 'la', 'joie', 'Les']


def test_syllabe_apres_un_silence_gardee():
    haut = [note(0, 72, c1='Cieux'), note(2, 71, c2='Ho-'), note(3, 72, c1='-san-'), note(4, 71, 4, c1='-na')]
    _, evts = chante(partition(haut, [], 2), 'Soprano')
    assert [e[2] for e in evts] == ['Cieux', 'Ho', 'san', 'na']


def test_entree_apres_un_silence_sur_une_fin_de_mot():
    # la basse finit « na-ture sing » ; le ténor, qui rentre sur « -ture », chante « and hea-ven » avec les femmes
    haut = [note(t, 72, c1='la') for t in range(4)] + [note(7, 72, c1='and'), note(8, 71, 2, c1='hea-'),
            note(10, 72, 2, c1='-ven')] + [note(t, 72, c1='lo') for t in range(12, 16)]
    basse = [note(t, 45) for t in range(4)] + [note(6, 45, c1='na-'), note(7, 45, c1='-ture'), note(8, 45, 4, c1='sing')] + [
        note(t, 45) for t in range(12, 16)]
    tenor = [dict(note(t, 57), voix='0') for t in range(4)] + [
        dict(note(7, 57, c1='-ture'), voix='0'), dict(note(8, 55, 2, c1='sing'), voix='0'), dict(note(10, 57, 2), voix='0')] + [
        dict(note(t, 57), voix='0') for t in range(12, 16)]
    portee = {'nom': 'Portée 2', 'cle': 'F', 'silences': [
        {'t': F(4), 'dur': F(3), 'voix': '0', 'visible': True, 'mesure': 2}], 'notes': sorted(tenor + basse, key=lambda n: n['t'])}
    t, b = lignes.construit(portee, [1, 1], emprunt=haut)
    assert [e.get('texte') for e in t if e['pitch'] and 4 <= e['t'] < 12][-3:] == ['and', 'hea', 'ven']
    assert [e.get('texte') for e in b if e['pitch'] and 4 <= e['t'] < 12] == ['na', 'ture', 'sing']


def test_liaison_aplatie_en_petits_traits():
    # Finale imprimé en PDF : la liaison est un polygone d'une cinquantaine de traits droits, sans courbe
    import math
    import pymupdf
    from moteur import vectoriel
    doc = pymupdf.open()
    page = doc.new_page()

    def polygone(pts):
        sh = page.new_shape()
        sh.draw_polyline(pts + pts[:1])
        sh.finish(color=None, fill=(0, 0, 0), closePath=True)
        sh.commit()

    def arc(x, y, larg, creux, ep):
        haut = [(x + larg * k / 24, y + creux * math.sin(math.pi * k / 24)) for k in range(25)]
        bas = [(x + larg * k / 24, y + (creux + ep) * math.sin(math.pi * k / 24)) for k in range(23, 0, -1)]
        return haut + bas
    polygone(arc(100, 100, 40, 4, 1.2))                                           # liaison
    polygone([(200 + 2 * k, 100.0) for k in range(20)] + [(238 - 2 * k, 103.0) for k in range(20)])  # ligature droite
    fuseau = [(400 + 40 * k / 24, 0.9 * math.sin(math.pi * k / 24)) for k in range(25)]
    polygone([(x, 100 - y) for x, y in fuseau] + [(x, 100 + y) for x, y in fuseau[-2:0:-1]])      # fuseau droit
    polygone([(300 + 8 * math.cos(k / 4), 100 + 6 * math.sin(k / 4)) for k in range(25)])           # tête, lettre
    lues = vectoriel.traits_page(page, 6.0)[2]
    assert [round(c[0]) for c in lues] == [100]
