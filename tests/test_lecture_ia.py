"""Lecture de page entière par Claude (chantier S) : forme compacte, conversion en MusicXML, rangement des portées
en parties, et chemin de l'appli (tout ou rien), sans aucun appel à Claude (réponses écrites à la main)."""
import pytest

from moteur import lecture, lecture_ia as L


def _rep(systemes):
    return {'titre': 'Essai', 'tempo': '', 'indications': [], 'systemes': systemes}


def _portee(nom, cle, *mesures, armure=0, chiffrage='3/4'):
    return {'nom': nom, 'cle': cle, 'mesures': [{'chiffrage': chiffrage if i == 0 else '', 'armure': armure,
                                                 'voix': list(v)} for i, v in enumerate(mesures)]}


def _lit(rep, tmp_path, reelles=False):
    f = tmp_path / 'ia.musicxml'
    L.ecrit_musicxml(rep, f, reelles=reelles)
    return lecture.lire_musicxml(f, 'omr', reprises=False)


def _notes(p):
    return [(n['pitch'], str(n['dur']), n['voix'], {k: v['texte'] for k, v in (n.get('paroles') or {}).items()})
            for n in sorted(p['notes'], key=lambda n: (n['t'], n['voix'], n['pitch']))]


def test_jeton():
    assert L.lit_jeton('C4+E4:1~[Glo-|Ky-]') == (1, [60, 64], True, ['Glo-', 'Ky-'])
    assert L.lit_jeton('R:1/3') == (pytest.approx(1 / 3), [], False, None)
    assert L.lit_jeton('Bb3:1.5[|a_e]')[3] == [None, 'a e']
    with pytest.raises(ValueError):
        L.lit_jeton('C4')


def test_notes_accords_triolets_paroles(tmp_path):
    M = _lit(_rep([{'portees': [_portee('Soprano', 'G', ['F4:1[Glo-|Ky-] G4:1[ri-] Bb4:1[a]'],
                                        ['C5:1/3 D5:1/3 C5:1/3 A4+C5:2'], armure=-1)]}]), tmp_path)
    assert [m['ts'] for m in M['mesures']] == [[3, 4], [3, 4]]
    assert _notes(M['portees'][0])[:3] == [(65, '1', '1', {1: 'Glo', 2: 'Ky'}), (67, '1', '1', {1: 'ri'}),
                                           (70, '1', '1', {1: 'a'})]
    assert [d for _, d, _, _ in _notes(M['portees'][0])[3:]] == ['1/3', '1/3', '1/3', '2', '2']


def test_syllabique_d_une_mesure_a_l_autre(tmp_path):
    f = tmp_path / 'ia.musicxml'
    L.ecrit_musicxml(_rep([{'portees': [_portee('S', 'G', ['C4:3[Al-]'], ['D4:3[le-]'], ['E4:3[luia]'])]}]), f)
    texte = f.read_text(encoding='utf-8')
    assert [x.split('</syllabic>')[0] for x in texte.split('<syllabic>')[1:]] == ['begin', 'middle', 'end']


def test_cle_de_sol_octaviee_et_liaison(tmp_path):
    rep = _rep([{'portees': [_portee('Ténor', 'G8', ['C5:2~ C5:1'], ['C5:3'])]}])
    M = _lit(rep, tmp_path)
    # lue en clé de sol, sonne une octave plus bas ; la note liée ne fait qu'une
    assert [(p, d) for p, d, _, _ in _notes(M['portees'][0])] == [(60, '3'), (60, '3')]
    # hauteurs déjà réelles (lecture corrigée) : pas de transposition
    assert _notes(_lit(rep, tmp_path, reelles=True)['portees'][0])[0][0] == 72


def test_portees_rangees_par_nom():
    p = lambda *noms: {'portees': [{'nom': n} for n in noms]}  # noqa: E731
    assert L.parties([p('S A', 'T B'), p('S A', 'T B'), p('Contre-chant'), p('Contre-chant')]) == \
        (['S A', 'T B', 'Contre-chant'], [[0, 1], [0, 1], [2], [2]])
    # noms abrégés au système suivant : même nombre de portées, même ordre
    assert L.parties([p('Soprano', 'Alto', 'Ténor', 'Basse'), p('S.', 'A.', 'T.', 'B.')])[1] == [[0, 1, 2, 3]] * 2


