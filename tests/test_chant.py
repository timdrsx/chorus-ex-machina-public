"""Synthèse (`chant.py`) sans faire tourner DiffSinger : carte des temps, découpe des phrases aux silences, plan des
phonèmes (consonnes d'attaque avant le temps, voyelle sur la note) et courbe de hauteur (chaque note reste juste).
Un dernier test, très court, fait chanter une vraie voix quand elle est installée (`outil/voix`, hors git)."""
from fractions import Fraction as F

import numpy as np
import pytest

from moteur import chant


def test_carte_des_temps_tempos_et_vitesse():
    c = chant.CarteTemps(8, [{'t': 0, 'qpm': 60}, {'t': 4, 'qpm': 120}])
    assert [c(x) for x in (0, 2, 4, 6, 8)] == [0.0, 2.0, 4.0, 5.0, 6.0]
    assert c.total == 6.0
    v = chant.CarteTemps(4, [{'t': 0, 'qpm': 60}], vitesse=2.0)
    assert v(4) == 2.0


def test_carte_des_temps_tempo_par_defaut_et_avance():
    c = chant.CarteTemps(4, [], tempo_defaut=90.0, avance=1.5)
    assert c(0) == 1.5 and abs(c(3) - 3.5) < 1e-9


def test_point_d_orgue_allonge_et_respire():
    c = chant.CarteTemps(4, [{'t': 0, 'qpm': 60}], points_orgue=[(F(2), F(3))], allonge=2.0, pause_po=0.5)
    # 2 temps normaux, le temps du point d'orgue doublé, puis une respiration avant le temps suivant
    assert [c(x) for x in (2, 3, 4)] == [2.0, 4.5, 5.5]


def evts():
    return [{'t': F(0), 'dur': F(1), 'pitch': 60}, {'t': F(1), 'dur': F(1), 'pitch': 62},
            {'t': F(2), 'dur': F(1), 'pitch': None}, {'t': F(3), 'dur': F(1), 'pitch': 64}]


def test_phrases_coupees_aux_silences():
    c = chant.CarteTemps(4, [{'t': 0, 'qpm': 60}])
    syl = {0: (['it/l', 'it/a'], 1, {'it/a'}), 1: (['it/a'], 0, {'it/a'}), 3: (['it/i'], 0, {'it/i'})}
    ph = chant.phrases(evts(), c, 2, syl)
    assert len(ph) == 2
    (gap1, n1), (gap2, n2) = ph
    assert gap1 == 10.0 and abs(gap2 - 1.0) < 1e-9          # silence avant la 2e phrase : 1 s
    assert [n['midi'] for n in n1] == [62, 64] and [n['midi'] for n in n2] == [66]   # transposé
    assert (n1[0]['t0'], n1[0]['t1']) == (0.0, 1.0) and n2[0]['ph'] == syl[3]


def notes_plan():
    return [{'t0': 1.0, 't1': 1.5, 'midi': 60, 'ph': (['it/s', 'it/t', 'it/a'], 2, {'it/a'})},
            {'t0': 1.5, 't1': 2.5, 'midi': 62, 'ph': (['it/l', 'it/u', 'it/s'], 1, {'it/u'})},
            {'t0': 2.5, 't1': 3.0, 'midi': 64, 'ph': None},   # mélisme : même syllabe
            {'t0': 3.0, 't1': 4.0, 'midi': 65, 'ph': (['it/m', 'it/i'], 1, {'it/i'})}]


def test_plan_consonnes_avant_le_temps_voyelle_sur_la_note():
    seq = chant.plan_phonemes(notes_plan(), gap=1.0, respirer=False)
    noms = [p for p, _, _ in seq]
    assert noms == ['it/s', 'it/t', 'it/a', 'it/l', 'it/u', 'it/s', 'it/m', 'it/i']
    # chaque voyelle commence exactement sur sa note ; les consonnes d'attaque finissent sur le temps
    voyelles = {p_: (a, b) for p_, a, b in seq if p_ in ('it/a', 'it/u', 'it/i')}
    assert voyelles['it/a'][0] == 1.0 and voyelles['it/u'][0] == 1.5 and voyelles['it/i'][0] == 3.0
    assert seq[1][2] == pytest.approx(1.0) and seq[6][2] == pytest.approx(3.0)
    # le mélisme prolonge la voyelle ; la consonne finale est chantée en fin de note, avant la suivante
    assert seq[5][0] == 'it/s' and seq[5][2] <= 3.0 and voyelles['it/u'][1] > 2.5


