"""Moyenne des voix (vrais scans, enregistrements) : avant arbitre, ancien arbitre (sauvegarde), nouvel arbitre.
moyenne_campagne.py campagne.json sauvegarde.json"""
import json
import sys

T = json.load(open(sys.argv[1], encoding='utf-8'))
S = json.load(open(sys.argv[2], encoding='utf-8'))


def scores(r):
    return [x['score'] for x in (r or {}).get('voix', []) if 'score' in x]


for nom, f in (('avant', lambda f: T[f]['avant']), ('ancien', lambda f: S[f]['apres']), ('nouveau', lambda f: T[f]['apres'])):
    s = [x for k in T if T[k].get('arbitre') for x in scores(f(k))]
    print(f'{nom}: {sum(s) / max(1, len(s)):.1%} ({len(s)} voix)')
diff = [(k[-50:], scores(S[k]['apres']), scores(T[k]['apres'])) for k in T if T[k].get('arbitre')
        and scores(S[k]['apres']) != scores(T[k]['apres'])]
for d in diff:
    print('changé :', d)
