"""Recompte les lectures déjà faites d'un banc de faux scans (banc_scans.py, banc_lecteur.py) après un changement de
la lecture des MusicXML (lecture.lire_musicxml) ou de la comparaison, sans relancer les lecteurs : chaque page est
relue depuis le MusicXML gardé et comparée de nouveau à la vérité. Écrit le banc en place (le sauvegarder avant) et
affiche, par lecteur, notes justes moins notes en trop avant et après.

Usage : python -X utf8 essais/recompare.py banc.json lecteur[,lecteur...]
"""
import json
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
from moteur import lecture, vectoriel  # noqa: E402


def utile(portees):
    return sum(max(0, x['hauteur'] - x['en_trop']) for x in portees)


if __name__ == '__main__':
    banc, lecteurs = Path(sys.argv[1]), sys.argv[2].split(',')
    R = json.load(open(banc, encoding='utf-8'))
    avant = {k: 0 for k in lecteurs}
    apres = {k: 0 for k in lecteurs}
    notes = 0
    for i, r in enumerate(R):
        ref = None
        for p in r['pages']:
            notes += p['notes']
            for k in lecteurs:
                x = p['lecteurs'].get(k, {})
                if 'xml' not in x:
                    continue  # pas relue : ni avant ni après
                avant[k] += utile(x.get('portees', []))
                ref = ref or vectoriel.lire_modele(r['f'])
                try:
                    lu = lecture.lire_musicxml(ICI.parent / x['xml'], 'omr', reprises=False)
                    x['portees'] = B.compare_page(ref, set(p['mesures']), lu)
                except Exception as e:  # noqa: BLE001
                    x.pop('portees', None)
                    x['erreur'] = f'{type(e).__name__}: {e}'
                apres[k] += utile(x.get('portees', []))
        print(f'[{i}] ' + ' '.join(f'{k} {apres[k] - avant[k]:+d}' for k in lecteurs), flush=True)
    json.dump(R, open(banc, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    for k in lecteurs:
        print(f'{k} : {avant[k] / max(1, notes):.1%} -> {apres[k] / max(1, notes):.1%} ({notes} notes)')
