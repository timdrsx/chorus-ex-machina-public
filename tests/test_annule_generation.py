"""Annuler la génération des pistes (api.annule_generation) : le calcul s'arrête vraiment, elle ne repart pas toute seule,
et les pistes d'avant restent tant que les nouvelles ne sont pas mixées."""
import multiprocessing
import subprocess
import sys
import time

import numpy as np
import pytest

import api
from moteur import cession, mixage, projet, synthese_externe
from test_lecteur_repetition import _levee_reprise, _xml


@pytest.fixture
def chant(tmp_path, monkeypatch):
    """Projet lu, chant et MP3 factices ; la génération passe par api.appelle, dans la même tâche."""
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    monkeypatch.setattr(api, 'TACHE', lambda f: f())
    monkeypatch.setattr(api, 'REPRISE', True)
    monkeypatch.setattr(mixage, '_encode', lambda son, debit: b'TRAMES')
    monkeypatch.setattr(projet, 'synthese', _chante)
    ident = api.appelle('POST', '/api/projets',
                        fichier=('Chant.musicxml', _xml({'Soprano': _levee_reprise('C'), 'Alto': _levee_reprise('A')}))).json['id']
    yield ident
    projet.TRAVAUX.pop(ident, None)


def _chante(taches, tmap, progres=None, coeurs=None, arret=None):
    out = {}
    for t in taches:
        progres(t['nom'], 1.0)
        out[t['nom']] = (t['cle'], np.full(int((tmap.total + 0.5) * mixage.SR), 0.1, np.float32))
    return out


def _annule(ident):
    return api.appelle('DELETE', f'/api/projets/{ident}/travail')


def _genere(ident):
    assert api.appelle('POST', f'/api/projets/{ident}/generer').statut == 200


def _annule_au_chant(ident, monkeypatch, suite=None):
    def synthese(taches, tmap, progres=None, coeurs=None, arret=None):
        progres(taches[0]['nom'], 0.1)
        assert _annule(ident).statut == 200
        assert api.travail(ident)['annule']  # « Arrêt en cours… »
        assert 'generation_demandee' not in projet.Projet(ident).etat  # onglet fermé maintenant : rien ne repart
        progres(taches[0]['nom'], 0.2)
        pytest.fail('le chant continue')
    monkeypatch.setattr(projet, 'synthese', synthese)
    _genere(ident)
    monkeypatch.setattr(projet, 'synthese', _chante)


def test_annulee_pendant_le_chant_puis_relancee(chant, monkeypatch):
    _annule_au_chant(chant, monkeypatch)
    assert api.travail(chant) == {'etat': 'aucun'}
    projet.TRAVAUX.clear()  # site rouvert
    assert api.travail(chant) == {'etat': 'aucun'}
    _genere(chant)
    assert api.travail(chant)['etat'] == 'fini'


def test_les_pistes_d_avant_restent(chant, monkeypatch):
    _genere(chant)
    avant = api.travail(chant)['fichiers']
    P = projet.Projet(chant)
    P.maj_reglages({'qpm': 77, 'qualite': 10})
    for f in (P.dir / 'stems').iterdir():
        f.unlink()
    _annule_au_chant(chant, monkeypatch)
    j = api.travail(chant)
    assert j['etat'] == 'fini' and j['fichiers'] == avant
    assert all((P.dir / 'pistes' / f).exists() for f in avant)


def test_annulee_pendant_le_mixage(chant, monkeypatch):
    """Pistes à moitié écrites : aucune ne reste, ni la liste de celles d'avant."""
    _genere(chant)
    monkeypatch.setattr(mixage, '_encode', lambda son, debit: (_annule(chant), b'TRAMES')[1])
    _genere(chant)
    assert api.travail(chant) == {'etat': 'aucun'}
    assert not (projet.Projet(chant).dir / 'pistes').exists()


def test_annulee_avant_de_commencer(chant, monkeypatch):
    taches = []
    monkeypatch.setattr(api, 'TACHE', taches.append)
    _genere(chant)
    assert _annule(chant).statut == 200
    taches[0]()
    assert api.travail(chant) == {'etat': 'aucun'}


def test_rien_a_annuler(chant):
    assert _annule(chant).statut == 409


def _dort(job):
    time.sleep(job)
    return 0.0, None


def _arret_apres(s):
    fin = time.monotonic() + s

    def arret():
        if time.monotonic() > fin:
            raise cession.GenerationArretee
    return arret


def test_les_processus_s_arretent_sans_finir_leur_phrase(monkeypatch):
    monkeypatch.setattr(projet, '_rend_phrase', _dort)
    t = time.monotonic()
    with pytest.raises(cession.GenerationArretee):
        projet.rend_phrases({k: 20 for k in range(4)}, list(range(4)), 2, lambda k, r: None, _arret_apres(3))
    while multiprocessing.active_children() and time.monotonic() - t < 12:
        time.sleep(0.1)
    assert not multiprocessing.active_children()  # aucun ne continue en arrière-plan


@pytest.mark.skipif('ARM64' in sys.version, reason='déjà en ARM64 : pas d\'interpréteur externe')
def test_l_interpreteur_externe_s_arrete(monkeypatch, tmp_path):
    (tmp_path / 'interpreteur.txt').write_text(sys.executable, encoding='utf-8')
    monkeypatch.setattr(synthese_externe, 'DOSSIER', tmp_path)
    monkeypatch.setattr(synthese_externe, 'DOSSIER_WSL', tmp_path / 'absent')
    monkeypatch.delenv('CHORUS_SYNTHESE_EXTERNE', raising=False)
    monkeypatch.setenv('CHORUS_RELAIS_ESSAI', 'attend')
    tues, codes = [], []

    class Programme(subprocess.Popen):
        def wait(self, timeout=None):  # machine chargée : Python peut mettre plus de 15 s à démarrer
            codes.append(super().wait(timeout and 120))
            return codes[-1]

        def kill(self):
            tues.append(1)
            super().kill()
    monkeypatch.setattr(synthese_externe.subprocess, 'Popen', Programme)
    with pytest.raises(cession.GenerationArretee):
        synthese_externe.rend({'a': 'a'}, ['a'], 1, lambda k: None, arret=_arret_apres(1))
    assert not tues and set(codes) == {4}  # arrêté de lui-même, pas tué
