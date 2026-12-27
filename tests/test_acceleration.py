"""Chantier 24 (accélération) : chaque raccourci rend exactement ce que rendait le calcul complet."""
import random
import threading
import time
from fractions import Fraction as F

import cmudict
import numpy as np
import pytest

import graveur as G
from moteur import chant, cession, formes, lignes, mixage, paroles, projet, texte_pdf
from test_pistes_ouvert_serre import MESURES, ouvertes


def test_flous_par_paquets_identiques():
    sigs = np.random.default_rng(1).random((70, 24, 24)).astype(np.float32)
    un_par_un = np.array([formes.flou(x) for x in sigs], np.float32)
    assert formes._flous(sigs, 32).tobytes() == un_par_un.tobytes()


def test_dictionnaire_anglais_identique():
    attendu = cmudict.dict()
    lu = paroles._lit_cmu()
    assert list(lu) == list(attendu)
    assert all(lu[k].split() == v[0] for k, v in attendu.items())


def test_alignement_de_phonemes_minimal():
    """Coût minimal (recalculé simplement), chemin complet et de ce coût ; même quand les premiers phonèmes sont tous
    perdus (un arrondi faisait sortir du tableau)."""
    tirage = random.Random(3)
    sons = ['a', 'b', 'ʁ', 'r', 'ə', 'ɛ̃', 'aː', 's', 't', 'ɔ', 'l', 'm', 'i', 'k']
    cas = [(['t', 'r', 'l', 'k', 'ʁ', 'b'], [])]
    cas += [tuple([tirage.choice(sons) for _ in range(tirage.randint(0, 25))] for _ in 'ab') for _ in range(300)]
    for a, b in cas:
        paires, cout = paroles.aligne_phonemes(a, b)
        D = [[0.0] * (len(b) + 1) for _ in range(len(a) + 1)]
        for i in range(len(a) + 1):
            for j in range(len(b) + 1):
                D[i][j] = 0.0 if i == j == 0 else min(
                    D[i - 1][j - 1] + paroles.cout_phonemes(a[i - 1], b[j - 1]) if i and j else 1e9,
                    D[i - 1][j] + paroles.INDEL if i else 1e9, D[i][j - 1] + paroles.INDEL if j else 1e9)
        assert cout == pytest.approx(D[-1][-1])
        assert [i for i, _ in paires if i is not None] == list(range(len(a)))
        assert [j for _, j in paires if j is not None] == list(range(len(b)))
        assert cout == pytest.approx(sum(paroles.INDEL if i is None or j is None else paroles.cout_phonemes(a[i], b[j])
                                         for i, j in paires))


def _mixe(dossier, progres=None):
    rng = np.random.default_rng(5)
    noms = ['Soprano', 'Alto', 'Ténor', 'Basse']
    evts = [{'t': F(i), 'dur': F(1), 'pitch': 60 + i % 5} for i in range(8)]
    tmap = chant.CarteTemps(F(8), [{'t': 0, 'qpm': 120}], 1.0, 1.0)
    stems = {k: rng.normal(0, 0.1, mixage.SR * 5).astype(np.float32) for k in noms}
    mesures = [{'debut': F(4 * i), 'duree': F(4), 'ts': (4, 4), 'num': str(i + 1), 'n': i + 1, 'passage': 1} for i in (0, 1)]
    r = {'voix': {k: {'banque': 'llane'} for k in noms}}
    dossier.mkdir()
    faits = mixage.mixe(stems, {k: {'evts': evts} for k in noms}, {'mesures': mesures}, tmap, {}, r, dossier, 'Essai',
                        progres=progres)
    mixage.voix_separees(stems, r, dossier, 'Essai')
    return [f.name for f in faits], {f.name: f.read_bytes() for f in dossier.glob('*.mp3')}


def test_mp3_ensemble_identiques(tmp_path, monkeypatch):
    vus = []
    ensemble = _mixe(tmp_path / 'a', lambda i, n: vus.append((i, n)))
    monkeypatch.setattr(mixage.os, 'cpu_count', lambda: 1)
    assert _mixe(tmp_path / 'b') == ensemble
    assert vus == [(i, 4) for i in range(1, 5)] and len(ensemble[1]) > 4


