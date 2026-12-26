"""Place prise par les partitions et ménage (api.place, api.purge_pistes, api.supprime) : écran « Place sur l'appareil »."""
import json

import pytest

import api
from moteur import projet


@pytest.fixture
def racine(tmp_path, monkeypatch):
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    monkeypatch.setattr(api, 'LECTURES', {})
    monkeypatch.setattr(api, '_LUES', {})
    monkeypatch.setattr(api, 'TRAVAUX', {})
    return tmp_path


def pose(racine, ident, parent=None, parties=(), **tailles):
    d = racine / ident
    d.mkdir()
    (d / 'etat.json').write_text(json.dumps({'id': ident, 'titre': ident, 'statut': 'pret', 'parent': parent,
                                             'parties': [{'id': x} for x in parties],
                                             'derniere_generation': {'fichiers': []}}), encoding='utf-8')
    for sous, n in tailles.items():
        (d / sous / 'dedans').mkdir(parents=True)
        (d / sous / 'dedans' / 'f').write_bytes(b'x' * n)


def test_place_pistes_et_menage(racine):
    pose(racine, 'messe', parties=['messe-p1'], pages=500, pistes=1000)
    pose(racine, 'messe-p1', parent='messe', stems=3000, pistes=200)
    pose(racine, 'chant', historique=70)
    r = api.place()
    assert set(r['projets']) == {'messe', 'chant'}  # les parties comptent avec la partition entière
    assert r['pistes'] == {'messe': 4200, 'chant': 0}
    assert r['total'] == sum(r['projets'].values()) == sum(f.stat().st_size for f in racine.rglob('*') if f.is_file())

    assert api.purge_pistes('messe')['liberes'] >= 4200
    apres = api.place()
    assert apres['pistes'] == {'messe': 0, 'chant': 0}
    assert apres['projets']['chant'] == r['projets']['chant'] and apres['projets']['messe'] >= 500

    api.supprime('messe')
    assert set(api.place()['projets']) == {'chant'} and [d.name for d in racine.iterdir()] == ['chant']


def test_calcul_en_cours_refuse(racine):
    pose(racine, 'chant', pistes=10)
    api.TRAVAUX['chant'] = {'etat': 'en cours'}
    for f in (api.purge_pistes, api.supprime):
        with pytest.raises(api.Erreur):
            f('chant')
    assert api.place()['pistes'] == {'chant': 10}
