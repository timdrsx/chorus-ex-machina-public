"""Réglages propres à une machine (appli/reglages_locaux.txt, hors git) lus par serveur.py au lancement."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'appli'))
import reglages  # noqa: E402


def test_lit_les_variables_sans_ecraser_celles_du_lancement(tmp_path, monkeypatch):
    f = tmp_path / 'reglages_locaux.txt'
    f.write_text('# commentaire\nCHORUS_ESSAI_A = mixte  # fin de ligne\n\nCHORUS_ESSAI_B=1\nsans egal\n',
                 encoding='utf-8')
    monkeypatch.delenv('CHORUS_ESSAI_A', raising=False)
    monkeypatch.setenv('CHORUS_ESSAI_B', 'deja')
    lus = reglages.reglages_locaux(f)
    assert lus == {'CHORUS_ESSAI_A': 'mixte', 'CHORUS_ESSAI_B': '1'}
    assert os.environ['CHORUS_ESSAI_A'] == 'mixte'
    assert os.environ['CHORUS_ESSAI_B'] == 'deja'  # une variable du lancement l'emporte
    monkeypatch.delenv('CHORUS_ESSAI_A')


def test_fichier_absent(tmp_path):
    assert reglages.reglages_locaux(tmp_path / 'absent.txt') == {}