def test_plan_voyelle_garde_l_essentiel_de_la_note():
    seq = chant.plan_phonemes(notes_plan(), gap=1.0, respirer=False)
    a, b = next((a, b) for p, a, b in seq if p == 'it/u')
    assert b - a >= 0.7 * (3.0 - 1.5)


def test_plan_semi_voyelle_sur_le_temps_apres_une_note_breve():
    # « (ten)-ta-tions » (« m » au lieu du « t » : lui ne change pas de durée) : double croche à 74, puis note tenue. « s » et « y » serrés avant le temps (46 ms) donnaient « tchon »
    def plan(breve, consonne='fr/s', **p):
        notes = [{'t0': 1.0, 't1': 1.0 + breve, 'midi': 60, 'ph': (['fr/m', 'fr/ah'], 1, {'fr/ah'})},
                 {'t0': 1.0 + breve, 't1': 2.5, 'midi': 60, 'ph': ([consonne, 'fr/y', 'fr/on'], 2, {'fr/on'})}]
        return {ph: (a, b) for ph, a, b in chant.plan_phonemes(notes, gap=1.0, respirer=False, p=p)}
    q, avant = plan(0.2), plan(0.2, glissantes='avant')
    assert q['fr/y'] == pytest.approx((1.2, 1.26)) and q['fr/on'] == pytest.approx((1.26, 2.5))
    # le « s », presque muet s'il est bref, prend jusqu'à 70 % de la voyelle d'avant ; un « d » (« Dieu ») n'en a pas besoin
    assert q['fr/s'] == pytest.approx((1.06, 1.2)) and q['fr/ah'] == pytest.approx((1.0, 1.06))
    d = plan(0.2, 'fr/d')
    assert d['fr/d'] == pytest.approx((1.11, 1.2)) and d['fr/y'] == pytest.approx(q['fr/y'])
    assert avant['fr/y'][1] == pytest.approx(1.2) and avant['fr/s'][1] - avant['fr/s'][0] < 0.05
    # après une note assez longue, le « y » reste avant le temps
    assert plan(0.8, 'fr/d') == plan(0.8, 'fr/d', glissantes='avant')


def test_plan_d_ou_b_devant_y_sur_une_note_grave():
    # « ra-diant » à la basse : le « d » s'entendait mal ; brève fermeture, « d » un peu plus long, « y » gardé (rapport 40)
    def plan(avant=0.667, consonne='fr/d', midi=50, **p):
        notes = [{'t0': 1.0, 't1': 1.0 + avant, 'midi': 45, 'ph': (['fr/r', 'fr/ah'], 1, {'fr/ah'})},
                 {'t0': 1.0 + avant, 't1': 3.0, 'midi': midi, 'ph': ([consonne, 'fr/y', 'fr/en'], 2, {'fr/en'})}]
        return chant.plan_phonemes(notes, gap=1.0, respirer=False, p=p)
    for c in ('fr/d', 'fr/b'):
        q = {ph: (a, b) for ph, a, b in plan(consonne=c)}
        assert q['cl'] == pytest.approx((1.472, 1.517)) and q[c] == pytest.approx((1.517, 1.597))
        assert q['fr/y'] == pytest.approx((1.597, 1.667)) and q['fr/en'] == pytest.approx((1.667, 3.0))
        assert q['fr/ah'] == pytest.approx((1.0, 1.472))  # la voyelle d'avant laisse la place
    # note plus haute, autre consonne, place insuffisante, début de phrase : rien ne change
    for cas in ({'midi': 54}, {'consonne': 'fr/l'}, {'avant': 0.4}):
        assert plan(**cas) == plan(**cas, glissantes='avant')
    seule = [{'t0': 1.0, 't1': 2.0, 'midi': 50, 'ph': (['fr/d', 'fr/y', 'fr/oe'], 2, {'fr/oe'})}]
    assert [ph for ph, _, _ in chant.plan_phonemes(seule, gap=1.0, respirer=False)] == ['fr/d', 'fr/y', 'fr/oe']


