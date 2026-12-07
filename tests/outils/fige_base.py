"""Choisit et fige les mesures-pièges de la base pour tests/test_base.py (à relancer seulement pour refaire la liste).

Méthode : pour chaque règle du projet, la mutation qui la casse (mutations.py) est appliquée à une copie du moteur ;
les PDF du **réglage** (jamais du contrôle) lus juste (fiabilité ≥ 98 %) sont relus avec et sans elle. Une mesure
qui se lit sans alerte avec la règle et autrement sans elle est un piège de cette règle. On compare et on fige seulement
ce que la règle fixe (lit_mesures.facettes) : le rythme (attaques, durées, nombre de têtes, silences) pour les glyphes,
n-olets, barres, voix et parties, la place des syllabes pour les paroles ; pas les hauteurs ni les lettres, qu'une
autre correction peut rectifier sans rien défaire. On garde deux pièges par règle (de fichiers différents, en
réutilisant de préférence les fichiers déjà pris, pour que la suite reste rapide), avec un résumé en clair (nombres
seulement : la partition ne va pas dans git).

    python -X utf8 tests/outils/fige_base.py            # ~1 h, un seul processus à la fois ; une règle rare
                                                        # (rien dans 45 PDF) est cherchée dans tous les autres
    python -X utf8 tests/outils/fige_base.py encre_tetes copie_masquee   # refaire ces règles seulement
    python -X utf8 tests/outils/fige_base.py --rafraichit   # mêmes mesures, empreintes du moteur actuel

Écrit tests/base_attendus.py. Les fichiers sont désignés par une clé (empreinte de leur chemin), pas par leur nom.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RACINE / 'essais'), str(Path(__file__).parent)]
from jeux import jeu  # noqa: E402
from mutations import MUTATIONS, copie_cassee  # noqa: E402

PAR_REGLE = 2
PAROLES = ('syllabe_proche', 'couplets_italiques', 'recitation_suite')   # les autres règles fixent le rythme
PARTIES = ('piano_sans_nom',)                                              # (ou la partie de chaque portée)
MAX_FICHIERS = 45      # PDF relus par mutation
MAX_SECONDES = 2.5     # PDF plus lents écartés (la suite doit rester rapide) : selon eval_vect.json
MAX_LECTURE = 3.0      # et selon la lecture de référence (un seul processus)
# mutations qui touchent la lecture des PDF, et les logiciels où chercher leurs pièges (None : tous)
LECTURE = {'symbol_decale': ('Finale',), 'musescore2_pua': ('MuseScore 2',), 'musescore2_taille': ('MuseScore 2',),
           'noms_lilypond': ('MuseScore 3', 'LilyPond'), 'point_sibelius': ('Sibelius',), 'nolet_texte': None,
           'nolet_ligne': None, 'encre_tetes': None, 'traces_decoupe': None, 'copie_masquee': None,
           'portees_tolerance': None, 'portees_intercales': None, 'barre_traversante': None, 'points_reprise': None,
           'chiffrage_precaution': None, 'silences_empiles': None, 'pause_mesure': None, 'voix_fondue': None,
           'syllabe_proche': None, 'couplets_italiques': None, 'recitation_suite': None, 'piano_sans_nom': None}


def cle(chemin):
    """Clé stable d'un fichier de la base : empreinte de son chemin relatif (séparateur /, Unicode NFC)."""
    c = unicodedata.normalize('NFC', str(chemin).replace('\\', '/'))
    return hashlib.sha1(c.encode('utf-8')).hexdigest()[:12]


def lit(fichiers, env=None):
    with tempfile.TemporaryDirectory(prefix='fige_') as d:
        out = Path(d) / 'lu.json'
        subprocess.run([sys.executable, '-X', 'utf8', str(Path(__file__).with_name('lit_mesures.py')), str(out),
                        *fichiers], env=dict(os.environ, **(env or {})), check=True, capture_output=True)
        return json.load(open(out, encoding='utf-8'))


