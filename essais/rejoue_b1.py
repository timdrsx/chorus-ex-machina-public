"""Rejoue une règle de l'arbitre sur les modèles lus gardés par banc_externe.py (livraisons/b1/lus/<type>/),
sans relire les PDF, et compare la justesse avant / après.

Règle mesurée : `descend_octaves` (clé de sol octaviée lue sans le 8, chantier 01), prise dans le fichier
`appli/moteur/arbitre.py` d'une branche ou d'un commit (par défaut la branche du chantier 01).

    python -X utf8 essais/rejoue_b1.py [scan|appli] [révision]
    python -X utf8 essais/rejoue_b1.py relis [scan|appli]   # relit les partitions lues avant que le modèle soit gardé
"""
import json
import subprocess
import sys
import types

import banc_externe as b


def regle(revision):
    source = subprocess.run(['git', 'show', f'{revision}:appli/moteur/arbitre.py'], cwd=b.RACINE,
                            capture_output=True, check=True).stdout.decode('utf-8')
    module = types.ModuleType('arbitre_rejoue')
    exec(compile(source, f'{revision}:arbitre.py', 'exec'), module.__dict__)  # noqa: S102 - code du dépôt
    return module.descend_octaves


def relis(type_='scan'):
    """Relit (un processus à la fois, en attendant la fin du mode économie) les partitions dont le modèle lu n'a pas
    été gardé ; le résultat du banc n'est pas remplacé, seul l'écart de justesse avec lui est affiché."""
    faits = {r['id']: r for r in json.loads((b.B1 / f'resultats_{type_}.json').read_text(encoding='utf-8'))}
    ids = set(b.choisis_scan()) if type_ == 'scan' else set(faits)
    for e in b.jeu():
        if e['id'] in ids and not (b.B1 / 'lus' / type_ / f'{e["id"]}.json').exists():
            r, avant = b.dans_un_processus(type_, e), faits.get(e['id'], {})
            print(f'{e["id"]:16s} {r.get("s", 0):5.0f}s  son {avant.get("son") or 0:.1%} au banc, '
                  f'{r.get("son") or 0:.1%} relu {r.get("erreur", "")}', flush=True)


def main(type_='scan', revision='chantier/01-lecteur-scans'):
    descend = regle(revision)
    ids = b.choisis_scan() if type_ == 'scan' else [e['id'] for e in b.jeu()]
    lignes, cles = [], ('son', 'attaques', 'mesures_justes', 'voix_son', 'voix_attaques')
    for i in ids:
        lu = b.B1 / 'lus' / type_ / f'{i}.json'
        if not lu.exists():
            continue
        ref = json.loads((b.B1 / 'verite' / f'{i}.json').read_text(encoding='utf-8'))
        m = json.loads(lu.read_text(encoding='utf-8'))
        m2, descendues = descend(m)
        avant, apres = b.mesure(ref, m), b.mesure(ref, m2) if descendues else None
        lignes.append((i, descendues, avant, apres or avant))
        if descendues:
            print(f'{i:16s} portées {descendues}  son {avant["son"]:.1%} -> {apres["son"]:.1%}  '
                  f'voix {avant["voix_son"]:.1%} -> {apres["voix_son"]:.1%}', flush=True)
    n = len(lignes)
    if not n:
        print('aucun modèle lu gardé')
        return
    touchees = sum(1 for _, d, _, _ in lignes if d)
    print(f'{type_} : {n} partitions, règle déclenchée sur {touchees}')
    for c in cles:
        av = sum(a.get(c) or 0 for _, _, a, _ in lignes) / n
        ap = sum(p.get(c) or 0 for _, _, _, p in lignes) / n
        print(f'  {c:15s} moyenne {av:.1%} -> {ap:.1%}')


if __name__ == '__main__':
    if sys.argv[1:2] == ['relis']:
        relis(*sys.argv[2:3])
    else:
        main(*sys.argv[1:3])