class _Ailleurs:
    """Comme site_web._Mp3Ensemble : les fichiers s'écrivent plus tard, deux en cours au plus."""
    def __init__(self):
        self.cours, self.max = [], 0

    def ajoute(self, chemin, etiquette, pcm, debit, ecrit):
        if len(self.cours) == 2:
            self.ecrit()
        self.cours.append((chemin, etiquette, pcm, debit, ecrit))
        self.max = max(self.max, len(self.cours))

    def ecrit(self):
        chemin, etiquette, pcm, debit, ecrit = self.cours.pop(0)
        import lameenc
        enc = lameenc.Encoder()
        enc.set_bit_rate(debit)
        enc.set_in_sample_rate(mixage.SR)
        enc.set_channels(pcm.shape[1])
        enc.set_quality(2)
        chemin.write_bytes(etiquette + enc.encode(pcm.tobytes()) + enc.flush())
        if ecrit:
            ecrit()

    def finit(self):
        while self.cours:
            self.ecrit()

    def oublie(self):
        self.cours.clear()


def test_mp3_encodes_ailleurs(tmp_path, monkeypatch):
    """Site : MP3 encodés dans des Workers à part ; mêmes fichiers, tous écrits au retour, rien en cours après un arrêt."""
    ici = _mixe(tmp_path / 'a')
    ailleurs = _Ailleurs()
    monkeypatch.setattr(mixage.sys, 'platform', 'emscripten')
    monkeypatch.setattr(mixage, 'ENSEMBLE', [ailleurs])
    assert _mixe(tmp_path / 'b') == ici and ailleurs.max == 2

    def arrete(i, n):
        raise cession.GenerationArretee
    with pytest.raises(cession.GenerationArretee):
        _mixe(tmp_path / 'c', arrete)
    assert not ailleurs.cours


def test_mp3_annules_n_ecrivent_plus(tmp_path):
    """Génération annulée pendant le mixage : au retour de mixe, plus aucun fil n'écrit (les pistes sont effacées)."""
    def arrete(i, n):
        raise cession.GenerationArretee
    with pytest.raises(cession.GenerationArretee):
        _mixe(tmp_path / 'a', arrete)
    assert not [t for t in threading.enumerate() if t.name.startswith('ThreadPoolExecutor')]


def test_ensemble_dans_l_ordre(monkeypatch):
    monkeypatch.setattr(mixage.os, 'cpu_count', lambda: 4)
    taches = [lambda i=i: (time.sleep(0.02 * (4 - i)), i)[1] for i in range(5)]
    assert list(mixage._ensemble(taches, 1000)) == list(range(5))


def test_lignes_gardees(monkeypatch):
    """Projet.lignes() : construites une fois, rendues chaque fois à neuf, refaites si un réglage qui compte change."""
    part = {'mesures': MESURES, 'portees': ouvertes(range(4)), 'alertes': []}
    P = object.__new__(projet.Projet)
    P._part, P._lignes = part, {}
    P.etat = {'structure': lignes.structure_auto(part), 'reglages': {'couplet': 'auto', 'langues': ['fr']}}
    vrai, appels = lignes.toutes, []
    monkeypatch.setattr(lignes, 'toutes', lambda *a: appels.append(1) or vrai(*a))
    a = P.lignes()
    attendu = {k: [dict(e) for e in x['evts']] for k, x in a.items()}
    for x in a.values():
        for e in x['evts']:
            e['pitch'] = 0  # un appelant qui modifie ses évènements ne touche pas les suivants
        x['evts'].clear()
    assert {k: x['evts'] for k, x in P.lignes().items()} == attendu and len(appels) == 1
    P.etat['reglages']['langues'] = ['la']
    assert {e.get('langue') for x in P.lignes().values() for e in x['evts'] if e.get('texte')} <= {'la'} and len(appels) == 1
    P.etat['reglages']['couplet'] = 1
    P.lignes()
    P.etat['structure'][0]['chante'] = False
    assert len(P.lignes()) == len(attendu) - 1 and len(appels) == 3
    P._part = dict(part)
    P.lignes()
    assert len(appels) == 4


def test_page_lue_une_fois():
    doc = G.pymupdf.open()
    page = doc.new_page()
    for k in range(5):
        page.draw_line((50, 100 + 6 * k), (500, 100 + 6 * k), width=0.5)
    page.insert_text((60, 150), 'Al-le-lu-ia')
    assert texte_pdf.trace_texte(page) == page.get_texttrace()
    assert texte_pdf.texte_brut(page) == page.get_text('rawdict')
    un, deux = texte_pdf.portees_traits(page), texte_pdf.portees_traits(page)
    assert [vars(p) for p in un] == [vars(p) for p in deux] and len(un) == 1
    un[0].top = -1
    assert texte_pdf.portees_traits(page)[0].top == deux[0].top