def test_plan_consonne_soufflee_devant_une_semi_voyelle():
    # « ciel », « chien », « foi » après une noire : la consonne s'effaçait (« yel »), elle dure 140 ms (rapport 41)
    def plan(consonne, semi='fr/y', midi=69, avant=0.667, **p):
        notes = [{'t0': 1.0, 't1': 1.0 + avant, 'midi': 60, 'ph': (['fr/l', 'fr/ah'], 1, {'fr/ah'})},
                 {'t0': 1.0 + avant, 't1': 3.0, 'midi': midi, 'ph': ((consonne, semi, 'fr/eh'), 2, ('fr/eh',))}]  # tuples : projet.taches
        return chant.plan_phonemes(notes, gap=1.0, respirer=False, p=p)
    for c, semi, midi, d in (('fr/s', 'fr/y', 69, 0.14), ('fr/sh', 'fr/w', 45, 0.14), ('fr/f', 'fr/uy', 69, 0.14),
                             ('fr/s', 'fr/uy', 54, 0.14), ('fr/z', 'fr/y', 53, 0.11), ('fr/j', 'fr/w', 45, 0.11)):
        q = {ph: (a, b) for ph, a, b in plan(c, semi, midi)}
        assert q[c] == pytest.approx((1.597 - d, 1.597)) and q[semi] == pytest.approx((1.597, 1.667))
        assert q['fr/eh'][0] == pytest.approx(1.667) and q['fr/ah'] == pytest.approx((1.0, 1.597 - d))
    # « j » plus haut, « v » devant « y », autre consonne, autre langue, syllabe sans semi-voyelle : rien ne change
    for cas in (('fr/j', 'fr/w', 54), ('fr/v', 'fr/y', 45), ('fr/r', 'fr/y', 45), ('it/s', 'it/y', 45), ('fr/s', 'fr/r', 45)):
        assert plan(*cas) == plan(*cas, glissantes='avant')
    # début de phrase : la consonne reste dans la place prise sur le silence (0,2 s au plus avec le « y »)
    seule = [{'t0': 1.0, 't1': 2.0, 'midi': 60, 'ph': (['fr/s', 'fr/y', 'fr/eh'], 2, {'fr/eh'})}]
    assert chant.plan_phonemes(seule, gap=1.0, respirer=False)[0][1:] == pytest.approx((0.8, 0.93))
    # note d'avant à peine plus longue que les notes brèves : la voyelle garde au moins 30 % de sa durée
    assert all(b - a >= 0.3 * 0.32 for ph, a, b in plan('fr/s', avant=0.32) if ph == 'fr/ah')


def test_plan_consonne_empruntee_a_une_autre_langue():
    # « voix » partout, « suis » dans le grave : « v » portugais, « s » anglais, semi-voyelle sur le temps, après un « ou » dans « voix » (rapport 42)
    def plan(consonne, semi, midi, avant=0.667, duree=1.0, **p):
        notes = [{'t0': 1.0, 't1': 1.0 + avant, 'midi': 60, 'ph': (['fr/l', 'fr/ah'], 1, {'fr/ah'})},
                 {'t0': 1.0 + avant, 't1': 1.0 + avant + duree, 'midi': midi, 'ph': ((consonne, semi, 'fr/eh'), 2, ('fr/eh',))}]
        return chant.plan_phonemes(notes, gap=1.0, respirer=False, p=p)[1:]
    for c, semi, midi, autres, debuts in (('fr/v', 'fr/w', 45, ['pt/v', 'fr/ou', 'fr/w'], [1.577, 1.667, 1.737, 1.787]),
                                          ('fr/v', 'fr/w', 69, ['pt/v', 'fr/ou', 'fr/w'], [1.577, 1.667, 1.737, 1.787]),
                                          ('fr/s', 'fr/uy', 53, ['en/s', 'fr/uy'], [1.557, 1.667, 1.727])):
        q = plan(c, semi, midi)
        assert [ph for ph, _, _ in q] == ['fr/ah', *autres, 'fr/eh']
        assert [a for _, a, _ in q] == pytest.approx([1.0, *debuts])
        assert [a for _, a, _ in q[1:]] == pytest.approx([b for _, _, b in q[:-1]])
        assert plan(c, semi, midi, glissantes='avant')[1][0] == c
    assert plan('fr/s', 'fr/uy', 54)[1][0] == 'fr/s'
    # notes très brèves : la voyelle d'avant garde 30 % de sa durée, « ou » et « w » prennent 25 % de la leur
    q = plan('fr/v', 'fr/w', 45, avant=0.1, duree=0.12)
    assert q[0][2] - q[0][1] == pytest.approx(0.03) and q[3][2] - q[2][1] == pytest.approx(0.03)
    # début de phrase : au plus la place prise sur le silence
    seule = [{'t0': 1.0, 't1': 2.0, 'midi': 60, 'ph': (['fr/v', 'fr/w', 'fr/ah'], 2, {'fr/ah'})}]
    assert chant.plan_phonemes(seule, gap=0.2, respirer=False)[0] == ('pt/v', pytest.approx(0.93), pytest.approx(1.0))


