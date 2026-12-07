"""Effet d'un changement de paroles.py sur toutes les lignes chantées de la base : syllabes dont les phonèmes
changent (par jeu et par langue), mots dont la répartition sur les syllabes échoue (repli syllabe par syllabe),
et, pour le réglage seulement, les changements les plus fréquents.

Usage (depuis la racine) : python -X utf8 essais/diff_paroles.py [révision git de référence, défaut HEAD]
                           [--entree=livraisons/03/controle_chant.json] [--controle]
Par défaut seul le réglage est compté ; --controle ajoute le contrôle (mesure finale seulement, jamais pendant
qu'on règle).
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import paroles as nouv  # noqa: E402
import controle_paroles as cp  # noqa: E402
import jeux  # noqa: E402


def module_de(revision):
    src = subprocess.run(['git', 'show', f'{revision}:appli/moteur/paroles.py'], capture_output=True, check=True)
    f = Path(tempfile.gettempdir()) / f'paroles_{os.getpid()}.py'
    f.write_bytes(src.stdout)
    spec = importlib.util.spec_from_file_location('paroles_reference', f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def compte_echecs(mod, compteur, cle):
    origine = mod.repartit

    def repartit(ph, syls, langue):
        r = origine(ph, syls, langue)
        if r is None and not langue.endswith('-ok'):
            compteur[cle[0]] += 1
        return r
    mod.repartit = repartit


def main(revision='HEAD', entree='livraisons/03/controle_chant.json', controle=False):
    anc = module_de(revision)
    echecs, jeu_courant = Counter(), ['']
    for mod in (anc, nouv):
        cle = ['']
        compte_echecs(mod, echecs, cle)
        mod._cle_echec = cle
    chg, tot, ex = Counter(), Counter(), Counter()
    for f, r in json.loads(Path(entree).read_text(encoding='utf-8')).items():
        if not r.get('lignes') or (jeux.controle(f) and not controle):
            continue
        jeu_courant[0] = jeux.jeu(f)
        P = cp._projet(r['projet'], cp.RACINE_BASE)
        reg = P.etat['reglages']
        for L in P.lignes().values():
            anc._cle_echec[0] = (jeu_courant[0], 'avant')
            nouv._cle_echec[0] = (jeu_courant[0], 'après')
            a, _ = anc.Prononciation(reg).ligne(L['evts'])
            b, rb = nouv.Prononciation(reg).ligne(L['evts'])
            langue = {i: x['langue'] for x in rb for i in x['idx']}
            for i in a:
                tot[jeu_courant[0]] += 1
                if a[i] != b.get(i):
                    chg[(jeu_courant[0], langue.get(i))] += 1
                    if jeu_courant[0] == 'reglage':
                        ex[(langue.get(i), L['evts'][i].get('texte'), ' '.join(a[i][0]), ' '.join(b[i][0]))] += 1
    print('syllabes jugées :', dict(tot))
    print('syllabes changées :', {f'{j}/{L}': n for (j, L), n in sorted(chg.items())})
    print('mots en repli (répartition impossible) :', {f'{j}/{q}': n for (j, q), n in sorted(echecs.items())})
    print('changements les plus fréquents (réglage) : langue, syllabe écrite, avant -> après')
    for (L, t, x, y), n in ex.most_common(40):
        print(f'  {n:3d} {L} {t!r}: {x} -> {y}')


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    main(pos[0] if pos else 'HEAD', opts.get('entree', 'livraisons/03/controle_chant.json'), 'controle' in opts)
