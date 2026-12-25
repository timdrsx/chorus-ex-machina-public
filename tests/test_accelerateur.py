"""Chantier H : choix du fournisseur d'onnxruntime (accelerateur.py) et synthèse dans un autre interpréteur
(synthese_externe.py). Rien ne doit changer sur une machine sans carte graphique ni Python ARM64, et tout accélérateur
qui échoue doit laisser la place au processeur."""
import sys

import numpy as np
import pytest

from moteur import accelerateur, projet, synthese_externe


@pytest.fixture(autouse=True)
def _sans_wsl(monkeypatch, tmp_path_factory):
    """Le Python de WSL (.venv-wsl) de cette machine ne doit pas prendre la main dans les tests du relais."""
    monkeypatch.setattr(synthese_externe, 'DOSSIER_WSL', tmp_path_factory.mktemp('wsl') / 'absent')


class FausseSession:
    """Session onnxruntime factice : providers donnés ; run échoue si echoue."""

    def __init__(self, providers, echoue=False):
        self.providers, self.echoue, self.options_recues = providers, echoue, []

    def get_providers(self):
        return self.providers

    def run(self, noms, feed, options=None):
        self.options_recues.append(options)
        if self.echoue:
            raise RuntimeError('carte perdue')
        return [self.providers[0]]


@pytest.fixture
def fausses_sessions(monkeypatch):
    creees = []

    def _session(chemin, so, providers):
        s = FausseSession(providers, echoue=providers[0] == accelerateur.DML)
        creees.append(s)
        return s
    monkeypatch.setattr(accelerateur, '_session', _session)
    return creees


def test_sans_carte_le_processeur(monkeypatch, fausses_sessions):
    monkeypatch.setattr(accelerateur.ort, 'get_available_providers', lambda: [accelerateur.CPU])
    monkeypatch.delenv('CHORUS_ACCELERATEUR', raising=False)
    s = accelerateur.session('m.onnx', None, 'acoustique')
    assert s.get_providers() == [accelerateur.CPU]


def test_carte_seulement_pour_les_roles_retenus(monkeypatch, fausses_sessions):
    monkeypatch.setattr(accelerateur.ort, 'get_available_providers', lambda: [accelerateur.DML, accelerateur.CPU])
    monkeypatch.delenv('CHORUS_ACCELERATEUR', raising=False)
    monkeypatch.delenv('CHORUS_CARTE_MODELES', raising=False)
    assert accelerateur.session('m.onnx', None, 'acoustique').get_providers() == [accelerateur.CPU]  # défaut
    monkeypatch.setenv('CHORUS_CARTE_MODELES', 'acoustique,ppocr')
    assert accelerateur.session('m.onnx', None, 'acoustique').get_providers()[0] == accelerateur.DML
    assert accelerateur.session('m.onnx', None, 'vocodeur').get_providers() == [accelerateur.CPU]
    monkeypatch.setenv('CHORUS_ACCELERATEUR', 'cpu')
    assert accelerateur.session('m.onnx', None, 'acoustique').get_providers() == [accelerateur.CPU]


def test_la_carte_qui_echoue_rend_la_main_au_processeur(monkeypatch, fausses_sessions):
    monkeypatch.setattr(accelerateur.ort, 'get_available_providers', lambda: [accelerateur.DML, accelerateur.CPU])
    monkeypatch.delenv('CHORUS_ACCELERATEUR', raising=False)
    monkeypatch.setenv('CHORUS_CARTE_MODELES', 'acoustique')
    s = accelerateur.session('m.onnx', None, 'acoustique')
    assert s.run(['mel'], {}, 'options') == [accelerateur.CPU]
    # sur la carte, les options d'appel du moteur (arène « cpu:0 ») ne sont pas transmises
    assert fausses_sessions[0].options_recues == [None]
    assert s.run(['mel'], {}) == [accelerateur.CPU]  # reste sur le processeur ensuite
    assert len(fausses_sessions) == 2


def test_carte_refusee_a_la_creation(monkeypatch):
    monkeypatch.setattr(accelerateur.ort, 'get_available_providers', lambda: [accelerateur.DML, accelerateur.CPU])
    monkeypatch.delenv('CHORUS_ACCELERATEUR', raising=False)
    monkeypatch.setenv('CHORUS_CARTE_MODELES', 'acoustique')

    def _session(chemin, so, providers):
        if providers[0] == accelerateur.DML:
            raise RuntimeError('modèle refusé')
        return FausseSession(providers)
    monkeypatch.setattr(accelerateur, '_session', _session)
    assert accelerateur.session('m.onnx', None, 'acoustique').get_providers() == [accelerateur.CPU]