def test_plan_oi_apres_une_consonne():
    # « foi », « croix » : « ou » et « w » sur le temps, les consonnes gardent leur durée juste avant lui (rapport 42)
    def plan(attaque, voyelle='fr/ah', midi=69, avant=0.667, duree=1.0, **p):
        notes = [{'t0': 1.0, 't1': 1.0 + avant, 'midi': 60, 'ph': (['fr/l', 'fr/eh'], 1, {'fr/eh'})},
                 {'t0': 1.0 + avant, 't1': 1.0 + avant + duree, 'midi': midi, 'ph': ((*attaque, voyelle), len(attaque), (voyelle,))}]
        return chant.plan_phonemes(notes, gap=1.0, respirer=False, p=p)[1:]
    for attaque, midi, debuts in ((['fr/f'], 69, [1.527]), (['fr/m'], 45, [1.597]), (['fr/j'], 45, [1.557]), (['fr/k', 'fr/r'], 69, [1.527, 1.597])):
        q = plan([*attaque, 'fr/w'], midi=midi)
        assert [ph for ph, _, _ in q] == ['fr/eh', *attaque, 'fr/ou', 'fr/w', 'fr/ah']
        assert [a for _, a, _ in q] == pytest.approx([1.0, *debuts, 1.667, 1.737, 1.787])
        assert [a for _, a, _ in q[1:]] == pytest.approx([b for _, _, b in q[:-1]])
    # note brève : 25 % de la note au plus, en gardant les proportions
    q = plan(['fr/m', 'fr/w'], avant=0.1, duree=0.12)
    assert [b - a for _, a, b in q[2:4]] == pytest.approx([0.0175, 0.0125])
    # « loin », « oi » sans consonne, ancien plan : pas de « ou »
    for q in (plan(['fr/l', 'fr/w'], 'fr/in'), plan(['fr/w']), plan(['fr/f', 'fr/w'], glissantes='avant')):
        assert 'fr/ou' not in [ph for ph, _, _ in q]


def test_plan_consonne_tenue_devant_une_voyelle():
    # « fête », « va », « paix » : 110 ms au lieu de 70, prises sur la voyelle d'avant (rapport 43)
    def plan(attaque, avant=0.667, midi=69, **p):
        notes = [{'t0': 1.0, 't1': 1.0 + avant, 'midi': 60, 'ph': (['fr/l', 'fr/ah'], 1, {'fr/ah'})},
                 {'t0': 1.0 + avant, 't1': 3.0, 'midi': midi, 'ph': ((*attaque, 'fr/eh'), len(attaque), ('fr/eh',))}]
        return chant.plan_phonemes(notes, gap=1.0, respirer=False, p=p)
    for c in ('f', 's', 'sh', 'v', 'z', 'j', 'p', 't', 'k'):
        for midi in (45, 69):
            q = {ph: (a, b) for ph, a, b in plan(['fr/' + c], midi=midi)}
            assert q['fr/' + c] == pytest.approx((1.557, 1.667)) and q['fr/eh'][0] == pytest.approx(1.667)
            assert q['fr/ah'] == pytest.approx((1.0, 1.557))
    # autre consonne, groupe de consonnes, autre langue : rien ne change
    for attaque in (['fr/l'], ['fr/m'], ['fr/d'], ['fr/r'], ['fr/t', 'fr/r'], ['it/s'], []):
        assert plan(attaque) == plan(attaque, glissantes='avant')
    # note d'avant brève : la voyelle garde 55 % de sa durée
    q = {ph: (a, b) for ph, a, b in plan(['fr/f'], avant=0.2)}
    assert q['fr/f'] == pytest.approx((1.11, 1.2)) and q['fr/ah'][1] == pytest.approx(1.11)
    # début de phrase : prise sur le silence
    seule = [{'t0': 1.0, 't1': 2.0, 'midi': 60, 'ph': (['fr/f', 'fr/eh'], 1, {'fr/eh'})}]
    assert chant.plan_phonemes(seule, gap=1.0, respirer=False)[0][1:] == pytest.approx((0.89, 1.0))


