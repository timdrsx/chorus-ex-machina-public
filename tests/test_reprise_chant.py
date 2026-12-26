"""Site : un chant coupé par la fermeture de la page ne la fait pas retomber à chaque ouverture (site_web.reprend_generation)."""
import sys
import types
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RACINE / 'appli'), str(RACINE / 'navigateur' / 'py')]


@pytest.fixture
def banc(tmp_path, monkeypatch):
    import api
    import site_web
    from moteur import projet
    from test_lecteur_repetition import _levee_reprise, _xml
    js = types.SimpleNamespace(peuDeMemoire=lambda: js.peu, synchronise=lambda: None, peu=False, modeChant=False, tombee=False)
    lancees = []
    monkeypatch.setattr(site_web, '_js', lambda: js)
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    monkeypatch.setattr(api, 'TACHE', lambda f: f())
    ident = api.appelle('POST', '/api/projets', fichier=('Chant.musicxml', _xml({'Soprano': _levee_reprise('C')}))).json['id']
    monkeypatch.setattr(api, 'REPRISE', True)
    monkeypatch.setattr(api, 'REPREND_GENERATION', site_web.reprend_generation)
    monkeypatch.setattr(api, 'TACHE', lancees.append)  # la page tombe pendant le chant : la tâche ne finit jamais

    def ouvre():
        """La page est rouverte : ce que répond le suivi, et si le chant est reparti."""
        api.TRAVAUX.clear()
        api._FILE_GENERATIONS.clear()
        n = len(lancees)
        r = api.appelle('GET', f'/api/projets/{ident}/travail').json
        return r['etat'], len(lancees) > n
    yield types.SimpleNamespace(api=api, js=js, ident=ident, ouvre=ouvre, dir=tmp_path / ident, site=site_web)
    api.TRAVAUX.clear()
    api._FILE_GENERATIONS.clear()


def test_repart_une_fois_puis_s_arrete(banc):
    banc.api.generer(banc.ident)
    assert banc.ouvre() == ('en cours', True)
    assert banc.ouvre() == ('erreur', False)
    assert banc.ouvre() == ('aucun', False)  # la page suivante s'ouvre comme si rien n'avait été demandé
    banc.api.generer(banc.ident)  # relancée à la main : une reprise est de nouveau permise
    assert banc.ouvre() == ('en cours', True)


def test_une_ligne_finie_permet_une_autre_reprise(banc):
    banc.api.generer(banc.ident)
    assert banc.ouvre() == ('en cours', True)
    (banc.dir / banc.site.REPRISES).unlink()  # ce que fait synthese_site à chaque ligne finie
    assert banc.ouvre() == ('en cours', True)


def test_l_arret_est_dit_tel_quel(banc):
    banc.api.generer(banc.ident)
    banc.ouvre(), banc.ouvre()
    r = banc.api.appelle('GET', f'/api/projets/{banc.ident}/travail').json
    assert r['coupee'] and r['message'] == banc.api.COUPEE  # sans « cas imprévu »


def test_moteur_neuf_reprend_la_generation(banc):
    """Le Worker remplacé exprès (iPhone) n'est pas une page tombée : la génération continue dans le suivant."""
    banc.js.peu = True
    demandes = []
    banc.js.renouvelle = demandes.append
    banc.site._attend, vrai = (lambda p: p), banc.site._attend
    try:
        banc.api.generer(banc.ident)
        banc.site._moteur_neuf()
    finally:
        banc.site._attend = vrai
    assert demandes == [True]
    debut = banc.api.TRAVAUX[banc.ident]['debut']
    assert banc.ouvre() == ('en cours', True)
    assert banc.api.TRAVAUX[banc.ident]['debut'] == debut  # le temps écoulé ne repart pas de zéro
    assert banc.ouvre() == ('en cours', True)  # si la page tombe ensuite : une seule reprise
    assert banc.ouvre() == ('erreur', False)