def test_pas_d_interpreteur_externe_sans_dossier(monkeypatch, tmp_path):
    monkeypatch.setattr(synthese_externe, 'DOSSIER', tmp_path / 'absent')
    assert synthese_externe.interpreteur() is None
    assert synthese_externe.rend({}, [], None, lambda k: None) is None


def test_interpreteur_externe_desactivable(monkeypatch, tmp_path):
    (tmp_path / 'interpreteur.txt').write_text(sys.executable, encoding='utf-8')
    monkeypatch.setattr(synthese_externe, 'DOSSIER', tmp_path)
    monkeypatch.setenv('CHORUS_SYNTHESE_EXTERNE', '0')
    assert synthese_externe.interpreteur() is None


@pytest.mark.skipif('ARM64' in sys.version, reason='déjà en ARM64 : pas d\'interpréteur externe')
def test_interpreteur_externe_qui_echoue_laisse_la_synthese_a_l_appli(monkeypatch, tmp_path):
    """Un interpréteur externe cassé (ici : un python qui sort en erreur) ne bloque pas la synthèse."""
    faux = tmp_path / 'faux.cmd'
    faux.write_text('@exit /b 3\n', encoding='utf-8')
    (tmp_path / 'interpreteur.txt').write_text(str(faux), encoding='utf-8')
    monkeypatch.setattr(synthese_externe, 'DOSSIER', tmp_path)
    monkeypatch.delenv('CHORUS_SYNTHESE_EXTERNE', raising=False)
    assert synthese_externe.interpreteur() is not None
    assert synthese_externe.rend({'a': None}, ['a'], None, lambda k: None) is None

    rendues = []

    def rend_phrases(a_rendre, ordre, coeurs, fait, arret=None):
        for k in ordre:
            rendues.append(k)
            fait(k, (0.0, np.zeros(10, np.float32)))
    monkeypatch.setattr(projet, 'rend_phrases', rend_phrases)
    monkeypatch.setattr(projet.chant, 'phrases_ligne', lambda evts, syl, tmap, p: [('k1', 0.5, [{'t0': 0, 't1': 1}])])
    monkeypatch.setattr(projet.chant, 'assemble', lambda rendus, cles, tmap: np.ones(3, np.float32))
    t = {'nom': 'S', 'cle': 'c', 'evts': [], 'syl': [], 'p': {}, 'banque': 'b', 'style': 's'}
    out = projet.synthese([t], None)
    assert rendues == [('b', 's', 'k1')] and out['S'][0] == 'c'


@pytest.mark.skipif('ARM64' in sys.version, reason='déjà en ARM64 : pas d\'interpréteur externe')
def test_le_relais_rend_les_phrases_de_l_interpreteur_externe(monkeypatch, tmp_path):
    """Protocole complet avec ce même interpréteur comme « externe » : les phrases rendues dans l'autre processus
    reviennent, chacune sous sa clé, et la progression est signalée phrase par phrase."""
    (tmp_path / 'interpreteur.txt').write_text(sys.executable, encoding='utf-8')
    monkeypatch.setattr(synthese_externe, 'DOSSIER', tmp_path)
    monkeypatch.delenv('CHORUS_SYNTHESE_EXTERNE', raising=False)
    monkeypatch.setenv('CHORUS_RELAIS_ESSAI', '1')
    ordre = [('b', 's', 'k1'), ('b', 's', 'k2')]
    faits = []
    out = synthese_externe.rend({k: k for k in ordre}, ordre, 1, faits.append)
    assert out is not None and sorted(faits) == sorted(ordre)
    assert {k: (t0, list(son)) for k, (t0, son) in out.items()} == {k: (1.5, [len(k[2])]) for k in ordre}


def test_chemins_vus_de_wsl():
    assert synthese_externe.chemin_wsl(r'C:\Users\a b\appli') == '/mnt/c/Users/a b/appli'
    assert synthese_externe.chemin_wsl(r'D:\x') == '/mnt/d/x'


