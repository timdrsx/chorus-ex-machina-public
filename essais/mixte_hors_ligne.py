"""Lecture mixte (chantier U) refaite sans appel neuf à Claude, sur des projets déjà lus par banc_vrais_scans.py avec
CHORUS_LECTURE_IA=1 : la réponse de Claude vient du cache de S, la lecture du moteur et l'avis des lecteurs du dossier
« omr » du projet. Écrit omr/lecture_mixte/lecture_ia.musicxml et omr/lecture_mixte.json.

    python -X utf8 essais/mixte_hors_ligne.py <dossier de projets> [nom ...]
"""
import json
import subprocess
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
from moteur import lecture_ia, relecture  # noqa: E402


def cache_seul(*a, **k):
    raise OSError('cache seul : aucun appel neuf')


def main():
    dossier = Path(sys.argv[1])
    noms = sys.argv[2:] or sorted(x.name for x in dossier.iterdir() if x.is_dir())
    relecture.subprocess.run = cache_seul
    for nom in noms:
        for omr in sorted((dossier / nom).glob('*/omr')):
            j0 = next((omr / x for x in ('lecture_ia.json', 'lecture_mixte.json') if (omr / x).exists()), omr / 'lecture_ia.json')
            if not j0.exists():
                continue
            pages = [p['page'] for p in json.loads(j0.read_text(encoding='utf-8')).get('pages', [])]
            lu = omr / 'fusion.musicxml'
            lu = lu if lu.exists() else omr / 'lu.musicxml'
            xml, j = lecture_ia.relit_fichier(lu, omr / 'homr', pages, omr / 'lecture_mixte', mixte=True)
            (omr / 'lecture_mixte.json').write_text(json.dumps(j, ensure_ascii=False, default=str), encoding='utf-8')
            print(nom, 'retenue' if xml else j.get('raison'), [p.get('mixte') for p in j['pages']], flush=True)


if __name__ == '__main__':
    main()
