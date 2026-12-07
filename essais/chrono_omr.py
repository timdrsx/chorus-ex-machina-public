"""Durée de la reconnaissance optique d'un scan par lecture.omr (comme l'appli), pages écartées et notes lues.

Usage : python -X utf8 essais/chrono_omr.py scan.pdf dossier_travail
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'appli'))
from moteur import lecture  # noqa: E402

t = time.time()
xml, exclues = lecture.omr(Path(sys.argv[1]), Path(sys.argv[2]))
duree = time.time() - t
m = lecture.lire_musicxml(Path(xml), 'omr', reprises=False)
passes = len([e for e in (Path(sys.argv[2]) / 'omr').glob('essai*')])
print(f'{duree:.0f} s, {passes} passe(s) d\'Audiveris, pages écartées {exclues}, {len(m["mesures"])} mesures, '
      f'{sum(len(p["notes"]) for p in m["portees"])} notes')
