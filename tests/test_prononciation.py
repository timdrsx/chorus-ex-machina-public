"""Pièges de prononciation des paroles (chantier A) : ce que paroles.py demande de chanter, syllabe par syllabe, pour
des cas où un mot transcrit seul se trompe (liaisons, homographes, enchaînements), où la répartition sur les syllabes
échoue (« par bouts de mots »), et où le trait d'union d'un mot a été perdu à la lecture. Résultat noté en API, une
syllabe par note, « | » entre les syllabes d'un mot et une espace entre les mots (le r est roulé, réglage par défaut).
"""
import pytest

from moteur import paroles as P


def evts(texte):
    """« les a-mis / de Dieu » -> évènements de ligne : traits d'union = syllabes d'un mot, « / » = silence."""
    out = []
    for w in texte.split():
        if w == '/':
            out.append({'pitch': None})
            continue
        ss = w.split('-')
        for j, x in enumerate(ss):
            syl = 'single' if len(ss) == 1 else 'begin' if j == 0 else 'end' if j == len(ss) - 1 else 'middle'
            out.append({'pitch': 60, 'texte': x, 'syl': syl})
    return out


def chante(texte, langue='fr', **reglages):
    _, rapport = P.Prononciation(dict({'langues': [langue]}, **reglages)).ligne(evts(texte))
    return ' '.join(r['api'] for r in rapport)


# --- français : la phrase entière décide (liaisons, homographes), consonnes enchaînées -------------------------
@pytest.mark.parametrize('texte,attendu', [
    ('les a-mis', 'le za | mi'),                       # liaison en z, attaque de la syllabe suivante
    ('vous ê-tes', 'vu zɛ | tə'),
    ("c'est un en-fant", 'sɛ tœ̃ nɑ̃ | fɑ̃'),             # liaisons en chaîne
    ('un grand hom-me', 'œ̃ ɡrɑ̃ tɔ | mə'),              # d de liaison prononcé t
    ('quand il vient', 'kɑ̃ til vjɛ̃'),
    ('les hé-ros', 'le e | ro'),                        # h aspiré : ni liaison ni enchaînement
    ('ils cou-vent', 'il ku | və'),                     # homographe : verbe (e muet chanté)
    ('le cou-vent', 'lə ku | vɑ̃'),                      # homographe : nom
    ('il est né', 'i lɛ ne'),                           # enchaînement : l passe sur la voyelle suivante
    ('le Christ est là', 'lə kris tɛ la'),
    ('les fils de Dieu', 'le fis də djø'),              # fils (enfants), pas fil
    ('le Christ / est là', 'lə krist ɛ la'),            # pas d'enchaînement par-dessus un silence
    ('quel hé-ros', 'kɛl e | ro'),                      # ni devant un h écrit
    ('des cieux, il est', 'de sjø i lɛ'),               # ni liaison par-dessus une virgule
])
def test_phrase_francaise(texte, attendu):
    assert chante(texte) == attendu


@pytest.mark.parametrize('texte,attendu', [
    ('gloi-re à Dieu', 'ɡlwa | rə a djø'),             # e muet final chanté, rien à enchaîner
    ('ils chan-tent', 'il ʃɑ̃ | tə'),
    ('ai-me-ra', 'ɛ | mə | ra'),                        # e muet chanté au milieu du mot
    ("l'a-mour", 'la | mur'),                           # élision dans le mot
    ('je suis', 'ʒə sɥi'),
])
def test_e_muets_et_elisions(texte, attendu):
    assert chante(texte) == attendu


def test_sans_la_phrase_chaque_mot_est_transcrit_seul():
    assert chante('les a-mis', phrase=False, enchainement=False) == 'le a | mi'
    assert chante('ils cou-vent', phrase=False) == 'il ku | vɑ̃'


# --- recollage des mots coupés à tort (trait d'union perdu) ------------------------------------------------
def test_mot_coupe_recolle():
    # « Sei gneur » lu en deux syllabes isolées : chanté comme « Sei-gneur », pas « sɛ » + « ɡnœr »
    assert chante('sei gneur') == chante('sei-gneur') == 'sɛ | njœr'


def test_mots_isoles_pas_recolles():
    # deux vrais mots (« de ma ») ne sont jamais recollés, même si un PDF les a écrits « de-ma »
    assert chante('de ma vie') == 'də ma vi'


def test_recollage_seulement_dans_la_phrase():
    # un silence entre deux syllabes : deux phrases, rien à recoller
    assert chante('sei / gneur', recollage=True) == chante('sei / gneur', recollage=False)


def test_coupes_apprises_sans_mots_courants():
    connus = P.syllabations()
    assert 'sei-gneur' in connus and 'jé-sus' in connus and 'a-men' in connus
    assert not {'de-ma', 'je-te', "fait-en-quoi-t'ai"} & connus


# --- répartition par alignement quand les règles échouent --------------------------------------------------
def test_calage_kyrie_latin():
    # trop de voyelles pour les syllabes : alignées sur les syllabes transcrites seules, pas « kir | jel | e | i »
    assert chante('Ky-ri-e-lei-son', 'la') == 'ki | ri | e | lei | sɔn'