def test_partie_absente_d_un_systeme_se_tait(tmp_path):
    M = _lit(_rep([{'portees': [_portee('S A', 'G', ['C5:3']), _portee('T B', 'F', ['C3:3'])]},
                   {'portees': [_portee('Contre-chant', 'G', ['E5:3'], chiffrage='')]}]), tmp_path)
    assert [len(p['notes']) for p in M['portees']] == [1, 1, 1]
    assert M['portees'][2]['notes'][0]['mesure'] == 2


def test_compacte_page_aller_retour(tmp_path):
    rep = _rep([{'portees': [_portee('Soprano', 'G', ['F4:1[Glo-] G4:1[ri-] A4:1[a]', 'D4:2 R:1'])]}])
    M = _lit(rep, tmp_path)
    c = L.compacte_page(M)
    assert c['systemes'][0]['portees'][0]['mesures'][0]['voix'][0] == 'F4:1[Glo-]  G4:1[ri-]  A4:1[a]'
    retour = _rep([{'portees': [dict(q, cle='G', mesures=[dict(m, armure=0) for m in q['mesures']])
                                for q in s['portees']]} for s in c['systemes']])
    assert _notes(_lit(retour, tmp_path, reelles=True)['portees'][0]) == _notes(M['portees'][0])


def _page(tmp_path):
    lu = tmp_path / 'lu.musicxml'
    L.ecrit_musicxml(_rep([{'portees': [_portee('Soprano', 'G', ['C4:1[la] D4:1[vie] E4:1[est]'], ['F4:3[belle]'])]}]),
                     lu, reelles=True)
    return lu


def test_appli_garde_la_correction(tmp_path):
    lu = _page(tmp_path)

    def appel(png, modele=None, lecture=None):  # corrige le mi en mi bémol
        rep = _rep([{'portees': [_portee('Soprano', 'G', ['C4:1[la] D4:1[vie] Eb4:1[est]'], ['F4:3[belle]'])]}])
        return rep, {'secondes': 1}

    xml, j = L.relit_fichier(lu, tmp_path, [1], tmp_path / 'ia', appel=appel)
    assert j['retenue'] and xml is not None
    assert [n['pitch'] for n in lecture.lire_musicxml(xml, 'omr', reprises=False)['portees'][0]['notes']] == \
        [60, 62, 63, 65]


@pytest.mark.parametrize('reponse', [None, _rep([{'portees': [_portee('Soprano', 'G', ['R:3'], ['F4:3'])]}])])
def test_appli_garde_le_moteur_si_echec_ou_perte(tmp_path, reponse):
    """Pas de réponse (quota épuisé, délai) ou réponse qui perd trop de notes : la lecture du moteur reste."""
    xml, j = L.relit_fichier(_page(tmp_path), tmp_path, [1], tmp_path / 'ia',
                             appel=lambda png, modele=None, lecture=None: (reponse, {}))
    assert xml is None and not j['retenue']


def test_option_desactivee_par_defaut(monkeypatch):
    monkeypatch.delenv('CHORUS_LECTURE_IA', raising=False)
    assert not L.active()


