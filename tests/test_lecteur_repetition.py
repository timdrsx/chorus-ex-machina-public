"""Fichiers du lecteur de répétition (chantier 11) : voix séparées, repère de temps, partition affichée, route."""
import json
import math
import zipfile

import numpy as np
import pytest

import api
from moteur import mixage, projet

SR = mixage.SR


def _note(pas, duree, plus='', texte=''):
    return (f'<note><pitch><step>{pas}</step><octave>4</octave></pitch><duration>{duree}</duration>'
            + (f'<notations>{plus}</notations>' if plus else '')
            + (f'<lyric number="1"><syllabic>single</syllabic><text>{texte}</text></lyric>' if texte else '') + '</note>')


def _silence(duree):
    return f'<note><rest/><duration>{duree}</duration></note>'


def _xml(voix):
    """voix : {nom: [mesures]}, 4/4, une division par noire, noire à 60 (une noire = une seconde)."""
    tete = ('<attributes><divisions>1</divisions><key><fifths>0</fifths></key><time><beats>4</beats>'
            '<beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>'
            '<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>60'
            '</per-minute></metronome></direction-type><sound tempo="60"/></direction>')
    parties = ''
    for i, mesures in enumerate(voix.values()):
        corps = ''
        for k, (attr, contenu) in enumerate(mesures):
            corps += f'<measure number="{k + 1}"{attr}>{tete if k == 0 else ""}{contenu}</measure>'
        parties += f'<part id="P{i + 1}">{corps}</part>'
    noms = ''.join(f'<score-part id="P{i + 1}"><part-name>{n}</part-name></score-part>' for i, n in enumerate(voix))
    return ('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>' + noms
            + '</part-list>' + parties + '</score-partwise>').encode('utf-8')


def _levee_reprise(pas):
    """Levée d'une noire, deux mesures répétées, ronde avec point d'orgue."""
    quatre = lambda t: ''.join(_note(pas, 1, texte=t) for _ in range(4))
    return [(' implicit="yes"', _note(pas, 1, texte='ô')),
            ('', '<barline location="left"><repeat direction="forward"/></barline>' + quatre('la')),
            ('', quatre('lu') + '<barline location="right"><repeat direction="backward"/></barline>'),
            ('', _note(pas, 4, '<fermata/>', 'men'))]


@pytest.fixture
def genere(tmp_path, monkeypatch):
    """Dépose une partition, règle, génère avec un faux chant (une sinusoïde par ligne) ; sons encodés gardés."""
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    monkeypatch.setattr(api, 'TACHE', lambda f: f())
    sons = []

    def encode(son, debit):
        sons.append((np.array(son), debit))
        return b'TRAMES'
    monkeypatch.setattr(mixage, '_encode', encode)
    monkeypatch.setattr(mixage.os, 'cpu_count', lambda: 1)  # sons gardés dans l'ordre des fichiers

    def synthese(taches, tmap, progres=None, coeurs=None, arret=None):
        n = int((tmap.total + 0.5) * SR)
        # longueurs et forces différentes d'une ligne à l'autre
        return {t['nom']: (t['cle'], (0.1 * (k + 1) * np.sin(np.arange(n - 1000 * k) * 0.03 * (k + 2)) ** 3)
                           .astype(np.float32)) for k, t in enumerate(taches)}
    monkeypatch.setattr(projet, 'synthese', synthese)

    def _genere(voix, **reglages):
        r = api.appelle('POST', '/api/projets', fichier=('Chant.musicxml', _xml(voix)))
        assert r.statut == 200, r.json
        ident = r.json['id']
        P = projet.Projet(ident)
        assert P.etat['statut'] == 'pret', P.etat
        P.maj_reglages(reglages)
        P.generer()
        assert projet.TRAVAUX[ident]['etat'] == 'fini', projet.TRAVAUX[ident]
        return projet.Projet(ident), sons
    return _genere