def main():
    """Sans argument : toutes les règles, 45 PDF au plus par règle. Avec des noms de mutations et --tous : ces
    règles seulement, sur tous les PDF candidats (règles rares) ; les pièges des autres règles sont gardés."""
    if '--rafraichit' in sys.argv:
        return rafraichit()
    noms = [a for a in sys.argv[1:] if not a.startswith('--')]
    tous = '--tous' in sys.argv
    anciens = []
    if noms:
        sys.path.insert(0, str(RACINE / 'tests'))
        from base_attendus import PIEGES
        anciens = [p for p in PIEGES if p['mutation'] not in noms]
    res = json.load(open(RACINE / 'essais' / 'eval_vect.json', encoding='utf-8'))
    cands = [x for x in res if jeu(x['f']) == 'reglage' and x.get('fiab') is not None and x['fiab'] >= 0.98
             and x.get('secondes', 9) <= MAX_SECONDES]
    assert all(jeu(x['f']) == 'reglage' for x in cands)
    genre = {x['f']: x['genre'].split(':', 1)[1] for x in cands}
    print(f'{len(cands)} PDF du réglage candidats ; lecture de référence…', flush=True)
    ref = lit([x['f'] for x in cands])
    par_cle = {cle(x['f']): x['f'] for x in cands}
    pris = list(dict.fromkeys(par_cle[p['cle']] for p in anciens if p['cle'] in par_cle))
    choix = list(anciens)
    for nom, logiciels in LECTURE.items():
        if noms and nom not in noms:
            continue
        mut = next(m for m in MUTATIONS if m[0] == nom)
        facette = 'paroles' if nom in PAROLES else ('parties' if nom in PARTIES else 'rythme')
        tous_fs = sorted((x['f'] for x in cands if logiciels is None or genre[x['f']] in logiciels),
                         key=lambda f: (f not in pris, cle(f)))
        fs = tous_fs[:None if tous else MAX_FICHIERS]
        pieges = _pieges(mut, facette, fs, ref)
        if not pieges and len(fs) < len(tous_fs):
            # règle rare : rien dans l'échantillon, on cherche dans le reste des PDF candidats
            fs = tous_fs[len(fs):]
            pieges = _pieges(mut, facette, fs, ref)
        # deux fichiers différents, déjà pris de préférence ; la première mesure touchée de chacun
        gardes = []
        for f, n in sorted(pieges, key=lambda p: (p[0] not in pris, cle(p[0]), int(p[1]))):
            if len(gardes) < PAR_REGLE and f not in [g[0] for g in gardes]:
                gardes.append((f, n))
        _fin_regle(nom, mut, facette, pieges, gardes, genre, ref, pris, choix)
    _ecrit(choix)


def rafraichit():
    """Mêmes mesures-pièges, empreintes recalculées avec le moteur actuel : après une correction voulue et vérifiée
    qui change une mesure-piège, ou un changement de lit_mesures.facettes. Vérifier ensuite avec
    `mutations.py --fichier=tests/test_base.py` que chaque règle reste attrapée."""
    sys.path.insert(0, str(RACINE / 'tests'))
    from base_attendus import PIEGES
    res = json.load(open(RACINE / 'essais' / 'eval_vect.json', encoding='utf-8'))
    par_cle = {cle(x['f']): x['f'] for x in res if jeu(x['f']) == 'reglage'}
    fichiers = list(dict.fromkeys(par_cle[p['cle']] for p in PIEGES))
    ref = lit(fichiers)
    choix = []
    for p in PIEGES:
        m = ref[par_cle[p['cle']]]['mesures'][str(p['mesure'])]
        if m['alertes']:
            print(f"{p['mutation']} {p['cle']} m{p['mesure']} : alerte, piège écarté ({m['alertes']})")
            continue
        choix.append(dict(p, empreinte=m[p['facette']], resume=m['resume']))
    _ecrit(choix)


def _pieges(mut, facette, fs, ref):
    """Mesures lues sans alerte dont la facette change quand la règle est cassée."""
    with tempfile.TemporaryDirectory(prefix='mutation_') as d:
        casse = lit(fs, copie_cassee(mut, Path(d)))
    pieges = []
    for f in fs:
        r, c = ref.get(f), casse.get(f)
        if not r or 'erreur' in r or r['fiab'] < 0.98 or r.get('secondes', 0) > MAX_LECTURE:
            continue
        for n, m in r['mesures'].items():
            if m['alertes']:
                continue
            autre = (c or {}).get('mesures', {}).get(n) if c and 'erreur' not in c else None
            if autre is None or autre[facette] != m[facette]:
                pieges.append((f, n))
    return pieges


def _fin_regle(nom, mut, facette, pieges, gardes, genre, ref, pris, choix):
    print(f'{nom:24s} {len(pieges):4d} mesures touchées dans {len({p[0] for p in pieges}):3d} PDF ; '
          f'gardées : {[(genre[f], n) for f, n in gardes]}', flush=True)
    for f, n in gardes:
        if f not in pris:
            pris.append(f)
        m = ref[f]['mesures'][n]
        choix.append({'regle': mut[1], 'mutation': nom, 'cle': cle(f), 'logiciel': genre[f], 'mesure': int(n),
                      'facette': facette, 'empreinte': m[facette], 'resume': m['resume']})


def _ecrit(choix):
    lignes = ['"""Mesures-pièges de la base (réglage seulement), figées par tests/outils/fige_base.py : ne pas éditer à la',
              'main. Chaque entrée : la règle, la mutation qui la casse, la clé du PDF (empreinte de son chemin), la mesure,',
              'la facette figée (rythme, paroles ou parties), son empreinte et un résumé en clair (nombres seulement)."""',
              '', 'PIEGES = [']
    lignes += [f'    {json.dumps(c, ensure_ascii=False)},' for c in choix]
    lignes += [']', '']
    (RACINE / 'tests' / 'base_attendus.py').write_text('\n'.join(lignes), encoding='utf-8', newline='\n')
    print(f'{len(choix)} pièges dans {len({c["cle"] for c in choix})} PDF -> tests/base_attendus.py')


if __name__ == '__main__':
    main()
