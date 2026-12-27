"""Comptes de la durée annoncée avant de chanter (api.estimation, chantier 07b)."""
import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'appli'))

import api  # noqa: E402
from moteur import chant, projet  # noqa: E402


def _deux_voix():
    """essai.musicxml avec une seconde partie « Alto », la même ligne une octave plus bas."""
    import re
    x = (RACINE / 'site' / 'essais' / 'essai.musicxml').read_text(encoding='utf-8')
    partie = x[x.index('<part id="P1">'):x.index('</part>') + len('</part>')]
    alto = partie.replace('<part id="P1">', '<part id="P2">')
    alto = re.sub(r'<octave>(\d)</octave>', lambda m: f'<octave>{int(m.group(1)) - 1}</octave>', alto)
    x = x.replace('</score-part></part-list>', '</score-part><score-part id="P2"><part-name>Alto</part-name></score-part></part-list>')
    return x.replace('</part>', '</part>' + alto, 1).encode('utf-8')


def _projet(tmp_path, monkeypatch, deux_voix=False):
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    monkeypatch.setattr(api, 'TACHE', lambda f: f())  # lecture tout de suite, sans fil
    f = RACINE / 'site' / 'essais' / 'essai.musicxml'
    r = api.appelle('POST', '/api/projets', fichier=(f.name, _deux_voix() if deux_voix else f.read_bytes()))
    assert r.statut == 200, r.json
    ident = r.json['id']
    assert api.appelle('GET', f'/api/projets/{ident}').json['statut'] == 'pret'
    return ident


def test_estimation_compte_les_phrases_comme_la_generation(tmp_path, monkeypatch):
    ident = _projet(tmp_path, monkeypatch)
    e = api.appelle('GET', f'/api/projets/{ident}/estimation').json
    P = projet.Projet(ident)
    tmap, taches = P.taches(1.0)
    vues = {(t['banque'], t['style'], k) for t in taches for k, _, _ in chant.phrases_ligne(t['evts'], t['syl'], tmap, t['p'])}
    assert e['lignes'] == len(taches) > 0 and e['lignes_reprises'] == 0
    assert e['phrases'] == len(vues) > 0
    assert e['notes'] > e['phrases'] and e['secondes_chantees'] > 0 and e['duree_musique'] > 0
    assert e['fichiers'] == 2 * len(taches) + 1  # avec le chœur, seule, et le tutti


def test_ligne_deja_chantee_reprise_et_vitesse_lente_comptee(tmp_path, monkeypatch):
    ident = _projet(tmp_path, monkeypatch)
    P = projet.Projet(ident)
    _, taches = P.taches(1.0)
    (P.dir / 'stems').mkdir(exist_ok=True)
    np.save(P.dir / 'stems' / f"{taches[0]['cle']}.npy", np.zeros(4, np.float32))
    e = api.appelle('GET', f'/api/projets/{ident}/estimation').json
    assert e['lignes_reprises'] == 1 and e['lignes'] == len(taches) - 1
    api.appelle('PUT', f'/api/projets/{ident}/reglages', {'vitesses': [1, 0.75]})
    e2 = api.appelle('GET', f'/api/projets/{ident}/estimation').json
    assert e2['vitesses'] == 2 and e2['lignes'] == e['lignes'] + len(taches)
    assert e2['duree_musique'] > 2 * e['duree_musique']  # la version lente dure plus longtemps


def test_seulement_ma_voix_estimation_et_taches(tmp_path, monkeypatch):
    """Réglage 'seulement' (bêta du 2026-12-10) : une seule ligne chantée ; l'estimation donne aussi les comptes de
    toutes les lignes et de chaque ligne seule."""
    ident = _projet(tmp_path, monkeypatch, deux_voix=True)
    toutes = api.appelle('GET', f'/api/projets/{ident}/estimation').json
    assert toutes['seulement'] is None
    assert all(toutes['toutes'][k] == toutes[k] for k in ('lignes', 'phrases', 'notes', 'secondes_chantees', 'fichiers'))
    noms = list(toutes['par_ligne'])
    assert len(noms) >= 2
    for k in noms:
        assert toutes['par_ligne'][k]['lignes'] == 1
        assert toutes['par_ligne'][k]['fichiers'] == 2 + 1  # avec le chœur, seule, et le tutti
    assert sum(toutes['par_ligne'][k]['phrases'] for k in noms) >= toutes['phrases']
    api.appelle('PUT', f'/api/projets/{ident}/reglages', {'seulement': noms[1]})
    e = api.appelle('GET', f'/api/projets/{ident}/estimation').json
    assert e['seulement'] == noms[1] and e['lignes'] == 1
    assert e['phrases'] == toutes['par_ligne'][noms[1]]['phrases'] and e['toutes']['lignes'] == toutes['lignes']
    P = projet.Projet(ident)
    assert [t['nom'] for t in P.taches(1.0)[1]] == [noms[1]]
    assert len(P.taches(1.0, toutes=True)[1]) == len(noms)
    # un nom qui n'est plus une ligne ne compte pas : tout est chanté
    api.appelle('PUT', f'/api/projets/{ident}/reglages', {'seulement': 'Personne'})
    assert len(projet.Projet(ident).taches(1.0)[1]) == len(noms)


def test_seulement_ma_voix_generation_les_autres_au_piano(tmp_path, monkeypatch):
    """Une seule ligne chantée : ses fichiers seulement, les autres lignes au piano dans le chœur et le tutti."""
    from moteur import mixage
    ident = _projet(tmp_path, monkeypatch, deux_voix=True)
    P = projet.Projet(ident)
    noms = list(P.lignes())
    P.maj_reglages({'seulement': noms[0]})
    chantees = []

    def synthese(taches, tmap, progres=None, coeurs=None, arret=None):
        chantees.extend(t['nom'] for t in taches)
        return {t['nom']: (t['cle'], np.full(int(tmap.total * chant.SR) + 10, 0.1, np.float32)) for t in taches}
    ecrits = {}
    monkeypatch.setattr(projet, 'synthese', synthese)
    monkeypatch.setattr(mixage, 'mp3', lambda f, g, d=None, debit=160, etiquette=b'', ecrit=None: ecrits.__setitem__(f.name, (g, d, etiquette)))
    # les MP3 ne sont pas écrits (mp3 remplacé) : le zip n'a rien à prendre
    monkeypatch.setattr(projet.zipfile.ZipFile, 'write', lambda self, *a, **k: None)
    P.generer()
    assert projet.TRAVAUX[P.id]['etat'] == 'fini', projet.TRAVAUX[P.id]['message']
    assert chantees == [noms[0]]
    assert set(projet.TRAVAUX[P.id]['fichiers']) == set(ecrits)
    assert all(noms[0] in f or 'Tutti' in f for f in ecrits), ecrits.keys()
    assert not any(n in f for f in ecrits for n in noms[1:])
    tutti = next(v for f, v in ecrits.items() if 'Tutti' in f)
    seule = next(v for f, v in ecrits.items() if '(seule)' in f)
    assert np.abs(tutti[0] - tutti[1]).max() > 0  # le piano des autres, placé dans la stéréo
    assert np.abs(seule[0]).max() > 0