def test_appli_pages_rangees_par_nom(tmp_path):
    """Deux pages ; la seconde ajoute une portée de soliste au-dessus : chaque pupitre garde sa partie."""
    lu = tmp_path / 'lu.musicxml'
    L.ecrit_musicxml(_rep([{'portees': [_portee('Soprano', 'G', ['C5:3']), _portee('Basse', 'F', ['C3:3'])]},
                           {'portees': [_portee('Soprano', 'G', ['D5:3']), _portee('Basse', 'F', ['D3:3'])],
                            'nouvelle_page': True}]), lu, reelles=True)
    pages = {1: _rep([{'portees': [_portee('Soprano', 'G', ['C5:3']), _portee('Basse', 'F', ['C3:3'])]}]),
             2: _rep([{'portees': [_portee('Soliste', 'G', ['G5:3']), _portee('Soprano', 'G', ['D5:3']),
                                   _portee('Basse', 'F', ['D3:3'])]}])}
    xml, j = L.relit_fichier(lu, tmp_path, [1, 2], tmp_path / 'ia',
                             appel=lambda png, modele=None, lecture=None: (pages[int(png.stem[4:])], {}))
    assert j['retenue']
    M = lecture.lire_musicxml(xml, 'omr', reprises=False)
    assert {p['nom']: [n['pitch'] for n in p['notes']] for p in M['portees']} == \
        {'Soprano': [72, 74], 'Basse': [48, 50], 'Soliste': [79]}


# --- lecture mixte (chantier U) : notes du moteur, paroles et structure de Claude ----------------------------------

def _mixte(tmp_path, homr_m1, claude_m1=('C4:1[la] D4:1[vie] Eb4:1[est]',)):
    """Moteur (fusion = Audiveris) : do ré mi | fa sur la3 (deux voix) ; homr lit la mesure 1 comme homr_m1 et la
    mesure 2 sans le la3 (une voix sur deux) ; Claude corrige le mi en mi bémol et donne les paroles."""
    moteur = _rep([{'portees': [_portee('Voice', 'G', ['C4:1[lo] D4:1[vio] E4:1[es]'], ['F4:3[bel]', 'A3:3'])]}])
    L.ecrit_musicxml(moteur, tmp_path / 'fusion.musicxml', reelles=True)
    L.ecrit_musicxml(moteur, tmp_path / 'lu.musicxml', reelles=True)
    L.ecrit_musicxml(_rep([{'portees': [_portee('Voice', 'G', [homr_m1], ['F4:3'])]}]), tmp_path / 'page001.musicxml',
                     reelles=True)
    claude = _rep([{'portees': [_portee('Soprano', 'G', list(claude_m1), ['F4:3[belle]'])]}])
    xml, j = L.relit_fichier(tmp_path / 'fusion.musicxml', tmp_path, [1], tmp_path / 'mixte', mixte=True,
                             appel=lambda png, modele=None, lecture=None: (claude, {}))
    assert j['retenue'] and j['mode'] == 'mixte'
    M = lecture.lire_musicxml(xml, 'omr', reprises=False)
    return M, j


def test_mixte_notes_du_moteur_paroles_de_claude(tmp_path):
    """Lecteurs d'accord (homr lit moins de notes, ce n'est pas un désaccord) : les notes restent celles du moteur
    (mi, et le la3 de la seconde voix que Claude a perdu), les paroles et le nom de la portée sont ceux de Claude."""
    M, j = _mixte(tmp_path, 'C4:1 D4:1 E4:1')
    assert j['pages'][0]['mixte']['mesures'] == {'moteur': 2, 'douteuses': 0, 'autre_rythme': 0, 'sans_partenaire': 0}
    assert M['portees'][0]['nom'] == 'Soprano'
    assert [(p, t) for p, _, _, t in _notes(M['portees'][0])] == \
        [(60, {1: 'la'}), (62, {1: 'vie'}), (64, {1: 'est'}), (65, {1: 'belle'}), (57, {})]


def test_mixte_mesure_douteuse_garde_claude(tmp_path):
    """homr lit un mi bémol que le moteur n'a pas : la mesure 1 est douteuse, Claude y garde ses notes."""
    M, j = _mixte(tmp_path, 'C4:1 D4:1 Eb4:1')
    assert j['pages'][0]['mixte']['mesures']['douteuses'] == 1
    assert [p for p, _, _, _ in _notes(M['portees'][0])] == [60, 62, 63, 65, 57]


