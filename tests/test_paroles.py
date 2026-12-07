"""Prononciation (`paroles.py`) : quelques mots par langue avec les phonèmes attendus, la répartition sur les
syllabes et le passage aux phonèmes de la voix. Les mots retenus suivent une règle nette (latin d'église, anglais du
dictionnaire CMU, espeak-ng pour les autres langues) ; aucune voix DiffSinger n'est nécessaire."""
import pytest

from moteur import paroles as P


def api(phones):
    return ''.join(phones)


# --- latin : quatre prononciations ------------------------------------------------------------------
@pytest.mark.parametrize('mot,romain,allemand,francais,restitue', [
    ('Agnus', 'aɲus', 'aɡnus', 'aɲys', 'aɡnus'),           # gn
    ('caeli', 'tʃeli', 'tsɛli', 'seli', 'kaɪ̯li'),         # c devant ae ; ae
    ('excelsis', 'ekʃelsis', 'ɛkstsɛlsis', 'eksselsis', 'ekskelsis'),   # xc devant e
    ('gratias', 'ɡratsias', 'ɡratsias', 'ɡrasias', 'ɡratias'),         # ti + voyelle
    ('genitum', 'dʒenitum', 'ɡɛnitum', 'ʒenitɔm', 'ɡenitum'),          # g devant e ; um final
    ('qui', 'kwi', 'kvi', 'kwi', 'kwi'),                                # qu
    ('Iesu', 'jesu', 'jɛsu', 'jesy', 'jesu'),                            # i initial devant voyelle
    ('Christe', 'kriste', 'kristɛ', 'kriste', 'kriste'),                # ch
    ('mihi', 'miki', 'mii', 'mii', 'mii'),                              # mihi romain
])
def test_latin(mot, romain, allemand, francais, restitue):
    assert [api(P.latin(mot, s)) for s in ('romain', 'allemand', 'francais', 'restitue')] == \
        [romain, allemand, francais, restitue]


# --- anglais (CMU) ---------------------------------------------------------------------------------
@pytest.mark.parametrize('mot,us', [('the', 'ðə'), ('love', 'lʌv'), ('praise', 'pɹeɪz'), ('glory', 'ɡlɔɹi'),
                                    ("heav'n", 'hɛvən')])   # forme poétique : heav'n = heaven
def test_anglais(mot, us):
    assert api(P.anglais(mot, 'us')) == us


def test_anglais_britannique_sans_r_final():
    assert api(P.anglais('heart', 'gb')) == 'hɑt'


# --- espeak-ng : français, allemand, italien, espagnol -------------------------------------------------
@pytest.mark.parametrize('langue,mot,attendu', [
    ('fr', 'gloire', 'ɡlwar'), ('fr', 'Dieu', 'djø'), ('fr', 'chantons', 'ʃɑ̃tɔ̃'), ('fr', 'Marie', 'mari'),
    ('de', 'Gott', 'ɡɔt'), ('de', 'Licht', 'lɪçt'),
    ('it', 'cielo', 'tʃɛlo'), ('it', 'amore', 'amore'),
    ('es', 'señor', 'seɲoɾ'),
])
def test_espeak(langue, mot, attendu):
    # français : r roulé par défaut (chant), comme les autres voix de la chorale
    assert api(P.Prononciation({'langues': [langue]}).api_mot(mot, langue)) == attendu


def test_francais_r_du_parle_sur_demande():
    assert api(P.Prononciation({'langues': ['fr'], 'r_roule': False}).api_mot('gloire', 'fr')) == 'ɡlwaʁ'


# --- répartition sur les syllabes et phonèmes de la voix --------------------------------------------
def test_e_muet_final_chante_en_francais():
    # « gloi-re » : deux syllabes écrites, une voyelle entendue ; le e muet est chanté
    assert P.repartit(['ɡ', 'l', 'w', 'a', 'r'], ['gloi', 're'], 'fr') == [(['ɡ', 'l', 'w', 'a'], 3), (['r', 'ə'], 1)]


def test_consonne_entre_voyelles_va_a_la_syllabe_suivante():
    assert P.repartit(list('ɡlɔria'), ['glo', 'ri', 'a'], 'la') == [(['ɡ', 'l', 'ɔ'], 2), (['r', 'i'], 1), (['a'], 0)]


def test_ligne_latine_vers_la_voix():
    # latin romain chanté avec les sons de l'italien ; une phrase par silence
    evts = [{'pitch': 60, 'texte': 'Glo', 'syl': 'begin'}, {'pitch': 62, 'texte': 'ri', 'syl': 'middle'},
            {'pitch': 64, 'texte': 'a', 'syl': 'end'}, {'pitch': None},
            {'pitch': 60, 'texte': 'De', 'syl': 'begin'}, {'pitch': 60, 'texte': 'o', 'syl': 'end'}]
    out, rapport = P.Prononciation({'langues': ['la']}).ligne(evts)
    assert {i: (toks, n) for i, (toks, n, _v) in out.items()} == {
        0: (['it/g', 'it/l', 'it/oo'], 2), 1: (['it/r', 'it/i'], 1), 2: (['it/a'], 0),
        4: (['it/d', 'it/ee'], 1), 5: (['it/oo'], 0)}
    assert [r['mot'] for r in rapport] == ['Glo-ri-a', 'De-o']


def test_ligne_francaise_vers_la_voix():
    evts = [{'pitch': 60, 'texte': 'gloi', 'syl': 'begin'}, {'pitch': 62, 'texte': 're', 'syl': 'end'},
            {'pitch': 64, 'texte': 'à', 'syl': 'single'}, {'pitch': 64, 'texte': 'Dieu', 'syl': 'single'}]
    out, _ = P.Prononciation({'langues': ['fr']}).ligne(evts)
    assert {i: (toks, n) for i, (toks, n, _v) in out.items()} == {
        0: (['fr/g', 'fr/l', 'fr/w', 'fr/ah'], 3), 1: (['fr/r', 'fr/ee'], 1), 2: (['fr/ah'], 0),
        3: (['fr/d', 'fr/y', 'fr/oe'], 2)}


@pytest.mark.parametrize('table,ph,attendu', [
    ('en', 'θ', ['en/th']), ('fr', 'ɑ̃', ['fr/en']), ('it', 'ɑ̃', ['it/a', 'it/n']),   # nasale absente : repli
    ('de', 'ç', ['de/ch']), ('es', 'θ', ['es/T']), ('it', 'iː', ['it/i'])])          # longueur ignorée
def test_vers_voix_et_replis(table, ph, attendu):
    assert P.vers_voix(ph, table) == attendu


def test_nettoie_syllabe():
    assert P.nettoie_syllabe(' Glo-  ') == 'glo'
    assert P.nettoie_syllabe('ﬁ-dè-les,') == 'fi-dè-les'


@pytest.mark.branche
def test_langues_evidentes():
    """Dépend de la reconnaissance de langue que le chantier 03 retouche (départage français / latin) ; des phrases
    sans ambiguïté doivent rester reconnues avant et après."""
    assert P.devine_langues([['gloria', 'in', 'excelsis', 'deo'], ['the', 'lord', 'is', 'my', 'shepherd'],
                             ['le', 'seigneur', 'est', 'mon', 'berger']]) == ['la', 'en', 'fr']
