"""Banc de la reconnaissance des lettres par leur dessin (moteur/lettres.py).

Sur des PDF dont les paroles sont lisibles, chaque caractère de la police des paroles est tenu pour illisible et
reconnu par le dessin de son glyphe ; on compare au vrai texte (lettres, et mots entiers).

Usage (depuis le dossier Chant) :
  python -X utf8 essais/banc_lettres.py reglage|controle [N]       N PDF du jeu (40 par défaut), 2 pages chacun
                                                                   (CHOIX : lecture d'où tirer les PDF)
  python -X utf8 essais/banc_lettres.py controle --controle-detail  aussi les confusions et mots faux du contrôle
                                                                   (mesure finale seulement : on ne diagnostique
                                                                   jamais sur le contrôle)
  python -X utf8 essais/banc_lettres.py langue                     apprend le modèle de langue (lettres_langue.json)
                                                                   et la liste de mots (lettres_mots.json)
                                                                   sur les paroles du jeu de réglage seulement
"""
import collections
import json
import logging
import os
import random
import sys

import pymupdf

sys.path.insert(0, 'appli')
from moteur import lettres, texte_pdf  # noqa: E402

logging.disable(logging.WARNING)  # avertissements de fontTools sur les polices intégrées


def banc(jeu, n, detail=True):
    # CHOIX : lecture d'où tirer l'échantillon (par défaut eval_vect.json) ; le même fichier avant et après une correction
    ev = json.load(open(os.environ.get('CHOIX') or 'essais/eval_vect.json', encoding='utf-8'))
    fs = sorted(x['f'] for x in ev if x['jeu'] == jeu and x.get('paroles'))
    random.Random(1).shuffle(fs)
    ok = tot = mok = mtot = refus = 0
    err = collections.Counter()
    faux = collections.Counter()
    for f in fs[:n]:
        with pymupdf.open(f) as doc:
            for page in list(doc)[:2]:
                sty = texte_pdf.style_paroles(texte_pdf.syllabes_page(page))
                if not sty:
                    continue
                lu = lettres.dechiffre(page, lambda nom: texte_pdf.famille(nom) == sty[0], tous=True)
                for t in page.get_texttrace():
                    if texte_pdf.famille(t['font']) != sty[0]:
                        continue
                    vrai = ''.join(chr(c[0]) for c in t['chars'])
                    dit = "".join(lu.get((round(c[2][0], 1), round(c[2][1], 1)), "¤") for c in t["chars"])
                    if set(dit) <= {'¤', ' '}:
                        continue  # police non intégrée : pas déchiffrable
                    for a, b in zip(vrai, dit):
                        if a.isspace() or a not in lettres.LETTRES or a in "'’\"":
                            continue
                        tot += 1
                        ok += a == b
                        refus += b == '¤'  # pas reconnu (ne ressemble à aucune lettre)
                        if a != b:
                            err[(a, b)] += 1
                    va, da = vrai.split(' '), dit.split(' ')
                    if len(va) == len(da):
                        for a, b in zip(va, da):
                            if a.strip():
                                mtot += 1
                                mok += a == b
                                if a != b:
                                    faux[(a, b)] += 1
    print(f'{jeu} : lettres {ok}/{tot} = {ok / max(1, tot):.2%} (dont non reconnues {refus}) ; '
          f'mots {mok}/{mtot} = {mok / max(1, mtot):.2%}')
    if detail:
        print('confusions :', err.most_common(30))
        print('mots faux :', faux.most_common(40))


def mots_page(syl):
    """Syllabes des paroles d'une page -> mots : syllabes d'une même ligne réunies par les traits d'union ; un mot
    coupé en fin de ligne (suite sur le système suivant) est laissé de côté."""
    out, lignes = [], []
    for v in sorted(syl, key=lambda v: (v['y'], v['x'])):
        if lignes and v['y'] - lignes[-1][0] <= 1.0:
            lignes[-1][1].append(v)
        else:
            lignes.append((v['y'], [v]))
    for _, ligne in lignes:
        mot = ''
        for v in sorted(ligne, key=lambda v: v['x']):
            mot += v['t']
            if not v['lie']:
                out.append(mot)
                mot = ''
        # (mot encore ouvert en fin de ligne : coupé, laissé de côté)
    return out


def apprend_langue():
    """Syllabes des paroles (police la plus fréquente de chaque page) des PDF vectoriels du jeu de réglage : modèle
    de trigrammes (lettres_langue.json) et liste de mots avec leur fréquence (lettres_mots.json)."""
    sys.path.insert(0, 'essais')
    from jeux import jeu
    from moteur import texte_contours
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    # texte lisible seulement : pas de lettres devinées dans les modèles (polices sans table, texte en contours)
    lettres.dechiffre = lambda *a, **k: {}
    texte_contours.syllabes = lambda *a, **k: ([], [])
    syl, mots = [], []
    for x in inv:
        if not x.get('genre', '').startswith('vectoriel') or jeu(x['f']) != 'reglage':
            continue
        with pymupdf.open(x['f']) as doc:
            for page in doc:
                s = texte_pdf.syllabes_page(page)
                sty = texte_pdf.style_paroles(s)
                s = [v for v in s if texte_pdf.style(v) == sty]
                syl += [v['t'] for v in s]
                mots += mots_page(s)
    lg = lettres.Langue.apprend(syl)
    lg.enregistre()
    lx = lettres.Mots.apprend(mots)
    lx.enregistre()
    print(len(syl), 'syllabes,', len(lg.c), 'n-grammes ;', len(mots), 'mots,', len(lx.c), 'différents vus deux fois')


if __name__ == '__main__':
    if sys.argv[1] == 'langue':
        apprend_langue()
        sys.exit()
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    # le détail du contrôle ne sort que sur demande explicite (règle : le contrôle ne sert jamais à décider)
    banc(args[0], int(args[1]) if len(args) > 1 else 40, detail=args[0] != 'controle' or '--controle-detail' in sys.argv)