def test_mixte_rythme_different_garde_claude(tmp_path):
    """Une syllabe de Claude tombe là où le moteur n'attaque pas : la mesure de Claude reste entière."""
    M, j = _mixte(tmp_path, 'C4:1 D4:1 E4:1', claude_m1=('C4:1.5[la] D4:0.5[vie] E4:1[est]',))
    assert j['pages'][0]['mixte']['mesures']['autre_rythme'] == 1
    assert [(p, d) for p, d, _, _ in _notes(M['portees'][0])][:2] == [(60, '3/2'), (62, '1/2')]
    assert L.mesure_mixte([[(1, [60], False, ['a']), (2, [62], False, ['b'])]],
                          [[(2, [60], False, None), (1, [62], False, None)]]) is None
    # autre durée de mesure
    assert L.mesure_mixte([[(2, [60], False, ['a'])]], [[(3, [60], False, None)]]) is None


def test_mixte_note_liee_par_dessus_la_barre(tmp_path):
    """Une note du moteur liée par-dessus la barre est coupée et liée ; sa suite n'est pas une attaque."""
    f = tmp_path / 'm.musicxml'
    L.ecrit_musicxml(_rep([{'portees': [_portee('S', 'G', ['C4:2 D4:1~'], ['D4:1 E4:2'])]}]), f, reelles=True)
    M = lecture.lire_musicxml(f, 'omr', reprises=False)
    ms = L._mesures(M)
    assert L.voix_moteur(M, 0, ms[0]) == ([[(2, [60], False, None), (1, [62], True, None)]], set())
    v2, suites = L.voix_moteur(M, 0, ms[1])
    assert v2 == [[(1, [62], False, None), (2, [64], False, None)]] and suites == {0}
    assert L._attaques(v2[0], True) == [(1, 1)]
    assert L.mesure_mixte([[(1, [62], False, None), (2, [64], False, ['mo'])]], v2, suites)[0][1][3] == ['mo']


def test_mixte_mesures_appariees_par_contenu():
    """Claude lit une mesure de plus que le moteur : les autres vont avec leurs pareilles, celle-là reste à Claude."""
    from collections import Counter
    assert L.aligne_mesures([Counter([60]), Counter([62]), Counter([64])], [Counter([60]), Counter([64])]) == \
        [0, None, 1]
    assert L.aligne_mesures([Counter([60]), Counter([62])], [Counter([67]), Counter([62])]) == [0, 1]


def test_mode_mixte(monkeypatch):
    monkeypatch.setenv('CHORUS_LECTURE_IA', 'mixte')
    assert L.mode() == 'mixte'
    monkeypatch.setenv('CHORUS_LECTURE_IA', '1')
    assert L.mode() == 'corrige'


def test_mixte_reprises_du_moteur(tmp_path):
    """Le format de Claude n'a pas de reprises : celles du moteur sont reportées sur les mesures appariées, et le
    second couplet est chanté (reprise développée à la lecture)."""
    moteur = _rep([{'portees': [_portee('Voice', 'G', ['C4:3[a]'], ['D4:3[b]'])]}])
    L.ecrit_musicxml(moteur, tmp_path / 'fusion.musicxml', reelles=True)
    texte = (tmp_path / 'fusion.musicxml').read_text(encoding='utf-8')
    reprise = '<barline location="right"><bar-style>light-heavy</bar-style><repeat direction="backward" /></barline>'
    i = texte.index('</measure>', texte.index('<measure number="2"'))
    (tmp_path / 'fusion.musicxml').write_text(texte[:i] + reprise + texte[i:], encoding='utf-8')
    claude = _rep([{'portees': [_portee('Soprano', 'G', ['C4:3[Ky-|Chris-]'], ['D4:3[rie|te]'])]}])
    xml, j = L.relit_fichier(tmp_path / 'fusion.musicxml', tmp_path, [1], tmp_path / 'mixte', mixte=True,
                             appel=lambda png, modele=None, lecture=None: (claude, {}))
    assert 'repeat direction="backward"' in xml.read_text(encoding='utf-8')
    M = lecture.lire_musicxml(xml, 'omr')
    assert M['reprises'] and len(M['mesures']) == 4
