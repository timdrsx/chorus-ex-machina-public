"""« Pièges connus » du projet et règles de méthode qui se vérifient sans la base : types des positions (pas de
NumPy), partage réglage / contrôle stable et indépendant du séparateur, références `lettres_ref.npz` et
`formes_ref.npz` présentes et chargées telles quelles (jamais reconstruites ailleurs que sous Windows)."""
import json
from collections import Counter
from fractions import Fraction as F
from pathlib import Path

import numpy as np
import pytest

import graveur as G
from conftest import RACINE
from jeux import controle, jeu
from test_lecteur_glyphes import piece


# --- positions sans NumPy ------------------------------------------------------------------------
def _numpy_dans(x, chemin='modele'):
    if isinstance(x, np.generic) or isinstance(x, np.ndarray):
        return [f'{chemin} : {type(x).__name__}']
    if isinstance(x, dict):
        return [e for k, v in x.items() for e in _numpy_dans(v, f'{chemin}[{k!r}]')]
    if isinstance(x, (list, tuple, set)):
        return [e for i, v in enumerate(x) for e in _numpy_dans(v, f'{chemin}[{i}]')]
    return []


@pytest.mark.parametrize('saveur', ['smufl', 'sonata_windows', 'musescore2'])
def test_modele_sans_valeur_numpy(lire, saveur):
    # « Une valeur NumPy dans une position casse des tests `is False` : toujours convertir avec float() »
    m = lire(piece(saveur))
    assert _numpy_dans(m) == []
    assert all(isinstance(n['t'], F) and isinstance(n['dur'], F) and type(n['pitch']) is int
               for p in m['portees'] for n in p['notes'])


def test_fiabilite_est_un_float_python(lire):
    from moteur import vectoriel
    f = vectoriel.fiabilite(lire(piece('smufl')))
    assert type(f) is float and f == 1.0


# --- partage réglage / contrôle --------------------------------------------------------------------
def test_partage_fige():
    # le partage ne doit jamais bouger : un chant passé du contrôle au réglage fausserait toutes les mesures
    assert [jeu(f'base/{c}/z.pdf') for c in 'ABCDEFGH'] == \
        ['reglage', 'controle', 'reglage', 'controle', 'reglage', 'controle', 'reglage', 'reglage']


def test_partage_independant_du_separateur():
    for c in ('A', 'E', '0. ORDINAIRES/Kyrie', 'Noël/Il est né'):
        f = f'base/{c}/partition.pdf'
        assert jeu(f) == jeu(f.replace('/', '\\'))


def test_partage_par_chant_et_environ_un_quart():
    # deux fichiers d'un même chant (dossier) sont du même côté ; environ un quart des chants au contrôle
    assert all(jeu(f'base/chant {i}/a.pdf') == jeu(f'base/chant {i}/b.mscz')
               for i in range(100))
    c = Counter(controle(f'base/chant {i}/a.pdf') for i in range(400))
    assert 0.18 < c[True] / 400 < 0.32


def test_partage_conforme_aux_resultats_enregistres():
    """Les résultats d'essais enregistrés (hors git) portent le jeu de chaque fichier : le partage n'a pas bougé."""
    f = RACINE / 'essais' / 'eval_vect_avant.json'
    if not f.exists():
        pytest.skip('essais/eval_vect_avant.json absent (résultat d\'essai, hors git) : rien à comparer')
    res = json.load(open(f, encoding='utf-8'))
    assert res and all(jeu(x['f']) == x['jeu'] for x in res)


# --- références intégrées au dépôt ------------------------------------------------------------------
def test_lettres_ref_chargee_sans_reconstruction(monkeypatch):
    from moteur import lettres
    assert lettres.REF.exists(), 'appli/moteur/lettres_ref.npz manque (il est dans git)'

    def interdit(*_a, **_k):
        raise AssertionError('lettres_ref.npz reconstruit : il se régénère avec des polices Windows seulement')
    monkeypatch.setattr(lettres.Bibliotheque, 'construit', classmethod(interdit))
    monkeypatch.setattr(lettres, '_BIB', [])
    bib = lettres.bibliotheque()
    # plus d'entrées que les 7 polices de MuPDF n'en donnent (2 par lettre et par police, droite et penchée) :
    # la référence a bien été faite avec les polices de Windows
    assert len(bib.ch) > 2 * 7 * len(lettres.LETTRES)


def test_formes_ref_chargee():
    from moteur import formes
    assert formes.REF.exists(), 'appli/moteur/formes_ref.npz manque (il est dans git)'
    bib = formes.bibliotheque()
    assert len(bib.codes) > 0


def test_references_suivies_par_git():
    gi = (RACINE / '.gitignore').read_text(encoding='utf-8')
    for f in ('appli/moteur/formes_ref.npz', 'appli/moteur/lettres_ref.npz', 'appli/moteur/lettres_langue.json',
              'appli/moteur/langue_ngrammes.json'):
        assert f'!{f}' in gi and Path(RACINE / f).exists()