def _repere(P):
    r = api.appelle('GET', f'/api/projets/{P.id}/lecteur/repere.json')
    assert r.statut == 200 and r.type == 'application/json'
    return json.loads(r.chemin.read_text(encoding='utf-8'))


def _proche(a, b):
    assert len(a) == len(b), (a, b)
    assert all(abs(x - y) < 1e-3 for x, y in zip(a, b)), (a, b)


def test_repere_levee_reprise_point_d_orgue(genere):
    P, _ = genere({'Soprano': _levee_reprise('C'), 'Alto': _levee_reprise('A')}, points_orgue=2.0, metronome='decompte')
    rep = _repere(P)
    # quatre temps de décompte et 0,6 s avant la levée ; une noire = 1 s ; ronde finale doublée par le point d'orgue
    _proche([m['debut'] for m in rep['mesures']], [4.6, 5.6, 9.6, 13.6, 17.6, 21.6])
    _proche([m['fin'] for m in rep['mesures']], [5.6, 9.6, 13.6, 17.6, 21.6, 29.6])
    assert [m['passage'] for m in rep['mesures']] == [1, 1, 1, 2, 2, 1]
    assert [m['num'] for m in rep['mesures']][1:3] == [m['num'] for m in rep['mesures']][3:5]  # mêmes numéros imprimés
    _proche(rep['mesures'][0]['temps'], [4.6])
    _proche(rep['mesures'][3]['temps'], [13.6, 14.6, 15.6, 16.6])
    assert [v['nom'] for v in rep['voix']] == list(P.lignes())
    _proche([n[0] for n in rep['voix'][0]['notes']], [4.6] + [5.6 + k for k in range(16)] + [21.6])
    assert {n[2] for n in rep['voix'][0]['notes']} == {60} and {n[2] for n in rep['voix'][1]['notes']} == {69}
    # la partition affichée a les mêmes mesures, dans chaque partie
    part = api.appelle('GET', f'/api/projets/{P.id}/lecteur/partition.musicxml').chemin.read_text(encoding='utf-8')
    assert part.count('<measure ') == 2 * len(rep['mesures'])


def test_repere_introduction_sautee_et_ralenti(genere):
    vide = [('', _silence(4))] * 2
    voix = {'Soprano': vide + [('', _note('C', 4, texte='la'))] * 2}
    P, _ = genere(voix, metronome='aucun',
                  tempos=[{'mesure': 1, 'qpm': 60}, {'mesure': 4, 'qpm': 60, 'progressif': True, 'qpm_fin': 30}])
    rep = _repere(P)
    assert [m['debut'] for m in rep['mesures'][:2]] == [None, None] and rep['mesures'][0]['temps'] == []
    # sans décompte : 0,6 s ; puis 60 -> 30 sur quatre noires : 8 ln 2 secondes, 8 ln(4/3) à mi-chemin
    _proche([m['debut'] for m in rep['mesures'][2:]], [0.6, 4.6])
    _proche([rep['mesures'][3]['fin'], rep['mesures'][3]['temps'][2]],
            [4.6 + 8 * math.log(2), 4.6 + 8 * math.log(4 / 3)])


def test_somme_des_voix_egale_le_tutti(genere):
    P, sons = genere({'Soprano': _levee_reprise('C'), 'Alto': _levee_reprise('A'), 'Basse': _levee_reprise('E')},
                     metronome='aucun', sorties=['tutti'])
    rep = _repere(P)
    tutti = sons[0][0]
    voix = [s for s, debit in sons[1:]]
    assert tutti.shape[1] == 2 and len(voix) == 3 and all(v.shape == (len(tutti), 1) for v in voix)
    assert abs(rep['duree'] - len(tutti) / SR) < 1e-3
    assert max(np.abs(v).max() for v in voix) <= 0.9501
    for canal, signe in ((0, -1), (1, 1)):
        somme = sum(v[:, 0] / rep['facteur'] * (1 + signe * x['place']) / 2 * 0.6 for v, x in zip(voix, rep['voix']))
        # le Tutti est ramené sous 0,95 s'il déborde : même forme, à un facteur près
        k = float(somme @ tutti[:, canal] / (somme @ somme))
        assert np.abs(somme * k - tutti[:, canal]).max() < 1e-4 and k <= 1.0001