@pytest.mark.parametrize('langue,texte,attendu', [
    ('fr', 'ce-lui', 'sə | lɥi'),           # semi-voyelle gardée : pas deux voyelles dans « lui »
    ('fr', 'puis-sant', 'pɥi | sɑ̃'),
    ('la', 'si-len-ti-o', 'si | len | tsi | ɔ'),
])
def test_calage_ne_casse_pas_les_semi_voyelles(langue, texte, attendu):
    assert chante(texte, langue) == attendu


def test_calage_seulement_si_ressemblant():
    # les deux pistes ne se ressemblent pas : chaque syllabe transcrite seule (ancien repli)
    Pr = P.Prononciation({'langues': ['fr']})
    assert Pr.cale(['b', 'a'], ['zor', 'tiks', 'plu'], 'fr') is None


def test_marqueur_de_langue_espeak_pas_chante():
    # espeak-ng lit « in » avec les règles de l'anglais et l'entoure de « (en) … (fr) » : ce ne sont pas des sons
    assert P.espeak_api('in', 'fr') == ('ɪ', 'n')
    assert not any('(' in p for p in P.Prononciation({'langues': ['fr']}).api_mot('gloireà', 'fr'))


@pytest.mark.parametrize('avant', ['amen, o', 'gloire, a', 'saint, i', 'bc, ô'])
def test_espeak_ne_depend_pas_du_texte_precedent(avant):
    # la lettre seule après la dernière virgule se perdait, et ressortait en tête du texte suivant (« o vierge »)
    api = P.espeak_api.__wrapped__  # sans le cache, qui cacherait le défaut
    api('la', 'fr')
    seul = {m: api(m, 'fr') for m in ('vierge', 'le', 'glorieuse vierge marie')}
    assert seul['le'] == ('l', 'ə')
    for m, attendu in seul.items():
        ph = api(avant, 'fr')
        assert P.est_voyelle(ph[-1]) and ph[-1][0] == api(avant[-1], 'fr')[0][0]  # la lettre finale est lue
        api(avant, 'fr')
        assert api(m, 'fr') == attendu
    api(avant, 'fr')
    assert api('ri', 'de') == ('r', 'iː')  # changer de langue ne vidait pas la réserve


# --- latin, anglais : transcription mot à mot inchangée -----------------------------------------------------
@pytest.mark.parametrize('langue,texte,attendu', [
    ('la', 'Glo-ri-a in ex-cel-sis De-o', 'ɡlɔ | ri | a in ek | ʃel | sis de | ɔ'),
    ('la', 'A-gnus De-i', 'a | ɲus de | i'),
    ('en', 'glo-ry to God', 'ɡlɔ | ɹi tu ɡɑd'),
    ('en', "heav'n and earth", 'hɛvn ənd ɝθ'),
])
def test_autres_langues(langue, texte, attendu):
    assert chante(texte, langue) == attendu


# --- l'aligneur ----------------------------------------------------------------------------------------------
def test_projette_consonne_ajoutee_va_au_mot_suivant():
    groupes, cout = P.projette(list('lezami'), [list('le'), list('ami')])
    assert groupes == [list('le'), list('zami')] and cout < P.ECART_MAX


def test_projette_phonemes_perdus():
    groupes, _ = P.projette(list('ilkuv'), [list('il'), ['k', 'u', 'v', 'ɑ̃']])
    assert groupes == [list('il'), list('kuv')]


# --- chantier I : jetons de la voix et sons attendus ---------------------------------------------------------
@pytest.mark.parametrize('jeton,attendu', [
    ('en/ih', 'ɪ'), ('en/eh', 'ɛ'), ('en/uh', 'ʊ'), ('en/aa', 'ɑ'), ('en/ae', 'æ'), ('en/iy', 'i'),
    ('fr/ah', 'a'), ('fr/in', 'ɛ̃'), ('de/r', 'r'),
])
def test_son_canonique_d_un_jeton(jeton, attendu):
    # plusieurs sons API donnent le même jeton (ɪ et ɪə -> en/ih) : le son attendu est le premier de la table, pas
    # une diphtongue (le juge de prononciation coupait en deux le ɪ de « him » et attendait un o pour « God »)
    assert P._api_de(jeton, jeton.split('/')[0]) == attendu


def jetons(texte, langue='fr'):
    out, _ = P.Prononciation({'langues': [langue]}).ligne(evts(texte))
    return [out[i][0] for i in sorted(out)]


def test_u_anglais_chante_avec_le_ou_francais():
    # la voix chante le « uw » anglais (you, to, who) comme une voyelle centrale : il est pris au français
    j = jetons('glo-ry to God', 'en')
    assert j[2] == ['en/t', 'fr/ou'] and j[3] == ['en/g', 'en/aa', 'en/d']


def test_u_latin_chante_avec_le_ou_francais():
    # le u du latin (table italienne) tire vers o dans la voix : il est pris au français
    assert jetons('Do-mi-nus', 'la') == [['it/d', 'it/oo'], ['it/m', 'it/i'], ['it/n', 'fr/ou', 'it/s']]