def test_plan_r_en_fin_de_syllabe():
    # « for-ce », « mer » : l'autre « r » français de la voix, 100 ms pris sur la voyelle (rapport 43)
    def plan(suite, d=0.667, coda='fr/r', voyelle='fr/oh', **p):
        notes = [{'t0': 1.0, 't1': 1.0 + d, 'midi': 60, 'ph': (['fr/m', voyelle, coda], 1, {voyelle})}]
        if suite:
            notes.append({'t0': 1.0 + d, 't1': 3.0, 'midi': 60, 'ph': (suite, len(suite) - 1, {suite[-1]})})
        return chant.plan_phonemes(notes, gap=1.0, respirer=False, p=p)
    q = {ph: (a, b) for ph, a, b in plan(['fr/l', 'fr/ee'])}
    assert q['fr/rx'] == pytest.approx((1.497, 1.597)) and q['fr/oh'] == pytest.approx((1.0, 1.497)) and 'fr/r' not in q
    q = {ph: (a, b) for ph, a, b in plan(None)}
    assert q['fr/rx'] == pytest.approx((1.567, 1.667)) and q['fr/oh'] == pytest.approx((1.0, 1.567))
    # note brève : la voyelle garde 55 % du temps
    q = {ph: (a, b) for ph, a, b in plan(None, d=0.15)}
    assert q['fr/rx'][0] - q['fr/oh'][0] == pytest.approx(0.55 * 0.15)
    # devant une voyelle ou une semi-voyelle, en attaque, autre langue, autre finale : rien ne change
    for suite, autre in ((['fr/ae'], {}), (['fr/y', 'fr/ae'], {}), (['fr/l', 'fr/ee'], {'coda': 'it/r', 'voyelle': 'it/o'}),
                         (['fr/r', 'fr/ee'], {'coda': 'fr/l'})):
        assert plan(suite, **autre) == plan(suite, glissantes='avant', **autre)


def test_f_remonte_vers_la_voyelle():
    # « f » trop faible : remonté vers -15 dB sous la voyelle, 9 dB au plus, le reste du son intact (rapport 43)
    sr = chant.SR
    seq = [('SP', 0.0, 0.25), ('fr/ah', 0.25, 0.8), ('fr/f', 0.8, 0.94), ('fr/ah', 0.94, 1.6), ('SP', 1.6, 1.8)]
    db = lambda x: 10 * np.log10(np.mean(np.asarray(x, float) ** 2))

    def son(f):  # bruit : « f » à f dB sous les voyelles
        w = np.random.default_rng(0).normal(0, 0.1, int(1.8 * sr)).astype(np.float32)
        w[int(0.8 * sr):int(0.94 * sr)] *= 10 ** (f / 20)
        return w
    milieu = slice(int(0.83 * sr), int(0.91 * sr))
    voyelle = slice(int(1.0 * sr), int(1.5 * sr))
    for f, attendu in ((-20, -15), (-35, -26), (-8, -8)):
        w = son(f)
        r = chant.remonte_f(w, 0.0, seq)
        assert db(r[milieu]) - db(r[voyelle]) == pytest.approx(attendu, abs=0.8)
        assert np.allclose(r[:int(0.78 * sr)], w[:int(0.78 * sr)]) and np.allclose(r[int(0.96 * sr):], w[int(0.96 * sr):])
        assert r.dtype == w.dtype and len(r) == len(w)
    # un « s » ne change pas ; un début de phrase décalé dans le temps se retrouve
    w = son(-20)
    assert chant.remonte_f(w, 0.0, [(p.replace('/f', '/s'), a, b) for p, a, b in seq]) is w
    assert np.allclose(chant.remonte_f(w, 5.0, [(p, a + 5, b + 5) for p, a, b in seq]), chant.remonte_f(w, 0.0, seq), atol=1e-3)


def test_plan_consonnes_finales_chantees_en_debit_rapide():
    # croches à 138 : « Have you heard that they're » ; chaque finale (v, d, t) est suivie d'une attaque consonantique
    # qui démarre avant la fin de la note : la finale doit être avancée, pas réduite à rien (bug « Ha you hear tha »)
    mots = [(['en/hh', 'en/ae', 'en/v'], 1), (['en/y', 'en/uw'], 1), (['en/hh', 'en/er', 'en/d'], 1),
            (['en/dh', 'en/ae', 'en/t'], 1), (['en/dh', 'en/eh', 'en/r'], 1)]
    d = 60 / 138 / 2
    notes = [{'t0': 1 + i * d, 't1': 1 + (i + 1) * d, 'midi': 65, 'ph': (ph, n, {ph[n]})}
             for i, (ph, n) in enumerate(mots)]
    seq = chant.plan_phonemes(notes, gap=1.0, respirer=False)
    assert [p for p, _, _ in seq] == [p for ph, _ in mots for p in ph]
    assert all(b - a >= 0.03 for _, a, b in seq)            # aucun phonème escamoté
    assert all(b <= a2 + 1e-9 for (_, _, b), (_, a2, _) in zip(seq, seq[1:]))   # dans l'ordre, sans chevauchement
    voyelles = [(a, b) for p, a, b in seq if p in ('en/ae', 'en/uw', 'en/er', 'en/eh')]
    assert all(b - a >= 0.4 * d for a, b in voyelles)       # la voyelle garde l'essentiel


