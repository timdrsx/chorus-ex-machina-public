"""Lecture vectorielle de PDF de la base, résumée mesure par mesure (empreinte du contenu, alertes) : sert à figer les
résultats attendus des tests sur la base (fige_base.py) et à les comparer d'une version du moteur à l'autre.

    python -X utf8 tests/outils/lit_mesures.py sortie.json fichier1.pdf fichier2.pdf ...

Le moteur lu est celui de CHORUS_APPLI s'il est donné (copie cassée par une mutation), sinon appli/.
"""
import hashlib
import json
import os
import sys
import time
from fractions import Fraction as F
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
os.chdir(RACINE)
sys.path.insert(0, os.environ.get('CHORUS_APPLI') or str(RACINE / 'appli'))
from moteur import vectoriel  # noqa: E402


def contenu_mesure(modele, n):
    """Contenu exact de la mesure n, portée par portée : notes (début dans la mesure, durée, hauteur, paroles) et
    silences ; forme canonique (triée, en texte)."""
    mes = next(m for m in modele['mesures'] if m['n'] == n)
    d0 = F(mes['debut'])
    out = []
    for p in modele['portees']:
        notes = sorted((str(F(x['t']) - d0), str(F(x['dur'])), int(x['pitch']),
                        sorted((int(c), y['texte'], [list(s) for s in y.get('suite', [])]) for c, y in x['paroles'].items()))
                       for x in p['notes'] if x['mesure'] == n)
        sil = sorted((str(F(x['t']) - d0), str(F(x['dur']))) for x in p['silences'] if x['mesure'] == n)
        out.append({'notes': notes, 'silences': sil})
    return {'ts': list(mes['ts']), 'duree': str(F(mes['duree'])), 'portees': out}


def facettes(contenu):
    """Ce que fixe une règle, séparé du reste (une autre correction peut changer une hauteur ou une lettre sans rien
    défaire) :
    - rythme : durée de la mesure, attaques (début, durée, nombre de têtes) et silences de chaque portée (pas le
      chiffrage affiché, qu'une lecture meilleure des chiffres peut rectifier à durée égale) ;
    - paroles : attaques qui portent une syllabe, couplet par couplet, et nombre de syllabes de récitation en plus ;
    - parties : le rythme de chaque portée avec le numéro de sa partie, et le nombre de parties (règle « piano sans
      nom » : à quelle partie une portée se rattache).
    Pour le rythme et les paroles, les portées vides sont omises et les autres triées : une partie rattachée autrement
    ailleurs dans la pièce (numéros de parties décalés) ne change pas les mesures où rien n'a bougé."""
    rythme, paroles, parties = [], [], []
    for i, p in enumerate(contenu['portees']):
        if not p['notes'] and not p['silences']:
            continue
        att = {}
        for t, d, _h, ly in p['notes']:
            att[(t, d)] = att.get((t, d), 0) + 1
        rythme.append({'attaques': sorted([t, d, k] for (t, d), k in att.items()), 'silences': p['silences']})
        parties.append([i, rythme[-1]])
        ly = sorted({(t, c, len(suite)) for t, _d, _h, ly in p['notes'] for c, _txt, suite in ly})
        if ly:
            paroles.append([list(x) for x in ly])
    return {'rythme': {'duree': contenu['duree'],
                       'portees': sorted(rythme, key=lambda r: json.dumps(r, sort_keys=True))},
            'paroles': sorted(paroles),
            'parties': {'nombre': len(contenu['portees']), 'portees': parties}}


def empreinte(contenu):
    return hashlib.sha1(json.dumps(contenu, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16]


def resume(contenu):
    """Ce qu'on peut écrire en clair sans recopier la partition : nombres de notes, silences et syllabes."""
    return {'ts': contenu['ts'], 'duree': contenu['duree'],
            'notes': [len(p['notes']) for p in contenu['portees']],
            'silences': [len(p['silences']) for p in contenu['portees']],
            'syllabes': [sum(len(x[3]) for x in p['notes']) for p in contenu['portees']]}


def lit(chemin):
    t = time.time()
    m = vectoriel.lire_modele(chemin)
    duree = round(time.time() - t, 2)
    if m is None:
        return None
    alertes = {}
    for a in m['alertes']:
        if a.get('mesure'):
            alertes.setdefault(a['mesure'], []).append(a['texte'])
    mesures = {}
    for x in m['mesures']:
        c = contenu_mesure(m, x['n'])
        fa = facettes(c)
        mesures[str(x['n'])] = {'empreinte': empreinte(c), 'rythme': empreinte(fa['rythme']),
                                'paroles': empreinte(fa['paroles']), 'parties': empreinte(fa['parties']),
                                'resume': resume(c),
                                'alertes': alertes.get(str(x['n']), [])}
    return {'fiab': vectoriel.fiabilite(m), 'portees': len(m['portees']), 'secondes': duree, 'mesures': mesures}


if __name__ == '__main__':
    sortie, fichiers = sys.argv[1], sys.argv[2:]
    res = {}
    for f in fichiers:
        try:
            res[f] = lit(f)
        except Exception as e:  # noqa: BLE001 - une lecture qui plante est un résultat comme un autre
            res[f] = {'erreur': f'{type(e).__name__}: {e}'}
    json.dump(res, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False)
