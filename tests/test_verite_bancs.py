"""Vérité des bancs d'essai (chantier 34) : un recul doit venir de la lecture, pas de la vérité ni d'un outil absent."""
import os
import subprocess
import sys
import tempfile
from fractions import Fraction as F
from pathlib import Path

import pytest
from conftest import ESSAIS, RACINE


@pytest.fixture(scope='module')
def EP():
    ici = os.getcwd()
    try:
        import eval_paroles
    finally:
        os.chdir(ici)
    return eval_paroles


def _note(t, voix, texte=None, **k):
    return {'t': F(t), 'dur': F(1), 'pitch': 60, 'voix': voix, 'paroles': {1: {'texte': texte}} if texte else {}, **k}


def test_une_voix_sans_paroles_prend_celles_de_l_instant(EP):
    assert EP.effectives([_note(0, '1', 'Gloi'), _note(0, '2')]) == [{1: 'gloi'}, {1: 'gloi'}]


def test_un_melisme_decide_voix_par_voix_n_emprunte_rien(EP):
    """« S: Gloire à » / « A: Gloi-re » : la note tenue de l'alto ne chante pas la syllabe du soprano, pas plus que dans
    l'appli (lignes._ajoute)."""
    assert EP.effectives([_note(0, '1', 'Gloi', propres=True), _note(0, '2', propres=True)]) == [{1: 'gloi'}, {}]


def test_la_verite_vient_du_moteur_demande(tmp_path):
    """CHORUS_VERITE : la vérité est lue par l'autre révision, le moteur mesuré reste celui du dépôt."""
    d = tmp_path / 'appli' / 'moteur'
    d.mkdir(parents=True)
    (d / '__init__.py').write_text('', encoding='utf-8')
    (d / 'outil.py').write_text('NOM = "ancien"\n', encoding='utf-8')
    (d / 'vectoriel.py').write_text('from . import outil\n\n\ndef lire_modele(f):\n    return outil.NOM, f\n',
                                    encoding='utf-8')
    code = ('import sys; sys.path[:0] = [sys.argv[1], sys.argv[2]]\nimport verite_pdf\nfrom moteur import vectoriel\n'
            'print(verite_pdf.lire("x.pdf"), hasattr(vectoriel, "traits_page"))')

    def joue(**env):
        r = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(ESSAIS), str(RACINE / 'appli')],
                           env={**{k: v for k, v in os.environ.items() if k != 'CHORUS_VERITE'}, **env},
                           capture_output=True, text=True, encoding='utf-8')
        return r.stdout.strip(), r.stderr
    assert joue(CHORUS_VERITE=str(tmp_path / 'appli'))[0] == "('ancien', 'x.pdf') True"
    assert 'x.pdf' in joue()[1]  # sans la variable, c'est le moteur mesuré (qui ne trouve pas ce fichier)


def test_une_revision_extraite_sans_ses_outils_est_refusee(monkeypatch):
    """Extraite hors du dépôt, une révision lit les scans avec homr 0.7.0 et sans PP-OCR (greffe 87,5 au lieu de
    91,8 %, paroles 0 %) : la commande le dit au lieu de donner ces chiffres."""
    monkeypatch.setattr(sys, 'argv', ['apres_fusion.py'])
    monkeypatch.syspath_prepend(str(ESSAIS))
    import apres_fusion as af
    with tempfile.TemporaryDirectory() as t:  # pas tmp_path : apres_fusion.py le met dans le dépôt, sous le vrai .venv-wsl
        _outils(af, Path(t) / 'depot', Path(t) / 'ailleurs' / 'appli')


def _outils(af, depot, ailleurs):
    for d in (depot / 'appli' / 'outils', depot / '.venv-wsl', ailleurs, depot / 'fige' / 'appli' / 'outils'):
        d.mkdir(parents=True)
    (depot / '.venv-wsl' / 'interpreteur.txt').write_text('python', encoding='utf-8')
    assert len(af.outils_absents(ailleurs, depot)) == 2
    assert af.outils_absents(depot / 'fige' / 'appli', depot) == []