def test_plan_respiration_avant_une_phrase_apres_un_long_silence():
    seq = chant.plan_phonemes(notes_plan(), gap=1.0, respirer=True)
    assert seq[0][0] == 'AP' and seq[0][2] < seq[1][1]
    assert chant.plan_phonemes(notes_plan(), gap=0.3, respirer=True)[0][0] != 'AP'


def test_souffle_a_chaque_phrase_sans_decaler_l_attaque():
    # chantier voix 3 : respiration à chaque début de phrase quand la place le permet (silence de 0,5 s ici, que
    # l'ancienne règle laissait sans souffle) ; l'attaque et les voyelles ne bougent pas
    sans = chant.plan_phonemes(notes_plan(), gap=0.5, respirer=False)
    seq = chant.plan_phonemes(notes_plan(), gap=0.5, respirer='phrase', avant=3.0)
    assert seq[0][0] == 'AP' and seq[1:] == sans
    assert seq[0][2] <= sans[0][1] - chant.SOUFFLE_AVANT_ATTAQUE + 1e-9      # fini avant la première consonne
    fin_avant = notes_plan()[0]['t0'] - 0.5
    assert seq[0][1] >= fin_avant + chant.SOUFFLE_MARGE - 1e-9              # n'empiète pas sur la note d'avant
    assert chant.plan_phonemes(notes_plan(), gap=0.5, respirer=True)[0][0] != 'AP'   # ancienne règle


def test_souffle_plus_long_apres_une_longue_phrase():
    court = chant.plan_phonemes(notes_plan(), gap=1.5, respirer='phrase', avant=1.0)[0]
    long_ = chant.plan_phonemes(notes_plan(), gap=1.5, respirer='phrase', avant=8.0)[0]
    assert court[0] == long_[0] == 'AP' and long_[2] - long_[1] > court[2] - court[1] + 0.1
    assert long_[2] - long_[1] <= chant.SOUFFLE_MAX + 1e-9


def test_souffle_absent_si_pas_la_place():
    assert chant.plan_phonemes(notes_plan(), gap=0.3, respirer='phrase', avant=3.0)[0][0] != 'AP'
    assert chant.duree_souffle(0.3, 3.0, 0.1) == 0.0


def test_souffle_cle_de_cache_selon_la_phrase_d_avant():
    # deux phrases identiques précédées de phrases de longueurs différentes : rendues à part (souffle différent)
    syl = {i: (['it/l', 'it/a'], 1, {'it/a'}) for i in range(9)}
    evts = [{'t': F(0), 'dur': F(1), 'pitch': 60}, {'t': F(1), 'dur': F(1), 'pitch': None},
            {'t': F(2), 'dur': F(1), 'pitch': 62}, {'t': F(3), 'dur': F(1), 'pitch': None},
            {'t': F(4), 'dur': F(1), 'pitch': 60}, {'t': F(5), 'dur': F(4), 'pitch': 62},
            {'t': F(9), 'dur': F(1), 'pitch': None}, {'t': F(10), 'dur': F(1), 'pitch': 62}]

    class Carte:
        def __call__(self, x):
            return float(x) * 0.5
    phs = chant.phrases_ligne(evts, syl, Carte(), {'souffle': 'phrase'})
    assert phs[1][2][0]['avant'] == pytest.approx(0.5) and phs[3][2][0]['avant'] == pytest.approx(2.5)
    assert phs[0][2][0]['avant'] is None
    assert 'avant' not in chant.phrases_ligne(evts, syl, Carte(), {})[1][2][0]
    # une autre ligne (autre voix à l'unisson) : même dernière phrase, même silence, phrase d'avant plus courte
    autre = [{'t': F(8), 'dur': F(1), 'pitch': 62}, {'t': F(9), 'dur': F(1), 'pitch': None},
             {'t': F(10), 'dur': F(1), 'pitch': 62}]
    phs2 = chant.phrases_ligne(autre, {0: syl[0], 2: syl[0]}, Carte(), {'souffle': 'phrase'})
    assert [n['t0'] for n in phs2[1][2]] == [n['t0'] for n in phs[3][2]] and phs2[1][1] == phs[3][1]
    assert phs2[1][0] != phs[3][0]   # rendues à part : le souffle n'est pas le même