def _faux_wsl(monkeypatch, tmp_path):
    d = tmp_path / '.venv-wsl'
    d.mkdir()
    (d / 'interpreteur.txt').write_text('/opt/chorus/venv/bin/python\n', encoding='utf-8')
    (d / 'distribution.txt').write_text('Ubuntu', encoding='utf-8')
    (d / 'voix.txt').write_text('/opt/chorus/voix', encoding='utf-8')
    monkeypatch.setattr(synthese_externe, 'DOSSIER_WSL', d)
    monkeypatch.setattr(synthese_externe.os, 'name', 'nt')
    monkeypatch.setattr(synthese_externe.shutil, 'which', lambda n: r'C:\Windows\system32\wsl.exe')
    for k in ('CHORUS_SYNTHESE_EXTERNE', 'CHORUS_WSL'):
        monkeypatch.delenv(k, raising=False)
    return d


def test_interpreteur_wsl_lance_le_python_linux_dans_appli(monkeypatch, tmp_path):
    """WSL ne transmet pas l'environnement de Windows : PYTHONPATH et les CHORUS_* passent par env, sur la ligne de
    commande ; l'échange de fichiers se fait dans le projet (pas %TEMP%, virtualisé pour les applis empaquetées)."""
    d = _faux_wsl(monkeypatch, tmp_path)
    monkeypatch.setenv('CHORUS_CARTE_MODELES', 'acoustique')
    prefixe, echange = synthese_externe.interpreteur_wsl()
    appli = synthese_externe.chemin_wsl(synthese_externe.APPLI)
    assert prefixe[:7] == [r'C:\Windows\system32\wsl.exe', '-d', 'Ubuntu', '--cd', appli, '--exec', 'env']
    assert prefixe[-1] == '/opt/chorus/venv/bin/python'
    assert f'PYTHONPATH={appli}' in prefixe and 'CHORUS_CARTE_MODELES=acoustique' in prefixe
    assert 'CHORUS_VOIX=/opt/chorus/voix' in prefixe  # voix copiées sur le disque de Linux
    assert echange == d / 'echanges'


def test_wsl_passe_avant_le_python_arm64_de_windows(monkeypatch, tmp_path):
    _faux_wsl(monkeypatch, tmp_path)
    arm = tmp_path / 'arm'
    arm.mkdir()
    (arm / 'interpreteur.txt').write_text(sys.executable, encoding='utf-8')
    monkeypatch.setattr(synthese_externe, 'DOSSIER', arm)
    assert synthese_externe._commande()[0][-1] == '/opt/chorus/venv/bin/python'
    monkeypatch.setenv('CHORUS_WSL', '0')
    assert synthese_externe.interpreteur_wsl() is None
    monkeypatch.setenv('CHORUS_SYNTHESE_EXTERNE', '0')
    assert synthese_externe._commande() is None


def test_chaque_processus_de_synthese_a_son_propre_hasard():
    """Sous Linux (WSL), les processus de calcul naissent par fork avec l'état du hasard de numpy de leur parent :
    sans graine neuve, tous tireraient le même bruit de vocodeur (chant.VocodeurParMorceaux)."""
    tirages = []
    for _ in range(2):
        np.random.seed(0)  # même état hérité
        projet._init_synthese(1)
        tirages.append(int(np.random.randint(2 ** 31)))
    assert tirages[0] != tirages[1]


def test_l_organisation_de_l_appli_s_impose_a_l_interpreteur_externe(monkeypatch, tmp_path):
    """La machine virtuelle de WSL voit la moitié de la mémoire et compte mal les cœurs : l'interpréteur externe
    prend l'organisation (processus, fils) calculée par l'appli."""
    import pickle
    monkeypatch.setattr(projet, 'organisation', projet.organisation)  # rétabli après le test
    vu = []

    def rend_phrases(a_rendre, ordre, coeurs, fait, arret=None):
        vu.append(projet.organisation(coeurs))
        for k in ordre:
            fait(k, (0.0, np.zeros(2, np.float32)))
    monkeypatch.setattr(projet, 'rend_phrases', rend_phrases)
    monkeypatch.delenv('CHORUS_RELAIS_ESSAI', raising=False)
    entree, sortie = tmp_path / 'e.pkl', tmp_path / 's.pkl'
    entree.write_bytes(pickle.dumps({'a_rendre': {'k': None}, 'ordre': ['k'], 'coeurs': None,
                                     'organisation': (5, 3)}))
    synthese_externe._main(str(entree), str(sortie))
    assert vu == [(5, 3)] and list(pickle.loads(sortie.read_bytes())) == [0]


