"""Règle « `lignes._accompagnement` écarte une portée sans paroles qui double à ≥ 80 % les portées chantées », le
réglage initial des pupitres qui en dépend (`structure_auto`), et la récitation de psalmodie partagée en une note par
syllabe (`_recitations`)."""
from fractions import Fraction as F

from moteur import lignes

GAMME = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76]


def note(t, pitch, texte=None):
    return {'t': F(t), 'dur': F(1), 'pitch': pitch, 'voix': '1', 'paroles': {1: {'texte': texte, 'syl': 'single'}}
            if texte else {}, 'po': False, 'mesure': 1 + t // 4, 'passage': 1}


def portee(nom, cle, notes):
    return {'nom': nom, 'cle': cle, 'armure': 0, 'notes': notes, 'silences': [], 'instrument': ''}


def chant():
    return portee('Soprano', 'G', [note(t, p, 'la') for t, p in enumerate(GAMME)])


def doublure(part, decalage=0):
    """Portée sans paroles dont `part` des 10 notes sonnent avec le chant (à `decalage` demi-tons près)."""
    n = round(10 * part)
    return [note(t, p + decalage) if t < n else note(t, p + 1) for t, p in enumerate(GAMME)]


def test_doublure_a_80_pourcent_ecartee():
    portees = [chant(), portee('', 'G', doublure(0.8)), portee('', 'F', [note(t, 48) for t in range(10)])]
    # la main gauche (clé de fa juste en dessous, sans paroles) part avec la main droite
    assert lignes._accompagnement(portees) == {1, 2}


def test_doublure_a_l_octave_ecartee():
    assert lignes._accompagnement([chant(), portee('', 'G', doublure(1.0, -12))]) == {1}


def test_voix_sans_paroles_a_70_pourcent_gardee():
    # une vraie voix sans paroles partage au plus 71 % de ses notes avec les autres (base de la chorale)
    assert lignes._accompagnement([chant(), portee('Alto', 'G', doublure(0.7))]) == set()


def test_structure_auto_ne_chante_pas_la_doublure():
    part = {'portees': [chant(), portee('', 'G', doublure(0.9)), portee('', 'F', [note(t, 48) for t in range(10)])],
            'mesures': [{'n': 1, 'debut': F(0), 'duree': F(4)}]}
    s = lignes.structure_auto(part)
    assert [x['chante'] for x in s] == [True, False, False]


def test_recitation_partagee_en_une_note_par_syllabe():
    # une note de récitation de 3 temps portant trois syllabes : trois notes d'un temps, chacune sa syllabe
    e = {'t': F(4), 'dur': F(3), 'pitch': 67, 'po': False, 'mesure': 2, 'texte': 'Do', 'syl': 'begin',
         'suite': [('mi', 'middle'), ('nus', 'end')]}
    out = lignes._recitations([e, {'t': F(7), 'dur': F(1), 'pitch': 72, 'texte': 'De', 'syl': 'single'}])
    assert [(x['t'], x['dur'], x['pitch'], x.get('texte'), x.get('syl')) for x in out] == [
        (F(4), F(1), 67, 'Do', 'begin'), (F(5), F(1), 67, 'mi', 'middle'), (F(6), F(1), 67, 'nus', 'end'),
        (F(7), F(1), 72, 'De', 'single')]
    assert all('suite' not in x for x in out)


def test_noms_de_pupitre_uniques():
    """Une portée « Soprano » (déchant) au-dessus d'une portée « S/A » : les deux pupitres soprano n'ont pas les
    mêmes lignes (rangées par nom, l'une écraserait l'autre)."""
    deschant = portee('Soprano', 'G', [note(t, p + 12, 'la') for t, p in enumerate(GAMME)])
    sa = portee('S/A', 'G', [note(t, p, 'la') for t, p in enumerate(GAMME)])
    tb = portee('T/B', 'F', [note(t, p - 12, 'la') for t, p in enumerate(GAMME)])
    st = lignes.structure_auto({'portees': [deschant, sa, tb]})
    noms = [n for s in st if s['chante'] for n in lignes.lignes_de(s)]
    assert len(noms) == len(set(noms))
    assert [p['nom'] for p in st[1]['pupitres']] == ['Soprano (2)', 'Alto']


# --- chantier L : notes répétées sans syllabe -------------------------------------------------------------------

def _ligne(notes, silences=()):
    p = portee('Soprano', 'G', notes)
    p['silences'] = list(silences)
    return lignes.construit(p, 1)[0]


def test_note_repetee_sans_syllabe_rechantee():
    # « si si si » (trois noires, une syllabe sur la première) : trois attaques, pas une blanche pointée
    evts = _ligne([note(0, 71, 'A'), note(1, 71), note(2, 71), note(3, 69, 'ni')])
    assert [(e['t'], e['dur'], e['pitch'], e.get('texte')) for e in evts] == [
        (F(0), F(1), 71, 'A'), (F(1), F(1), 71, None), (F(2), F(1), 71, None), (F(3), F(1), 69, 'ni')]


def test_note_liee_tenue():
    # liaison de prolongation lue (clé « liee » sur la note d'arrivée) : une seule note
    n2 = dict(note(1, 71), liee=True)
    evts = _ligne([note(0, 71, 'A'), n2, note(2, 69, 'ni')])
    assert [(e['t'], e['dur'], e['pitch']) for e in evts] == [(F(0), F(2), 71), (F(2), F(1), 69)]


def test_note_coupee_par_une_autre_voix_reste_une():
    # blanche de la voix 1 pendant deux noires de la voix 2 : la tranche est coupée, la blanche reste une note
    blanche = dict(note(0, 72, 'A'), dur=F(2))
    v2 = [dict(note(0, 64, 'A'), voix='2'), dict(note(1, 62, 'ni'), voix='2')]
    p = portee('Soprano', 'G', [blanche] + v2)
    haut, bas = lignes.construit(p, 2)
    assert [(e['t'], e['dur'], e['pitch']) for e in haut] == [(F(0), F(2), 72)]
    assert [(e['t'], e['pitch']) for e in bas] == [(F(0), 64), (F(1), 62)]


# --- double chœur réuni (lignes._tutti) --------------------------------------------------------------------------
# Une pièce de 8 mesures de 4 temps, 4 systèmes de 2 mesures. Les portées d'un chœur sont dessinées sur les systèmes
# donnés ; ailleurs elles n'ont rien.

def mesures_8():
    return [{'n': k + 1, 'orig': k, 'num': str(k + 1), 'passage': 1, 'debut': F(4 * k), 'duree': F(4), 'sys': k // 2}
            for k in range(8)]


def voix(nom, cle, hauteur, systemes, paroles=True):
    notes = [dict(note(t, hauteur, 'la' if paroles else None)) for s in systemes for t in range(8 * s, 8 * s + 8)]
    return portee(nom, cle, notes)


def chœurs(chœur2=(0,), cles2=('G', 'F')):
    return {'mesures': mesures_8(),
            'portees': [voix('Portée 1', 'G', 72, range(4)), voix('Portée 2', 'F', 48, range(4), paroles=False),
                        voix('Portée 3', cles2[0], 71, chœur2), voix('Portée 4', cles2[1], 47, chœur2, paroles=False)]}


def test_double_choeur_reuni_chante_avec_l_autre():
    # le 2e chœur dialogue au premier système puis n'est plus dessiné : il chante avec le 1er dès le système 2
    part = chœurs()
    s = lignes.structure_auto(part)
    assert [x.get('tutti') for x in s] == [None, None, [0, 3], [1, 3]]
    L = lignes.toutes(part, s)
    l3 = L['Portée 3']['evts']
    assert [e['pitch'] for e in l3 if e['pitch']] == [71] * 8 + [72] * 24
    assert sum(1 for e in l3 if e.get('texte')) == 32
    # la portée du bas du 2e chœur, sans paroles, prend celles du chœur réuni
    assert sum(1 for e in L['Portée 4']['evts'] if e.get('texte')) == 32


def test_choeur_qui_revient_ne_double_pas():
    # le 2e chœur se tait aux systèmes 2 et 3 mais revient au dernier : il se tait vraiment
    assert lignes._tutti(chœurs(chœur2=(0, 3)), [0, 1, 2, 3]) == {}


def test_choeur_qui_se_tait_un_seul_systeme_ne_double_pas():
    # un seul système de la fin sans le 2e chœur : fin du 1er chœur seul, pas une réunion
    assert lignes._tutti(chœurs(chœur2=(0, 1, 2)), [0, 1, 2, 3]) == {}


def test_choeur_de_cles_differentes_ne_double_pas():
    # quatre portées ouvertes (sol, fa, sol, sol octaviée...) : les deux qui se taisent ne sont pas un autre chœur
    assert lignes._tutti(chœurs(cles2=('G', 'G8')), [0, 1, 2, 3]) == {}


def test_deux_portees_dont_une_se_tait_ne_doublent_pas():
    # deux portées de même clé (sol, sol octaviée lue comme sol) : celle qui se tait en fin de pièce n'est pas un
    # second chœur (« Jésus mon roi » lu par homr 617)
    part = chœurs()
    part['portees'] = [part['portees'][0], part['portees'][2]]
    assert lignes._tutti(part, [0, 1]) == {}


def test_soliste_qui_s_arrete_ne_double_pas():
    part = chœurs()
    part['portees'] = part['portees'][:3]  # une seule portée qui se tait face à deux qui continuent
    assert lignes._tutti(part, [0, 1, 2]) == {}