@pytest.mark.parametrize('vibrato', [0.0, 1.0])
def test_courbe_de_hauteur_juste_sur_chaque_note(vibrato):
    notes = [{'t0': 0.0, 't1': 0.5, 'midi': 60}, {'t0': 0.5, 't1': 2.0, 'midi': 67}, {'t0': 2.0, 't1': 3.0, 'midi': 55}]
    n = int(3.0 * chant.FPS)
    f0 = chant.f0_courbe(notes, n, 0.0, vibrato=vibrato)
    demi_tons = 69 + 12 * np.log2(f0 / 440.0)
    t = np.arange(n) / chant.FPS
    for x in notes:
        # milieu de la note, loin des transitions : la hauteur moyenne est celle de la partition
        m = (t > x['t0'] + 0.1) & (t < x['t1'] - 0.1)
        assert abs(float(demi_tons[m].mean()) - x['midi']) < 0.05


@pytest.mark.voix
def test_une_phrase_chantee_par_une_vraie_voix():
    """Très court (deux notes, 4 passes) : la voix se charge, chante, et la hauteur entendue est celle demandée."""
    voix = sorted(chant.banques())
    if not voix:
        pytest.skip('aucune voix DiffSinger installée (outil/voix, hors git : licence LUNAI)')
    bank = chant.Banque(voix[0], threads=1)
    langue = next(iter(bank.langs))
    voy = f'{langue}/a' if f'{langue}/a' in bank.phonemes else next(p for p in bank.phonemes if p.endswith('/a'))
    notes = [{'t0': 0.3, 't1': 0.9, 'midi': 57, 'ph': ([voy], 0, {voy})},
             {'t0': 0.9, 't1': 1.5, 'midi': 62, 'ph': ([voy], 0, {voy})}]
    t0, wav = chant.rend_phrase(bank, notes, 1.0, {'steps': 4, 'vibrato': 0.0})
    assert np.isfinite(wav).all() and np.abs(wav).max() > 0.01
    for x in notes:
        a = int((x['t0'] + 0.15 - t0) * chant.SR)
        b = int((x['t1'] - 0.1 - t0) * chant.SR)
        assert abs(_hauteur(wav[a:b], chant.SR) - x['midi']) < 0.5


def _hauteur(x, sr):
    """Hauteur (demi-tons MIDI) d'un son voisé par autocorrélation, entre 60 et 800 Hz."""
    x = x - x.mean()
    ac = np.correlate(x, x, 'full')[len(x) - 1:]
    lo, hi = int(sr / 800), int(sr / 60)
    k = lo + int(np.argmax(ac[lo:hi]))
    return 69 + 12 * np.log2(sr / k / 440.0)


def test_note_repetee_sans_syllabe_nouvelle_attaque():
    # chantier L : « san- » sur trois la répétés : la voyelle est rechantée sur chaque note, séparée par une brève
    # fermeture ; la consonne finale va à la dernière note ; une note d'une autre hauteur reste un mélisme lié
    notes = [{'t0': 0.0, 't1': 0.5, 'midi': 57, 'ph': (['it/s', 'it/a', 'it/n'], 1, {'it/a'})},
             {'t0': 0.5, 't1': 1.0, 'midi': 57, 'ph': None},
             {'t0': 1.0, 't1': 1.5, 'midi': 59, 'ph': None},
             {'t0': 1.5, 't1': 2.0, 'midi': 59, 'ph': None}]
    seq = chant.plan_phonemes(notes, gap=1.0, respirer=False)
    assert [p for p, _, _ in seq] == ['it/s', 'it/a', 'cl', 'it/a', 'cl', 'it/a', 'it/n']
    debuts = [a for p, a, _ in seq if p == 'it/a']
    assert debuts == [0.0, 0.5, 1.5]            # pas de nouvelle attaque sur le si (autre hauteur)
    assert all(b > a for _, a, b in seq)
    assert abs([b for p, _, b in seq if p == 'cl'][0] - 0.5) < 1e-9


# --- chantier voix 4 : consonnes selon la note, transitions de hauteur hors des consonnes ------------------------

