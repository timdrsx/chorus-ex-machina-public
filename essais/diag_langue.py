"""Diagnostic du choix de langue (RÉGLAGE seulement) : pièces d'une langue donnée dont la nouvelle version perd le
plus de syllabes par rapport à une révision de référence, avec les mots perdus et la langue reçue.

Usage : python -X utf8 essais/diag_langue.py la [base|ext_reglage] [révision=fbdaef5] [N=12]
"""
import sys
from collections import Counter, defaultdict

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
import banc_langue as bl  # noqa: E402
import diff_paroles  # noqa: E402
from moteur import langue as ml, paroles  # noqa: E402


def main(cible='la', origine='base', revision='fbdaef5', n=12):
    anc = diff_paroles.module_de(revision)
    pieces = [p for p in bl.charge(False) if p['jeu'] == 'reglage' and p['langue'] == cible
              and p['origine'] == origine]
    mods = {k: bl.modele_pieces(bl.charge(False), exclure_pli=k)[0] for k in (0, 1)}
    lignes_out = []
    tot = Counter()
    for p in pieces:
        ml.MODELE = mods[bl.pli(p['f'])]
        a, la = bl.langues_de(anc, p['lignes'])
        b, lb = bl.langues_de(paroles, p['lignes'], ml)
        perdu, gagne, recu, mots = 0, 0, Counter(), Counter()
        for nom, L in p['lignes'].items():
            for idx, w, _ in bl.mots_de(L, paroles.nettoie_syllabe):
                k = (nom, idx[0])
                if not w or w in bl.NEUTRES or k not in b:
                    continue
                oa, ob = a.get(k) == cible, b[k] == cible
                if oa and not ob:
                    perdu += len(idx)
                    recu[b[k]] += len(idx)
                    mots[w] += 1
                elif ob and not oa:
                    gagne += len(idx)
        tot['perdu'] += perdu
        tot['gagne'] += gagne
        lignes_out.append((perdu - gagne, perdu, gagne, p['f'][-55:], la, lb, dict(recu), mots.most_common(14)))
    lignes_out.sort(key=lambda x: -x[0])
    print(f"{len(pieces)} pièces ; syllabes perdues {tot['perdu']}, gagnées {tot['gagne']}")
    for x in lignes_out[:n]:
        print(f'-{x[1]} +{x[2]}', x[3], 'langues', x[4], '->', x[5], 'reçu', x[6])
        print('     ', x[7])


if __name__ == '__main__':
    a = sys.argv[1:]
    main(a[0] if a else 'la', a[1] if len(a) > 1 else 'base', a[2] if len(a) > 2 else 'fbdaef5',
         int(a[3]) if len(a) > 3 else 12)
