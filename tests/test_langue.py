"""Langue des paroles (`langue.py`, chantier B) : une décision pour toute la pièce, partagée par les voix qui
chantent le même texte, lissée (changer de langue coûte, moins cher en fin de phrase), avec un modèle de trigrammes
de lettres appris sur le réglage. Les phrases retenues ont une langue sans doute possible."""
from fractions import Fraction as F

from moteur import langue as ML
from moteur import paroles as P


def ligne(texte, t0=0, pas=1):
    """Évènements d'une voix : mots séparés par des espaces, syllabes par « - », « | » pour un silence."""
    ev, t = [], F(t0)
    for w in texte.split():
        if w == '|':
            ev.append({'t': t, 'dur': F(pas), 'pitch': None})
            t += pas
            continue
        ss = w.split('-')
        for j, s in enumerate(ss):
            syl = 'single' if len(ss) == 1 else ('begin' if j == 0 else 'end' if j == len(ss) - 1 else 'middle')
            ev.append({'t': t, 'dur': F(pas), 'pitch': 60, 'texte': s, 'syl': syl})
            t += pas
    return ev


def langues_mots(evts, par):
    """[(mot, langue)] d'une ligne."""
    return [(m['mot'], par[m['idx'][0]]) for m in ML.mots_ligne(evts)]


FR_LA = ('Nous chan-tons pour toi Sei-gneur, nous te bé-nis-sons. Mi-se-ri-cor-di-as Do-mi-ni in ae-ter-num '
         'can-ta-bo. Que ta lu-miè-re bril-le dans nos cœurs.')


def test_phrase_latine_dans_un_chant_francais():
    """Une phrase latine nette au milieu d'un chant français est chantée en latin, le reste en français."""
    L = {'S': ligne(FR_LA)}
    par = ML.langues_lignes(L, {'langues': ['fr']})['S']
    lm = dict(langues_mots(L['S'], par))
    assert all(lm[w] == 'la' for w in ('misericordias', 'domini', 'aeternum', 'cantabo'))
    assert all(lm[w] == 'fr' for w in ('chantons', 'seigneur', 'bénissons', 'lumière', 'brille', 'cœurs'))


def test_voix_du_meme_texte_meme_langue():
    """Un mot chanté au même instant avec le même texte par deux voix reçoit la même langue : l'alto qui ne chante
    que « me » (latin, s'il était seul) reste en français avec le soprano."""
    sop = ligne('Sei-gneur tu me gui-des sur ton che-min')
    k = next(i for i, e in enumerate(sop) if e.get('texte') == 'me')
    alt = [{'t': F(0), 'dur': sop[k]['t'], 'pitch': None}, dict(sop[k])]
    seul = ML.langues_lignes({'A': alt}, {'langues': ['fr', 'la']})['A']
    assert seul[1] == 'la'  # la voix seule n'a pas assez d'indices
    par = ML.langues_lignes({'S': sop, 'A': alt}, {'langues': ['fr', 'la']})
    assert par['A'][1] == par['S'][k] == 'fr'


def test_lissage_mot_ambigu_garde_le_contexte():
    """« me » (pronom latin et français) au milieu d'une phrase française reste français."""
    L = {'S': ligne('Sei-gneur tu me con-duis sur les che-mins de la vie')}
    par = ML.langues_lignes(L, {'langues': ['fr', 'la']})['S']
    assert set(par.values()) == {'fr'}


def test_mots_neutres():
    for w in ('alleluia', 'Alléluia', 'luia', 'leluia', 'Halleluja', 'amen', 'Hosanna', 'Kyrie', 'eleison'):
        assert ML.neutre(w), w
    for w in ('alla', 'la', 'alle', 'lumière', 'aller'):
        assert not ML.neutre(w), w
    # un alléluia ne fait pas sortir un chant latin de sa langue
    L = {'S': ligne('Lau-da-te Do-mi-num om-nes gen-tes al-le-lu-ia al-le-lu-ia lau-da-te e-um')}
    assert set(ML.langues_lignes(L, {'langues': ['la', 'fr']})['S'].values()) == {'la'}


def test_devine_sur_le_texte_entier():
    assert ML.devine({'S': ligne(FR_LA)})[0] == 'fr'
    assert ML.devine({'S': ligne('The Lord is my shep-herd, I shall not want. He ma-keth me to lie down')}) == ['en']
    assert ML.devine({'S': ligne('Ich ru-fe zu dir, Herr Je-su Christ, ich bitt, er-hör mein Kla-gen')}) == ['de']
    assert ML.devine({'S': ligne('Lu-ci ca-re, lu-ci bel-le, voi mi fa-te mo-rir per-ché')})[0] == 'it'


def test_modele_de_trigrammes_livre():
    """Le modèle livré connaît les six langues apprises et les distingue sur des mots qu'aucune liste à la main
    ne contient."""
    mod = ML.charge_modele()
    assert set(mod['langues']) >= {'fr', 'la', 'en', 'de', 'it', 'es'}
    for mot, L in (('tendresse', 'fr'), ('peccatorum', 'la'), ('kindness', 'en'), ('herrlichkeit', 'de'),
                   ('cuore', 'it'), ('corazones', 'es')):
        lv = {k: ML.log_vrais(mot, k) for k in mod['langues']}
        assert max(lv, key=lv.get) == L, (mot, lv)