def _plan_note(duree, attaque_avant=0.3, **p):
    """Deux syllabes : « la » (attaque_avant s) puis « mal » (duree s) ; plan avec les réglages p."""
    notes = [{'t0': 1.0, 't1': 1.0 + attaque_avant, 'midi': 60, 'ph': (['it/l', 'it/a'], 1, {'it/a'})},
             {'t0': 1.0 + attaque_avant, 't1': 1.0 + attaque_avant + duree, 'midi': 62,
              'ph': (['it/m', 'it/a', 'it/l'], 1, {'it/a'})}]
    return chant.plan_phonemes(notes, gap=1.0, respirer=False, p=p)


def _duree(seq, k):
    return seq[k][2] - seq[k][1]


def test_finales_selon_la_note():
    # note brève : durée fixe d'avant ; note longue : finale plus nette ; voyelles toujours sur le temps
    for d in (0.3, 0.4):
        assert _plan_note(d, finales='note') == _plan_note(d)
    court, long_ = _plan_note(0.7, finales='note'), _plan_note(1.5, finales='note')
    assert abs(_duree(long_, -1) - chant.FINALE_LONGUE) < 1e-9
    assert chant.FINALE_COURTE < _duree(court, -1) < chant.FINALE_LONGUE
    assert _duree(_plan_note(1.5), -1) == pytest.approx(0.06)
    for seq in (court, long_):
        assert seq[3][1] == 1.3 and seq[-1][2] == pytest.approx(1.3 + (0.7 if seq is court else 1.5))


def test_attaques_selon_la_voyelle_d_avant():
    # après une voyelle brève : durée fixe ; après une voyelle tenue : attaque plus longue, finie sur le temps ;
    # en début de phrase, après un long silence (1 s) : attaque plus longue aussi
    bref = _plan_note(1.0, 0.3, attaques='note')
    assert bref[2:] == _plan_note(1.0, 0.3)[2:]
    assert _duree(bref, 0) == pytest.approx(chant.ATTAQUE_LONGUE) and bref[0][2] == 1.0
    seq = _plan_note(1.0, 1.5, attaques='note')
    m = next(x for x in seq if x[0] == 'it/m')
    assert m[2] == pytest.approx(2.5) and m[2] - m[1] == pytest.approx(chant.ATTAQUE_LONGUE)
    assert _duree(_plan_note(1.0, 1.5), 2) == pytest.approx(0.07)


def test_transition_de_hauteur_avant_les_consonnes():
    notes = [{'t0': 0.0, 't1': 0.5, 'midi': 60, 'ph': (['it/l', 'it/a'], 1, {'it/a'})},
             {'t0': 0.5, 't1': 1.0, 'midi': 65, 'ph': (['it/m', 'it/a'], 1, {'it/a'})},
             {'t0': 1.0, 't1': 1.5, 'midi': 65, 'ph': (['it/s', 'it/a'], 1, {'it/a'})},
             {'t0': 1.5, 't1': 2.0, 'midi': 67, 'ph': (['it/a'], 0, {'it/a'})}]
    seq = chant.plan_phonemes(notes, 1.0, False)
    nh = chant.notes_hauteur(notes, seq)
    m = next(x for x in seq if x[0] == 'it/m')
    # la note qui change de hauteur commence (pour la hauteur) au début de sa consonne, la note d'avant y finit
    assert nh[1]['t0'] == pytest.approx(m[1]) and nh[0]['t1'] == pytest.approx(m[1])
    # même hauteur (pas de saut) ou sans consonne d'attaque : rien ne bouge ; les notes d'origine restent intactes
    assert (nh[2]['t0'], nh[3]['t0']) == (1.0, 1.5) and notes[1]['t0'] == 0.5


def test_ecart_entre_souffle_et_attaque():
    # p['souffle_ecart'] : la respiration finit plus tôt avant la première consonne ; rien d'autre ne bouge
    base = chant.plan_phonemes(notes_plan(), gap=1.5, respirer='phrase', avant=3.0)
    seq = chant.plan_phonemes(notes_plan(), gap=1.5, respirer='phrase', avant=3.0, p={'souffle_ecart': 0.12})
    assert base[0][0] == seq[0][0] == 'AP' and base[1:] == seq[1:]
    assert seq[1][1] - seq[0][2] == pytest.approx(0.12) and base[1][1] - base[0][2] == pytest.approx(0.03)
    # moins de place : souffle plus court, jamais sur la note d'avant
    court = chant.plan_phonemes(notes_plan(), gap=0.5, respirer='phrase', avant=3.0, p={'souffle_ecart': 0.12})
    assert court[0][0] != 'AP' or court[0][1] >= notes_plan()[0]['t0'] - 0.5 + chant.SOUFFLE_MARGE - 1e-9
