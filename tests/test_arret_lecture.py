"""Supprimer une partition pendant sa lecture (api.supprime) : la lecture s'arrête à son prochain pas, tout est effacé et
rien ne repart à l'ouverture suivante du site."""
import types

import numpy as np
import pytest

import api
from moteur import cession, projet


@pytest.fixture
def site(tmp_path, monkeypatch):
    taches = []
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    monkeypatch.setattr(api, 'REPRISE', True)
    monkeypatch.setattr(api, 'TACHE', taches.append)
    monkeypatch.setattr(api, 'DORT', lambda s: None)
    monkeypatch.setattr(api, 'LECTURES', {})
    monkeypatch.setattr(api, '_LUES', {})
    monkeypatch.setattr(api.garde, 'examine', lambda nom, data: {'pages': 1, 'scans': 1})
    yield types.SimpleNamespace(taches=taches, racine=tmp_path)
    assert cession.ARRET[0] is None and not api._verrou_lecture.locked()


def absente(ident):
    with pytest.raises(api.Erreur) as e:
        api.charge(ident)
    return e.value.status_code == 404


def test_supprimee_pendant_la_lecture(site, monkeypatch):
    a = api.depose(('un.pdf', b'%PDF-1'))['id']
    pas = []

    def lit(self, corrige):
        self._progres_lecture('Lecture du scan : page 1 sur 9')
        assert api.supprime(a) == {'ok': True}
        assert absente(a) and api.projets() == []  # disparue tout de suite
        pas.append('avant')
        try:
            self._progres_lecture('Lecture du scan : page 2 sur 9')
        except Exception:  # noqa: BLE001 - les « au pire » du moteur ne rattrapent pas l'arrêt
            pass
        pas.append('après')
    monkeypatch.setattr(projet.Projet, '_lit', lit)
    site.taches[0]()
    assert pas == ['avant'] and list(site.racine.iterdir()) == [] and not api.LECTURES and not api._LUES
    # le même fichier redéposé est lu à neuf
    assert api.depose(('un.pdf', b'%PDF-1'))['id'] and len(site.taches) == 2


def test_redepose_avant_la_fin_de_l_arret(site):
    a = api.depose(('un.pdf', b'%PDF-1'))['id']
    api.supprime(a)
    b = api.depose(('un.pdf', b'%PDF-1'))['id']
    assert b != a and len(site.taches) == 2
    site.taches[0]()
    assert absente(a) and api.charge(b).etat['statut'] == 'lecture'


def test_supprimee_en_attente(site, monkeypatch):
    """Une lecture qui attend son tour s'arrête sans attendre la fin de l'autre."""
    a = api.depose(('un.pdf', b'%PDF-1'))['id']
    monkeypatch.setattr(projet.Projet, 'lire', lambda self, **k: pytest.fail('lue'))
    tours = []

    def dort(s):
        tours.append(s)
        assert len(tours) < 5
        if len(tours) == 1:
            api.supprime(a)
    monkeypatch.setattr(api, 'DORT', dort)
    with api._verrou_lecture:
        site.taches[0]()
    assert list(site.racine.iterdir()) == [] and not api.LECTURES


def test_supprimee_puis_site_ferme(site):
    """Onglet fermé avant la fin de l'arrêt : à l'ouverture suivante, la lecture ne repart pas."""
    a = api.depose(('un.pdf', b'%PDF-1'))['id']
    (site.racine / f'{a}-p1').mkdir()
    api.supprime(a)
    api.LECTURES.clear()
    api._LUES.clear()
    assert absente(a) and len(site.taches) == 1 and list(site.racine.iterdir()) == []


def test_parties_de_la_partition_supprimee(site, monkeypatch):
    """Messe supprimée pendant la préparation de ses parties : aucune partie ne reste."""
    a = api.depose(('messe.pdf', b'%PDF-1'))['id']
    lues = []

    def lit(self, corrige):
        if self.etat.get('parent'):
            lues.append(self.id)
            api.supprime(a)
            assert absente(self.id)
            raise ValueError('partie illisible')
        self.etat['parties'] = [{'nom': 'Kyrie', 'de': 1, 'a': 2}, {'nom': 'Gloria', 'de': 3, 'a': 4}]
        self._cree_parties()
    monkeypatch.setattr(projet.Projet, '_lit', lit)
    site.taches[0]()
    assert lues == [f'{a}-p1'] and list(site.racine.iterdir()) == []


def test_arret_au_milieu_d_une_page(monkeypatch):
    """Nettoyage d'une page (une quinzaine de secondes sur le site) : l'arrêt n'attend pas la page suivante."""
    from moteur import nettoyage

    def arrete():
        raise cession.LectureArretee
    monkeypatch.setattr(cession, 'actif', lambda: True)
    monkeypatch.setattr(cession, 'ARRET', [arrete])
    with pytest.raises(cession.LectureArretee):
        nettoyage._debruite(np.full((400, 40), 255, np.uint8))


def test_generation_en_cours_reste_refusee(site, monkeypatch):
    a = api.depose(('un.pdf', b'%PDF-1'))['id']
    api.LECTURES.clear()
    api._LUES.clear()
    monkeypatch.setitem(api.TRAVAUX, a, {'etat': 'en cours'})
    with pytest.raises(api.Erreur) as e:
        api.supprime(a)
    assert e.value.status_code == 409 and (site.racine / a).exists()