@pytest.mark.parametrize('coeurs, go, attendu', [
    (8, 31.9, (6, 1)),    # Ryzen 7 5700X3D, 32 Go : comme avant le chantier H
    (4, 16, (4, 1)),      # chantier 02 : des processus d'un fil
    (12, 63.6, (12, 1)),  # Snapdragon X Elite, 64 Go : tous les cœurs
    (12, 16, (6, 2)),     # peu de mémoire : 6 processus, les cœurs restants en fils
])
def test_organisation_de_la_synthese(monkeypatch, coeurs, go, attendu):
    monkeypatch.setattr(projet, 'coeurs_physiques', lambda: coeurs)
    monkeypatch.setattr(projet, 'processus_max',
                        lambda: max(projet.PROCESSUS_MAX, int(go // projet.GO_PAR_PROCESSUS)))
    assert projet.organisation() == attendu


def test_coeurs_physiques_plausibles():
    import os
    assert 1 <= projet.coeurs_physiques() <= (os.cpu_count() or 1)
    assert projet.processus_max() >= projet.PROCESSUS_MAX


@pytest.mark.skipif(sys.platform != 'win32', reason='côté Windows de WSL (chemins Windows)')
def test_homr_de_wsl(monkeypatch, tmp_path):
    """homr x64 peut être arrêté par Smart App Control (shapely._geos refusé) : celui de WSL passe devant, la page
    lui est donnée par son chemin Linux ; un programme désigné (homr2, bancs) reste celui de Windows."""
    from moteur import lecture
    d = _faux_wsl(monkeypatch, tmp_path)
    (d / 'homr.txt').write_text('/opt/chorus/homr/bin/homr', encoding='utf-8')
    prefixe = synthese_externe.programme_wsl('homr')
    assert prefixe[-1] == '/opt/chorus/homr/bin/homr' and prefixe[:3] == [r'C:\Windows\system32\wsl.exe', '-d', 'Ubuntu']
    monkeypatch.setattr(lecture, 'HOMR_WSL', prefixe)
    monkeypatch.setattr(lecture, 'HOMR_617', False)  # homr 0.7.0 (le 617 : tests/test_homr617_appli.py)
    vu = []
    monkeypatch.setattr(lecture.subprocess, 'run', lambda cmd, **k: vu.append(cmd))
    png = tmp_path / 'page001.png'
    png.write_bytes(b'')
    (tmp_path / 'page001.musicxml').write_text('<score-partwise/>', encoding='utf-8')
    assert lecture._homr(png) == tmp_path / 'page001.musicxml'
    assert vu[0][:-1] == prefixe and vu[0][-1] == synthese_externe.chemin_wsl(png.resolve())
    lecture._homr(png, r'C:\outils\homr2.exe')
    assert vu[1][0] == r'C:\outils\homr2.exe'
    monkeypatch.setenv('CHORUS_WSL', '0')
    assert synthese_externe.programme_wsl('homr') is None


@pytest.mark.skipif(sys.platform != 'win32', reason='côté Windows de WSL (chemins Windows)')
def test_apres_fusion_passe_par_wsl(monkeypatch, tmp_path):
    """Les bancs ARM d'apres_fusion.py tournent dans le Python de WSL : chemins des arguments et des variables
    traduits (C:\… -> /mnt/c/…), PYTHONPATH en « : », seules les variables utiles transmises."""
    import importlib
    monkeypatch.setattr(sys, 'argv', ['apres_fusion.py'])
    from conftest import ESSAIS
    monkeypatch.syspath_prepend(str(ESSAIS))
    af = importlib.import_module('apres_fusion')
    monkeypatch.setattr(af, '_WSL', {'py': '/opt/chorus/venv/bin/python', 'debut': ['wsl.exe', '-d', 'Ubuntu'],
                                     'chemin': synthese_externe.chemin_wsl})
    c = af.en_wsl(['-X', 'utf8', 'essais/eval_vect.py', r'--sortie=C:\a b\t.json'],
                  {'CHORUS_SORTIE': 'D:/tmp/e.json', 'EVAL_COEURS': '6', 'PATH': r'C:\Windows',
                   'PYTHONPATH': r'C:\x;C:\y'}, tmp_path)
    assert c[:4] == ['wsl.exe', '-d', 'Ubuntu', '--cd'] and c[4] == synthese_externe.chemin_wsl(tmp_path.resolve())
    i = c.index('/opt/chorus/venv/bin/python')
    var = c[c.index('env') + 1:i]
    assert 'CHORUS_SORTIE=/mnt/d/tmp/e.json' in var and 'EVAL_COEURS=6' in var
    assert 'PYTHONPATH=/mnt/c/x:/mnt/c/y' in var and not any(v.startswith('PATH=') for v in var)
    assert c[i + 1:] == ['-X', 'utf8', 'essais/eval_vect.py', '--sortie=/mnt/c/a b/t.json']