def test_le_temps_compte_depuis_la_demande_apres_une_chute(banc):
    banc.api.generer(banc.ident)
    debut = banc.api.TRAVAUX[banc.ident]['debut']
    banc.js.tombee = True  # rouverte de suite (api.js)
    assert banc.ouvre() == ('en cours', True)
    assert banc.api.TRAVAUX[banc.ident]['debut'] == debut
    (banc.dir / banc.site.REPRISES).unlink()
    assert banc.ouvre() == ('en cours', True)  # et encore après une seconde chute
    assert banc.api.TRAVAUX[banc.ident]['debut'] == debut


class _Arret(Exception):
    pass


def test_un_moteur_neuf_par_voix_reprend_les_phrases_deja_chantees(banc, monkeypatch, tmp_path):
    """iPhone : chaque phrase est gardée dès qu'elle est chantée ; la voix suivante, ou une page tombée, ne la rechante pas, et
    le son est celui d'un chant d'une traite."""
    import numpy as np
    from moteur import chant, projet
    site, chantees = banc.site, []

    def rend(job):
        chantees.append(job[2])
        if job[2] == 'chute':
            raise _Arret
        g = np.random.default_rng(len(job[2]) + ord(job[2][0]))
        return 0.1 + ord(job[2][0]) / 7, g.standard_normal(3000)
    monkeypatch.setattr(projet, '_rend_phrase', rend)
    monkeypatch.setattr(chant, 'phrases_ligne', lambda evts, *_: [((x,), 0.5, x) for x in evts])
    monkeypatch.setattr(site, '_attend', lambda p: p)
    monkeypatch.setattr(site, 'cede', lambda: None)
    stems = tmp_path / 'p' / 'stems'
    stems.parent.mkdir()
    monkeypatch.setattr(site, '_dans_stems', lambda ident, nom: (stems / nom).exists())
    for n in ('chargeStem', 'oublieStems', 'chante'):
        setattr(banc.js, n, lambda *a: None)

    def moteur_neuf():
        raise _Arret
    monkeypatch.setattr(site, '_moteur_neuf', moteur_neuf)
    monkeypatch.setattr(site, '_STEMS', [None])
    tmap = types.SimpleNamespace(total=20)
    taches = [{'nom': n, 'cle': n, 'evts': e, 'syl': None, 'p': {}, 'banque': 'albus', 'style': ''}
              for n, e in (('S1', ['a', 'b', 'a']), ('S2', ['a', 'b']), ('A', ['a', 'c']))]
    attendu = site.synthese_site(taches, tmap)  # ordinateur, d'une traite
    chantees.clear()
    banc.js.modeChant, site._STEMS[0] = True, stems
    stems.mkdir()
    (stems / (site.PHRASE + 'abime.npy')).write_bytes(b'')
    moteurs = 0
    while reste := [t for t in taches if not (stems / f"{t['cle']}.npy").exists()]:
        moteurs += 1
        with pytest.raises(_Arret):
            site.synthese_site(reste, tmap)
    assert chantees == ['a', 'b', 'c'] and moteurs == 2  # S2 n'a rien à chanter : même moteur que A
    for t in taches:
        assert np.array_equal(np.load(stems / f"{t['cle']}.npy"), attendu[t['nom']][1])
    # page tombée pendant la seconde phrase : la première est gardée ; un fichier coupé est rechanté
    chantees.clear()
    t = {**taches[0], 'cle': 'X', 'evts': ['d', 'chute']}
    with pytest.raises(_Arret):
        site.synthese_site([t], tmap)
    with pytest.raises(_Arret):
        site.synthese_site([t], tmap)
    assert chantees == ['d', 'chute', 'chute']
    max(stems.glob(site.PHRASE + '*'), key=lambda f: f.stat().st_mtime_ns).write_bytes(b'\x93NUMPY')
    with pytest.raises(_Arret):
        site.synthese_site([t], tmap)
    assert chantees[3:] == ['d', 'chute']
