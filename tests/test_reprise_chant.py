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
    js = types.SimpleNamespace(peuDeMemoire=lambda: js.peu, synchronise=lambda: None, peu=False, modeChant=False)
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
