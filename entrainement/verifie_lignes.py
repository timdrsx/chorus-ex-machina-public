"""Vérifie d'où viennent les lignes de entrainement/lignes_paroles.py : aucune ligne d'entraînement d'un chant du
contrôle (jeux.py, par chant) ni d'un chant du banc de faux scans (essais/banc_scans.json), et la validation faite
des seuls chants de ce banc.

Les images portent le nom md5(« PDF|page|variante|ligne »)[:16] : on refait ces noms pour tous les PDF de la base,
contrôle compris, et on retrouve ainsi le PDF de chaque image des deux listes.

Usage : python -X utf8 entrainement/verifie_lignes.py
"""
import hashlib
import json
import sys
from pathlib import Path, PureWindowsPath

import pymupdf

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, str(RACINE / 'essais'))
import jeux  # noqa: E402

DONNEES = RACINE / 'livraisons' / '05' / 'lignes'
VARIANTES, LIGNES = 8, 400  # bornes larges : variantes par page et lignes par page


def chant(f):
    return str(PureWindowsPath(f).parent)


if __name__ == '__main__':
    ev = json.load(open(RACINE / 'essais' / 'eval_vect.json', encoding='utf-8'))
    banc = {chant(r['f']) for r in json.load(open(RACINE / 'essais' / 'banc_scans.json', encoding='utf-8'))}
    origine = {}
    for e in ev:  # tous les PDF numériques de la base, réglage et contrôle
        n = len(pymupdf.open(e['f']))
        for pno in range(n):
            for v in range(VARIANTES):
                for k in range(LIGNES):
                    origine[hashlib.md5(f"{e['f']}|{pno}|{v}|{k}".encode()).hexdigest()[:16] + '.png'] = e['f']
    for nom, attendu in (('entrainement.tsv', 'entrainement'), ('validation.tsv', 'validation')):
        imgs = [ligne.split('\t', 1)[0] for ligne in open(DONNEES / nom, encoding='utf-8')]
        sources = [origine.get(i) for i in imgs]
        inconnues = sum(s is None for s in sources)
        controle = sum(1 for s in sources if s and jeux.controle(s))
        du_banc = sum(1 for s in sources if s and chant(s) in banc)
        chants = {chant(s) for s in sources if s}
        print(f'{nom} : {len(imgs)} lignes de {len(chants)} chants ; origine inconnue {inconnues}, chants du contrôle '
              f'{controle}, chants du banc de faux scans {du_banc}')
        assert inconnues == 0 and controle == 0
        assert (du_banc == 0) if attendu == 'entrainement' else (du_banc == len(imgs))
    print('vérifié : aucune ligne du contrôle ; entraînement sans les chants du banc ; validation = chants du banc')