def test_un_seul_facteur_pour_toutes_les_voix(tmp_path, monkeypatch):
    sons = []
    monkeypatch.setattr(mixage, '_encode', lambda son, debit: sons.append(son) or b'')
    x = np.zeros(SR, np.float32)
    x[::100] = 1.0  # pics loin au-dessus du niveau moyen
    y = np.sin(np.arange(SR) * 0.1).astype(np.float32)
    r = {'voix': {'A': {'volume': 20}, 'B': {}}}
    facteur, voix = mixage.voix_separees({'A': x, 'B': y}, r, tmp_path, 'T')
    assert facteur < 1 and abs(np.abs(sons[0]).max() - 0.95) < 1e-3
    _, justes, _ = mixage._places({'A': x, 'B': y}, r)
    assert np.allclose(sons[1][:, 0], justes['B'] * facteur, atol=1e-6)


def test_hors_du_zip_des_pistes_et_efface_avec_elles(genere):
    P, _ = genere({'Soprano': _levee_reprise('C'), 'Alto': _levee_reprise('A')})
    g = P.etat['derniere_generation']
    assert g['lecteur'] is True and projet.TRAVAUX[P.id]['lecteur'] is True
    assert not any('voix-' in f or 'repere' in f for f in g['fichiers'])
    with zipfile.ZipFile(P.dir / 'pistes' / g['zip']) as z:
        assert set(z.namelist()) == set(g['fichiers']) | {'LISEZ-MOI.txt'}
    r = api.appelle('GET', f'/api/projets/{P.id}/lecteur/voix-1.mp3')
    assert r.statut == 200 and r.type == 'audio/mpeg'
    for nom in ('..', 'absent.mp3', '..%5Cetat.json', '..\\..\\etat.json'):
        assert api.appelle('GET', f'/api/projets/{P.id}/lecteur/{nom}').statut == 404
    assert api.appelle('DELETE', f'/api/projets/{P.id}/pistes').statut == 200
    assert api.appelle('GET', f'/api/projets/{P.id}/lecteur/repere.json').statut == 404


def test_voix_jouee_au_piano_signalee(genere):
    P, _ = genere({'Soprano': _levee_reprise('C'), 'Alto': _levee_reprise('A')}, seulement='Alto')
    assert {v['nom']: v['piano'] for v in _repere(P)['voix']} == {'Soprano': True, 'Alto': False}


def test_versions_lentes_dans_le_repere(genere):
    """La pause après un point d'orgue garde sa durée : une version lente n'est pas un simple étirement."""
    P, _ = genere({'Soprano': _levee_reprise('C')}, vitesses=[1.0, 0.5], metronome='decompte')
    rep = _repere(P)
    assert list(rep['lents']) == ['0.5'] and len(rep['lents']['0.5']) == len(rep['mesures']) + 1
    _proche(rep['lents']['0.5'], [0.6 + 2 * (m['debut'] - 0.6) for m in rep['mesures']]
            + [0.6 + 2 * (rep['mesures'][-1]['fin'] - 0.6)])
    d = P.depart()
    carte = P.carte(0.5, P.avance(0.5, d), d)
    assert abs(rep['lents']['0.5'][-1] - float(carte(carte.fin))) < 1e-3


def test_vitesse_lente_seule_sans_lecteur(genere):
    P, _ = genere({'Soprano': _levee_reprise('C')}, vitesses=[0.75])
    assert P.etat['derniere_generation']['lecteur'] is False
    assert api.appelle('GET', f'/api/projets/{P.id}/lecteur/repere.json').statut == 404
