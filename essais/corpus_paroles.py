"""Corpus de « textes connus » appris sur les PDF numériques du **réglage** (lecture vectorielle) : pour chaque PDF,
le texte suivi de chaque couplet de chaque portée (mots séparés par une espace). Sert à moteur/texte_connu.py : une
ligne lue sur un scan qui ressemble à un passage déjà vu (messes, psaumes, cantiques connus) est corrigée d'après
lui. Le contrôle n'y entre jamais (assertion).

Le corpus peut contenir des textes protégés (traductions liturgiques AELF, cantiques récents) : il reste hors git
(livraisons/05b/) et n'est pas embarqué dans l'appli tant que la question des droits n'est pas tranchée.

Usage : python -X utf8 essais/corpus_paroles.py [sortie.json]   (défaut : livraisons/05b/corpus_reglage.json)
  Sortie : {"chant (dossier)": [passages]} ; pour mesurer sur le banc du réglage, texte_connu.Corpus.de_json(...,
  exclus=chants du banc) écarte les chants du banc.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path, PureWindowsPath

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import jeux  # noqa: E402


def passages(f):
    import warnings
    warnings.filterwarnings('ignore')
    from moteur import vectoriel
    try:
        m = vectoriel.lire_modele(f)
    except Exception:  # noqa: BLE001
        return f, []
    out = []
    for p in (m or {}).get('portees', []):
        par_instant = {}
        for n in sorted(p['notes'], key=lambda n: n['t']):
            for c, v in (n.get('paroles') or {}).items():
                par_instant.setdefault((n['t'], c), v)
        couplets = {}
        for (_, c), v in sorted(par_instant.items(), key=lambda kv: kv[0][0]):
            t = (v.get('texte') or '').strip()
            if not t:
                continue
            s = couplets.setdefault(c, [])
            if s and s[-1][1] in ('begin', 'middle'):
                s[-1] = (s[-1][0] + t.rstrip('-'), v.get('syl', 'single'))
            else:
                s.append((t.rstrip('-'), v.get('syl', 'single')))
        for s in couplets.values():
            texte = ' '.join(t for t, _ in s)
            if len(texte) >= 10 and texte not in out:
                out.append(texte)
    return f, out


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    sortie = Path(args[0]) if args else ICI.parent / 'livraisons' / '05b' / 'corpus_reglage.json'
    ev = json.load(open(ICI / 'eval_vect.json', encoding='utf-8'))
    fichiers = [e['f'] for e in ev if jeux.jeu(e['f']) == 'reglage']
    assert not any(jeux.controle(f) for f in fichiers)
    out = {}
    with ProcessPoolExecutor(8) as ex:
        for f, ps in ex.map(passages, fichiers):
            if ps:
                out.setdefault(str(PureWindowsPath(f).parent), []).extend(ps)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding='utf-8')
    print(f'{len(fichiers)} PDF du réglage, {len(out)} chants, {sum(map(len, out.values()))} passages -> {sortie}')