def test_ligne_suit_la_decision_commune():
    """Prononciation.ligne prend la langue notée dans les évènements par langue.annote (projet.lignes) ; sans
    elle, la ligne seule est décidée de la même façon."""
    evts = ligne('Glo-ri-a in ex-cel-sis De-o')
    seul = {r['mot']: r['langue'] for r in P.Prononciation({'langues': ['la', 'fr']}).ligne(evts)[1]}
    assert set(seul.values()) == {'la'}
    note = [dict(e, langue='fr') if e.get('texte') else e for e in evts]
    force = {r['mot']: r['langue'] for r in P.Prononciation({'langues': ['la', 'fr']}).ligne(note)[1]}
    assert set(force.values()) == {'fr'}
    lignes = ML.annote({'S': {'evts': [dict(e) for e in evts]}}, {'langues': ['la', 'fr']})
    assert {e['langue'] for e in lignes['S']['evts'] if e.get('texte')} == {'la'}


def test_espagnol():
    """L'espagnol (modèle appris sur un livre du domaine public, faute de paroles au réglage) est reconnu."""
    L = {'S': ligne('Na-da te tur-be, na-da te es-pan-te, quien a Dios tie-ne na-da le fal-ta. '
                    'So-lo Dios bas-ta, el se-ñor es mi luz y mi sal-va-ción')}
    assert ML.devine(L)[0] == 'es'


def test_polyphonie_chaque_voix_garde_son_texte():
    """En polyphonie, deux voix chantent des textes différents en même temps : la devise latine du soprano (« Dirige
    nos Domine, sic itur ad astra ») reste latine, même entrelacée dans le temps avec l'anglais de l'alto."""
    S = ligne('Near-er my God to thee, near-er to thee. Di-ri-ge nos Do-mi-ne, sic i-tur ad as-tra.', 0, 2)
    A = ligne('E-ven though it be a cross that rais-eth me, still all my song shall be near-er to thee', 1, 2)
    par = ML.langues_lignes({'S': S, 'A': A}, {'langues': ['en', 'la']})
    lm = {m['mot']: par['S'][m['idx'][0]] for m in ML.mots_ligne(S)}
    assert all(lm[w] == 'la' for w in ('dirige', 'domine', 'itur', 'astra'))
    assert lm['nearer'] == 'en'


def test_alleluia_en_morceaux():
    """« al le lu ia » (traits d'union perdus à la lecture) : les morceaux d'un mot neutre ne votent pas, la pièce
    latine reste latine même si l'italien est aussi une de ses langues."""
    L = {'S': ligne('Dex-te-ra Do-mi-ni fe-cit vir-tu-tem al le lu ia al le lu ia dex-te-ra Do-mi-ni ex-al-ta-vit me')}
    assert set(ML.langues_lignes(L, {'langues': ['la', 'it']})['S'].values()) == {'la'}


def test_passage_sans_vrai_mot_reste_dans_la_piece():
    """Des morceaux de mots mal lus (« spe ra en re in do no ») ne font pas entrer une langue étrangère à la pièce :
    il faut au moins un vrai mot de cette langue."""
    L = {'S': ligne('Bo-num est con-fi-de-re in Do-mi-no spe ra en re in do no mi no bo-num est spe-ra-re in Do-mi-no')}
    assert set(ML.langues_lignes(L, {'langues': ['la']})['S'].values()) == {'la'}


def test_morceaux_ne_font_pas_entrer_une_langue_dans_la_piece():
    """Des morceaux de deux lettres (« spe ra en re in do no ») ne votent pas pour les langues de la pièce : sinon
    l'anglais entrerait dans un chant latin et la règle du vrai mot ne jouerait plus."""
    t = 'Bo-num est con-fi-de-re in Do-mi-no. spe ra en re in do no mi no. spe ra en re in do no mi no. Bo-num est'
    assert ML.devine({'S': ligne(t)}) == ['la']


def test_latin_accentue():
    """Le latin liturgique marque l'accent tonique et écrit œ (« Déus », « cœli », « sanctificétur ») : ce n'est pas
    un indice de français."""
    etats = ['la', 'fr', 'en', 'de', 'it', 'es']
    for w in ('Déus', 'cœli', 'sanctificétur'):
        e = ML.emissions(w, etats)
        assert max(e, key=e.get) == 'la', (w, e)


def test_indications_d_orgue_pas_un_vrai_mot():
    """« Ped. », « Man. » lus comme paroles : trois lettres connues du seul dictionnaire anglais ne suffisent pas à
    faire entrer l'anglais dans un Kyrie latin."""
    L = {'S': ligne('Ky-ri-e e-lei-son ped man ped man Chri-ste e-lei-son man ped')}
    assert set(ML.langues_lignes(L, {'langues': ['la']})['S'].values()) == {'la'}
