"""Après une fusion, avant de pousser : `main` (ou une branche) recule-t-il par rapport à la référence ? (chantier Q)

Une seule commande lance, en parallèle, une variante rapide de chaque banc (PDF numériques, faux scans et arbitre,
vrais scans, paroles, tempo, parties, notes répétées, langue, prononciation, mesures douteuses, navigateur, tests), lit leurs chiffres réglage et
contrôle et les compare à `essais/apres_fusion_ref.json` (versionné : chiffres seulement, les fichiers y sont
désignés par une empreinte de leur chemin, jamais par leur nom ni leur contenu).

Usage (depuis la racine) :
  python -X utf8 essais/apres_fusion.py [--rapide] [--appli=<dossier appli>] [--reference [--force]]
                                        [--seul=banc1,banc2] [--travail=<dossier>] [-j=N] [--verite=<dossier appli>]
  --rapide        : ~7 min au lieu de ~11 min 30 s (bancs les plus longs écartés ou échantillonnés plus fort) ;
  --appli=dossier : mesure le moteur de ce dossier (révision extraite par `git archive <rév> appli | tar -x -C d`,
                    puis --appli=d/appli) avec les bancs de ce dépôt ; les tests ne tournent pas (ceux de ce dépôt
                    testent ce moteur-ci), sauf si le dossier parent de l'appli a son propre `tests/` ;
                    À extraire dans le dépôt (livraisons/fige/<rév>, le moteur trouve .venv-wsl en remontant), avec
                    appli/outils relié à celui du dépôt : sinon les scans seraient mesurés sans leurs outils ;
  --verite=dossier : la vérité des paroles des faux scans, de la greffe et des notes répétées est lue par ce moteur-là
                    (une révision d'avant). Un recul qui disparaît ainsi vient de la vérité, pas de la lecture ;
  --reference     : réécrit la référence avec cette passe, seulement si elle ne recule nulle part (ou avec --force) ;
                    une passe --rapide ne met à jour que les bancs qu'elle a mesurés ;
  --seul=...      : seulement ces bancs (noms du tableau) ;
  --travail=d     : journaux et sorties des bancs (défaut livraisons/Q/<date-heure>, hors git) ;
  -j=N            : cœurs à occuper en tout (défaut : tous) ;
  --ref=fichier   : autre référence (par exemple celle d'une révision d'avant, écrite avec --reference --ref=...) ;
  --relire=d      : ne relance rien, relit les journaux du dossier de travail d d'une passe faite.
Code de retour : 0 si rien ne recule, 1 sinon (2 : un banc a planté).

Le banc « navigateur » (navigateur/essais/banc_navigateur.py : un PDF lu et chanté en natif et dans Chrome, même
bruit) ne tourne qu'en passe complète, et seulement si le prototype est installé ici (Node, node_modules, modèles web,
Chrome) et sans --appli (la page sert le moteur de ce dépôt) ; sinon il est sauté, avec un message.

Chaque chiffre a un seuil de bruit (écart en dessous duquel il est « stable ») et un sens (plus haut = mieux, plus
bas = mieux, ou neutre : un changement est seulement signalé « changé », sans faire échouer). Pour un recul, les
fichiers du RÉGLAGE qui bougent le plus sont listés (piste de diagnostic) ; le contrôle ne donne que ses chiffres
globaux (règle 2 du projet).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, str(ICI))
from jeux import jeu  # noqa: E402

OPTS = dict(a.lstrip('-').split('=', 1) if '=' in a else (a.lstrip('-'), True) for a in sys.argv[1:])
RAPIDE = bool(OPTS.get('rapide'))
APPLI = Path(OPTS['appli']).resolve() if OPTS.get('appli') else None
VERITE = Path(OPTS['verite']).resolve() if OPTS.get('verite') else None
COEURS = int(OPTS.get('j') or os.cpu_count() or 4)
REF = Path(OPTS['ref']).resolve() if OPTS.get('ref') else ICI / 'apres_fusion_ref.json'
RELIRE = Path(OPTS['relire']) if OPTS.get('relire') else None


def empreinte(chemin):
    """Empreinte courte d'un chemin de fichier (même valeur avec / ou \\, NFC) : la référence ne nomme rien."""
    c = unicodedata.normalize('NFC', str(chemin).replace('\\', '/'))
    return hashlib.sha1(c.encode('utf-8')).hexdigest()[:12]


# --- interpréteurs ----------------------------------------------------------------------------------------------

def python_x64():
    for p in (RACINE / '.venv' / 'Scripts' / 'python.exe', RACINE / '.venv' / 'bin' / 'python'):
        if p.exists():
            return [str(p)], {}
    return [sys.executable], {}


_WSL = {}


def python_wsl():
    """Python ARM64 de Linux dans WSL 2 (essais/installe_wsl.py), ou None : Smart App Control ne s'y applique pas,
    et le lecteur vectoriel y donne les mêmes résultats au fichier près (eval_vect, 2026-11-19). Vérifié une fois par
    passe (la machine virtuelle peut ne pas démarrer à temps sous forte charge). CHORUS_WSL=0 l'écarte."""
    if 'py' not in _WSL:
        _WSL['py'] = None
        sys.path.insert(0, str(RACINE / 'appli'))
        from moteur import synthese_externe as se
        w = se.interpreteur_wsl()
        if w is not None:
            try:
                r = subprocess.run(w[0] + ['-c', 'import numpy.fft, scipy.signal, select, ctypes, ssl, fitz'],
                                   capture_output=True, timeout=120)
                if r.returncode == 0:
                    _WSL['py'] = w[0][-1]
                    _WSL['debut'] = w[0][:w[0].index('--cd')]
                    _WSL['chemin'] = se.chemin_wsl
            except (OSError, subprocess.SubprocessError):
                pass
            if _WSL['py'] is None:
                print('  Python de WSL inutilisable (machine virtuelle trop lente à démarrer ?) : ARM64 de Windows ou x64',
                      flush=True)
    return _WSL['py']


def en_wsl(cmd, env, cwd):
    """Commande WSL : les chemins Windows des arguments et des variables (C:\\…, D:/…) deviennent /mnt/c/… ; seules
    les variables utiles passent (WSL ne transmet pas l'environnement de Windows)."""
    trad = _WSL['chemin']

    def t(v):
        return re.sub(r'(?<![\w])([A-Za-z]:[\\/][^;=]*)', lambda m: trad(m.group(1)), v)
    garde = {k: v for k, v in env.items()
             if k.startswith(('CHORUS_', 'EVAL_')) or k in ('PYTHONIOENCODING', 'OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS',
                                                            'MKL_NUM_THREADS')}
    garde = {k: t(v) for k, v in garde.items()}
    if env.get('PYTHONPATH'):
        garde['PYTHONPATH'] = ':'.join(trad(Path(p).resolve()) for p in env['PYTHONPATH'].split(os.pathsep) if p)
    garde['PYTHONUTF8'] = '1'
    return (_WSL['debut'] + ['--cd', trad(Path(cwd).resolve()), '--exec', 'env']
            + [f'{k}={v}' for k, v in garde.items()] + [_WSL['py']] + [t(a) for a in cmd])


def python_arm():
    """Python ARM64 natif du chantier H (essais/arm64.cmd) : le lecteur vectoriel y donne les mêmes résultats au
    fichier près, ~2,5 fois plus vite qu'en x64 émulé. Ailleurs (Ryzen, Linux), le Python x64 habituel.
    (Le Python de WSL passe avant : voir lance.)"""
    r = RACINE / '.venv-arm64'
    if (r / 'interpreteur.txt').exists():
        py = (r / 'interpreteur.txt').read_text(encoding='utf-8').strip()
        if Path(py).exists():
            env = {'PYTHONPATH': os.pathsep.join(str(x) for x in (r / 'winml', r / 'site-packages'))}
            if _arm_utilisable(py, env):
                return [py], env
            print('  .venv-arm64 inutilisable (numpy, scipy ou select ne se charge pas : DLL bloquée par Windows ?) : Python x64',
                  flush=True)
    return python_x64()


def _arm_utilisable(py, env):
    """Windows peut bloquer des DLL de numpy dans .venv-arm64 (« stratégie de contrôle d'application ») : les bancs
    y échoueraient fichier par fichier et afficheraient de faux reculs. On vérifie que numpy se charge en entier."""
    try:
        # scipy aussi : le 2026-11-18, ses extensions étaient bloquées alors que numpy se chargeait ; puis ctypes
        # (libffi) et ssl (libcrypto) avec l'interpréteur uv non signé (essais/verifie_arm64.py fait le tour complet)
        r = subprocess.run([py, '-c', 'import numpy.random, numpy.fft, scipy.ndimage, scipy.signal, select, ctypes, '
                                      'ssl; numpy.fft.fft([1.0, 2.0])'],
                           env={**os.environ, **env}, capture_output=True, timeout=120)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def outils_absents(appli, racine=RACINE):
    """Ce qu'une révision extraite ne trouve pas alors que ce dépôt l'a (elle lirait les scans avec homr 0.7.0 au lieu du
    617, ou sans PP-OCR : faux reculs, sans message). Liste vide : elle a les mêmes outils."""
    trouve = any((d / '.venv-wsl' / 'interpreteur.txt').exists() for d in appli.parents)
    ici = any((d / '.venv-wsl' / 'interpreteur.txt').exists() for d in (racine, *racine.parents))
    return ([".venv-wsl (extraire dans livraisons/fige/<rév> du dépôt)"] if ici and not trouve else []) + (
        ['appli/outils (le relier par une jonction)'] if (racine / 'appli' / 'outils').is_dir()
        and not (appli / 'outils').is_dir() else [])


# --- lecture des sorties ----------------------------------------------------------------------------------------

def _num(motif, texte, groupe=1, defaut=None):
    m = re.search(motif, texte, re.M)
    return float(m.group(groupe).replace(',', '.')) if m else defaut


def _json(f):
    return json.loads(Path(f).read_text(encoding='utf-8'))


def lit_tests(t, texte):
    import xml.etree.ElementTree as ET
    s = ET.parse(t / 'tests.xml').getroot()
    s = s if s.tag == 'testsuite' else s.find('testsuite')
    n, ko = int(s.get('tests', 0)), int(s.get('failures', 0)) + int(s.get('errors', 0))
    return {'chiffres': {'echecs': ko, 'reussis': n - ko - int(s.get('skipped', 0))}}


def lit_eval_vect(t, texte):
    d = _json(t / 'eval_vect.json')
    ch, fic = {}, {}
    for j in ('reglage', 'controle'):
        xs = [x for x in d if jeu(x['f']) == j]
        ch[f'{j}.pdf_98'] = sum(1 for x in xs if (x.get('fiab') or 0) >= 0.98)
        ch[f'{j}.lisibles'] = sum(1 for x in xs if x.get('fiab') is not None)
        ch[f'{j}.pm_fausses'] = sum(round((1 - x['fiab']) * x.get('mesures', 0) * x.get('portees', 0))
                                    for x in xs if x.get('fiab') is not None)
        ch[f'{j}.paroles'] = sum(x.get('paroles') or 0 for x in xs)
    for x in d:
        if jeu(x['f']) == 'reglage':
            fic[empreinte(x['f'])] = [x['f'], round(x.get('fiab') or 0, 4)]
    if not RELIRE:
        shutil.copy(t / 'eval_vect.json', ICI / 'eval_vect.json')  # diff_eval.py le lit là
    return {'chiffres': ch, 'fichiers': fic}


def lit_tempo(t, texte):
    ch = {}
    for j in ('reglage', 'controle'):
        m = re.search(rf'(?:PDF numériques|vrais scans, appli)\s+{j}\s*:.*?tempo écrit\s+(\d+).*?juste à ±5 %\s+(\d+)',
                      texte)
        if m and int(m.group(1)):
            ch[f'{j}.justes'] = int(m.group(2)) / int(m.group(1))
    return {'chiffres': ch}


def lit_etiquettes(jeu_):
    def lit(t, texte):
        tout = _json(t / f'etiquettes_{jeu_}.json')
        d = [x for x in tout if 'utile' in x.get('avant', {}) and 'utile' in x.get('apres', {})]  # comme le banc
        n = sum(x['notes'] for x in d) or 1
        ch = {f'{jeu_}.arbitre': sum(x['apres']['arbitre'] for x in d) / n,
              f'{jeu_}.audiveris': sum(x['apres']['utile'] for x in d) / n,
              f'{jeu_}.noms': sum(x['apres']['noms_justes'] for x in d) / max(1, sum(x['apres']['noms'] for x in d))}
        fic = {}
        if jeu_ == 'reglage':
            for x in d:
                k = f"{x['f']} p.{x['page']}"
                fic[empreinte(k)] = [k, round(x['apres']['arbitre'] / max(1, x['notes']), 4)]
        return {'chiffres': ch, 'fichiers': fic}
    return lit


def lit_fusion(jeu_):
    def lit(t, texte):
        d = _json(t / f'fusion_{jeu_}.json')
        return {'chiffres': {f'{jeu_}.utile': d.get('utile', 0) / max(1, d.get('notes', 0)),
                             f'{jeu_}.debordent': d.get('debordent', 0),
                             f'{jeu_}.syllabes': d.get('p_juste', 0) / max(1, d.get('p_verite', 0))}}
    return lit


def lit_paroles(jeu_):
    def lit(t, texte):
        m = re.search(r'^retenu\s+\d+ syll\. \| juste\s+([\d.]+)%', texte, re.M)
        tr = re.search(r'^retenu\s+\d+ syll\..*?traits d\'union justes ([\d.]+)%', texte, re.M | re.S)
        ch = {f'{jeu_}.sautees': len(re.findall(r'^page sautée', texte, re.M))}
        if m:
            ch[f'{jeu_}.juste'] = float(m.group(1)) / 100
        if tr:
            ch[f'{jeu_}.traits'] = float(tr.group(1)) / 100
        return {'chiffres': ch}
    return lit


def lit_vrais_scans(t, texte):
    d = _json(t / 'vrais_scans.json')
    ch, fic = {}, {}
    for j, x in d.get('jeux', {}).items():
        if (x.get('syllabes') or {}).get('verite'):
            ch[f'{j}.syllabes'] = x['syllabes']['justes'] / x['syllabes']['verite']
        if (x.get('notes') or {}).get('voix'):
            ch[f'{j}.notes'] = x['notes']['moyenne']
    for nom, s in d.get('scans', {}).items():
        if s.get('jeu') == 'reglage' and s.get('syllabes'):
            fic[empreinte(nom)] = [nom, round(s['syllabes']['taux'], 4)]
        if s.get('erreur'):
            ch[f"{s.get('jeu')}.erreurs"] = ch.get(f"{s.get('jeu')}.erreurs", 0) + 1
    for j in ('reglage', 'controle'):
        ch.setdefault(f'{j}.erreurs', 0)
    return {'chiffres': ch, 'fichiers': fic}


def lit_arbitre(jeu_):
    def lit(t, texte):
        d = _json(t / f'arbitre_{jeu_}.json')
        tous, fic = [], {}
        for f, r in d.items():
            if not r.get('arbitre'):
                continue
            s = [v['score'] for v in (r.get('apres') or {}).get('voix', []) if 'score' in v]
            tous += s
            if jeu_ == 'reglage' and s:
                fic[empreinte(f)] = [f, round(sum(s) / len(s), 4)]
        return {'chiffres': {f'{jeu_}.voix': sum(tous) / max(1, len(tous))}, 'fichiers': fic}
    return lit


def lit_attaques(t, texte):
    d = _json(t / 'attaques.json')
    ch, fic = {}, {}
    for j in ('reglage', 'controle'):
        rs = [r for r in d if r['jeu'] == j and 'attaques' in r]
        s = {k: sum(r[k] for r in rs) for k in ('attaques', 'trouvees', 'repetees', 'repetees_trouvees', 'en_trop')}
        ch[f'{j}.attaques'] = s['trouvees'] / max(1, s['attaques'])
        ch[f'{j}.repetees'] = s['repetees_trouvees'] / max(1, s['repetees'])
        ch[f'{j}.en_trop'] = s['en_trop']
        ch[f'{j}.erreurs'] = sum(1 for r in d if r['jeu'] == j and 'erreur' in r)
    for r in d:
        if r['jeu'] == 'reglage' and 'attaques' in r:
            fic[empreinte(r['pdf'])] = [r['pdf'], round(r['trouvees'] / max(1, r['attaques']), 4)]
    return {'chiffres': ch, 'fichiers': fic}


def lit_parties(t, texte):
    ch = {}
    for j in ('reglage', 'controle'):
        m = re.search(rf'^{j} : messes (\d+)/(\d+) parties justes ; .*?découpées à tort : (\d+)/(\d+)', texte, re.M)
        if m:
            if int(m.group(2)):
                ch[f'{j}.messes'] = int(m.group(1)) / int(m.group(2))
            ch[f'{j}.coupees'] = int(m.group(3))
    fic = {}
    for r in _json(t / 'parties.json'):
        if r.get('jeu') == 'reglage' and r.get('lu') and r.get('parties'):
            fic[empreinte(r['f'])] = [r['f'], len(r['parties'])]
    return {'chiffres': ch, 'fichiers': fic}


def lit_langue(t, texte):
    """`banc_langue.py mesure --controle` affiche les deux jeux (« == reglage », « == controle »)."""
    ch = {}
    for j in ('reglage', 'controle'):
        bloc = texte.split(f'== {j}', 1)[1].split('== ', 1)[0] if f'== {j}' in texte else ''
        for k, motif in (('pieces', r"pièces d'une langue : ([\d.]+)%"), ('insere', r'passage insere : ([\d.]+)%'),
                         ('desaccord', r'accord des voix : (\d+) mots en désaccord')):
            v = _num(motif, bloc)
            if v is not None:
                ch[f'{j}.{k}'] = v if k == 'desaccord' else v / 100
    return {'chiffres': ch}


def lit_prononciation(t, texte):
    ch = {}
    for j in ('reglage', 'controle'):
        m = re.search(rf'^{j}\s.*?abandons (\d+)/(\d+) mots.*?erreurs (\d+) \| syllabes changées en tout '
                      rf'\(contre --avant\) \d+ \(([\d.]+)%\)', texte, re.M)
        if m:
            ch[f'{j}.abandons'] = int(m.group(1)) / max(1, int(m.group(2)))
            ch[f'{j}.erreurs'] = int(m.group(3))
            ch[f'{j}.changees'] = float(m.group(4)) / 100
    return {'chiffres': ch}


def lit_navigateur(t, texte):
    """Banc d'identité navigateur / Python (banc_navigateur.py) : verdict, écart de l'onde au même bruit,
    controle_chant du navigateur."""
    d = _json(t / 'navigateur.json')
    ch = {'identique': 1.0 if d.get('ok') else 0.0}
    for r in d.get('partitions', {}).values():
        if 'erreur' in r:
            raise RuntimeError(r['erreur'][:200])
        ch['onde'] = max(ch.get('onde', 0.0), r['onde'])
        j, n = r['controle_nav']
        ch['controle'] = j / n if n else 0.0
    return {'chiffres': ch}


def navigateur_absent():
    """Pourquoi le banc navigateur ne peut pas tourner ici (chaîne vide : il peut)."""
    if APPLI:
        return '--appli : la page servirait le moteur de ce dépôt, pas celui à mesurer'
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('banc_navigateur', RACINE / 'navigateur' / 'essais' / 'banc_navigateur.py')
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return '; '.join(m.manque())
    except Exception as ex:  # noqa: BLE001
        return f'{type(ex).__name__}: {ex}'


def lit_doute(t, texte):
    """Repérage des mesures douteuses (banc_doute.py tout) : faux scans réglage et contrôle, vrais scans du réglage."""
    ch = {}
    for j, r in _json(t / 'doute.json').items():
        ch[f'{j}.rappel'] = r['rappel']
        ch[f'{j}.precision'] = r['precision']
        ch[f'{j}.relues'] = r['relues']
        ch[f'{j}.rappel_20'] = r['effort']['0.2'][0]
    return {'chiffres': ch}


# --- les bancs --------------------------------------------------------------------------------------------------
# cmd : arguments après `python -X utf8` ({T} = dossier de travail) ; py : 'arm' (lecteur vectoriel seul, mêmes
# résultats dans le Python de WSL, sinon en ARM64 natif de Windows) ou 'x64' ; coeurs : processus qu'il occupe ; duree : secondes estimées sur le portable
# (ordre de lancement : les plus longs d'abord) ; rapide : gardé par --rapide ; apres : bancs à attendre.
# metriques : (clé, libellé, sens (+1 plus haut = mieux, -1 plus bas = mieux, 0 neutre), seuil de bruit, format)
P, N = '{:.2%}', '{:.0f}'


def B(nom, domaine, cmd, lit, metriques, py='x64', coeurs=1, duree=60, rapide=True, apres=(), env=None):
    return dict(nom=nom, domaine=domaine, cmd=cmd, lit=lit, metriques=metriques, py=py, coeurs=coeurs, duree=duree,
                rapide=rapide, apres=apres, env=env or {})


def bancs():
    ech_att = '6' if RAPIDE else '3'
    L = []
    L.append(B('tests', 'tests', ['-m', 'pytest', 'tests', '-q', '-p', 'no:cacheprovider', '-x',
                                  '--basetemp', '{T}/pytest', '--junitxml={T}/tests.xml'], lit_tests,
               [('echecs', 'échecs', -1, 0, N), ('reussis', 'réussis', 0, 0, N)], duree=50))
    L.append(B('pdf', 'PDF numériques', ['essais/eval_vect.py'], lit_eval_vect,
               [(f'{j}.{k}', f'{j} {lib}', s, b, N) for j in ('reglage', 'controle') for k, lib, s, b in
                (('pdf_98', 'PDF ≥ 98 %', 1, 0), ('pm_fausses', 'portées-mesures fausses', -1, 0),
                 ('lisibles', 'lisibles', 1, 0), ('paroles', 'syllabes lues', 0, 0))],
               py='arm', coeurs=6, duree=200, env={'CHORUS_SORTIE': '{T}/eval_vect.json', 'EVAL_COEURS': '6'}))
    L.append(B('tempo_pdf', 'tempo', ['essais/banc_tempo.py', 'pdf', '{T}/eval_vect.json'], lit_tempo,
               [(f'{j}.justes', f'{j} tempo juste ±5 %', 1, 0, P) for j in ('reglage', 'controle')],
               duree=5, apres=('pdf',)))
    L.append(B('tempo_vrais', 'tempo', ['essais/banc_tempo.py', 'vrais'], lit_tempo,
               [('reglage.justes', 'réglage tempo juste ±5 %', 1, 0, P)], duree=25, rapide=False))
    for j, d in (('reglage', 75), ('controle', 50)):
        L.append(B(f'etiquettes_{j}', 'faux scans, arbitre',
                   ['essais/banc_etiquettes.py'] + (['controle'] if j == 'controle' else [])
                   + ['-j=4', f'--sortie={{T}}/etiquettes_{j}.json'], lit_etiquettes(j),
                   [(f'{j}.arbitre', 'arbitre (justes − en trop)', 1, 0.0005, P),
                    (f'{j}.audiveris', 'Audiveris seul', 1, 0.0005, P),
                    (f'{j}.noms', 'noms de pupitre justes', 1, 0, P)], coeurs=4, duree=d * 1.6, rapide=False))
    for j, banc, d in (('reglage', 'banc_scans.json', 85), ('controle', 'banc_scans_controle.json', 50)):
        L.append(B(f'greffe_{j}', 'faux scans, arbitre',
                   ['essais/rejoue_fusion.py', f'essais/{banc}', '-j=4', f'--sortie={{T}}/fusion_{j}.json'],
                   lit_fusion(j),
                   [(f'{j}.utile', 'greffe relue (justes − en trop)', 1, 0.0005, P),
                    (f'{j}.debordent', 'mesures qui débordent', -1, 0, N),
                    (f'{j}.syllabes', 'syllabes justes de la greffe', 1, 0.0005, P)], coeurs=4, duree=d * 1.6,
                   rapide=False))
    for j, d in (('reglage', 60), ('controle', 35)):
        L.append(B(f'paroles_{j}', 'paroles des scans',
                   ['essais/eval_paroles.py', j, '-j=4',
                    '--variantes=couplets+parasites,rattache,place-ctc-bandes,connu-latin'], lit_paroles(j),
                   [(f'{j}.juste', 'syllabe juste sur la bonne note', 1, 0.0005, P),
                    (f'{j}.traits', "traits d'union justes", 1, 0.001, P),
                    (f'{j}.sautees', 'pages sautées (banc et moteur incompatibles ?)', -1, 0, N)],
                   coeurs=4, duree=d * 1.6))
    L.append(B('vrais_scans', 'vrais scans',
               ['essais/banc_vrais_scans.py', 'rapide', '-j=4', '--sortie={T}/vrais_scans.json']
               + ([f'--appli={APPLI}'] if APPLI else []), lit_vrais_scans,
               [(f'{j}.{k}', f'{j} {lib}', s, b, fm) for j in ('reglage', 'controle') for k, lib, s, b, fm in
                (('syllabes', 'syllabes chantées justes', 1, 0.004, P), ('notes', 'notes (moyenne des voix)', 1, 0.004, P),
                 ('erreurs', 'scans en erreur', -1, 0, N))],
               coeurs=4, duree=180, env={'CHORUS_BANC_PROJETS': '{T}/vrais_scans_projets'}))
    for j, d in (('reglage', 120), ('controle', 215)):
        L.append(B(f'arbitre_{j}', 'vrais scans (audio)',
                   ['essais/rejoue_arbitre.py'] + (['controle'] if j == 'controle' else [])
                   + ['-j=3', '--travail={T}/campagne', f'--sortie={{T}}/arbitre_{j}.json'], lit_arbitre(j),
                   [(f'{j}.voix', 'moyenne des voix (arbitre)', 1, 0.004, P)], coeurs=3, duree=d, rapide=False,
                   env={'CHORUS_CACHE_AUDIO': str(RACINE / 'livraisons' / 'Q' / 'cache_audio')}))
    # échantillons plus petits en --rapide : chiffres comparés à leur propre référence (« attaques_rapide »)
    L.append(B('attaques' + ('_rapide' if RAPIDE else ''), 'notes répétées',
               ['essais/banc_attaques.py', '-j=6', f'--echantillon={ech_att}', '--etiquette=apres_fusion']
               + ([f'--appli={APPLI}'] if APPLI else []), lit_attaques,
               [(f'{j}.{k}', f'{j} {lib}', s, b, fm) for j in ('reglage', 'controle') for k, lib, s, b, fm in
                (('attaques', 'attaques chantées', 1, 0.0005, P), ('repetees', 'notes répétées rechantées', 1, 0, P),
                 ('en_trop', 'attaques en trop dans une tenue', -1, 0, N), ('erreurs', 'PDF en erreur', -1, 0, N))],
               py='arm', coeurs=6, duree=120))
    L.append(B('parties' + ('_rapide' if RAPIDE else ''), 'parties (messes)', ['essais/banc_parties.py'], lit_parties,
               [('reglage.messes', 'réglage parties de messe justes', 1, 0, P),
                ('reglage.coupees', 'réglage pièces coupées à tort', -1, 0, N),
                ('controle.coupees', 'contrôle pièces coupées à tort', -1, 0, N)],
               py='arm', coeurs=6, duree=130,
               env={'CHORUS_SORTIE': '{T}/parties.json', 'EVAL_COEURS': '6',
                    'CHORUS_ECHANTILLON': '4' if RAPIDE else '2'}))
    L.append(B('langue', 'langue', ['essais/banc_langue.py', 'mesure', '--controle'], lit_langue,
               [(f'{j}.{k}', f'{j} {lib}', s, b, fm) for j in ('reglage', 'controle') for k, lib, s, b, fm in
                (('pieces', "pièces d'une langue", 1, 0.0005, P), ('insere', 'passages insérés', 1, 0.002, P),
                 ('desaccord', 'mots en désaccord entre voix', -1, 0, N))], duree=90, rapide=False))
    L.append(B('doute', 'mesures douteuses', ['essais/banc_doute.py', 'tout', '--sortie={T}/doute.json'], lit_doute,
               [(f'{j}.{k}', f'{j} {lib}', s, b, P) for j in ('reglage', 'controle', 'vrais')
                for k, lib, s, b in (('rappel', 'mesures fausses signalées', 1, 0.002),
                                     ('precision', 'signalées vraiment fausses', 1, 0.002),
                                     ('rappel_20', 'fausses trouvées en relisant 20 %', 1, 0.002),
                                     ('relues', 'part des mesures signalées', 0, 0.002))],
               duree=15, env={'CHORUS_APPLI': str(APPLI)} if APPLI else None))
    # identité du prototype du navigateur (chantier 04b) : Chrome + Python « même bruit » en même temps
    L.append(B('navigateur', 'navigateur', ['navigateur/essais/banc_navigateur.py', '--json={T}/navigateur.json'],
               lit_navigateur,
               [('identique', 'navigateur identique au Python (même bruit)', 1, 0, N),
                ('onde', "écart de l'onde au même bruit", -1, 0.001, P),
                ('controle', 'notes justes chantées dans le navigateur', 1, 0, P)],
               coeurs=6, duree=270, rapide=False))
    L.append(B('prononciation', 'prononciation', ['essais/banc_prononciation.py'], lit_prononciation,
               [(f'{j}.{k}', f'{j} {lib}', s, b, fm) for j in ('reglage', 'controle') for k, lib, s, b, fm in
                (('abandons', 'mots abandonnés', -1, 0.0002, P), ('erreurs', 'erreurs', -1, 0, N),
                 ('changees', 'syllabes changées (contre --avant)', 0, 0.0005, P))], duree=50))
    return L


# --- ordonnancement ---------------------------------------------------------------------------------------------

def lance(liste, T):
    """Lance les bancs en parallèle (au plus COEURS processus occupés), les plus longs d'abord. Renvoie
    {nom: (code, secondes)}."""
    attente = sorted(liste, key=lambda b: -b['duree'])
    T = Path(T).resolve()
    en_cours, fini = {}, {}
    t0 = time.time()
    while attente or en_cours:
        for b in list(attente):
            if any(a not in fini for a in b['apres'] if a in {x['nom'] for x in liste}):
                continue
            occupe = sum(x['coeurs'] for x, _, _, _ in en_cours.values())
            if en_cours and occupe + b['coeurs'] > COEURS:
                continue
            wsl = b['py'] == 'arm' and python_wsl() is not None
            py, env = ([], {}) if wsl else python_arm() if b['py'] == 'arm' else python_x64()
            e = dict(os.environ, PYTHONIOENCODING='utf-8', **{k: v.format(T=T) for k, v in b['env'].items()})
            # un fil de calcul par processus (numpy, onnxruntime) : les bancs se partagent déjà tous les cœurs
            for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'CHORUS_ORT_FILS'):
                e.setdefault(k, '1')
            for k, v in env.items():
                e[k] = v
            if APPLI:
                e['CHORUS_APPLI'] = str(APPLI)
                e['PYTHONPATH'] = os.pathsep.join([str(ICI / 'autre_appli')] + ([e['PYTHONPATH']]
                                                                                 if e.get('PYTHONPATH') else []))
            if VERITE:
                e['CHORUS_VERITE'] = str(VERITE)
            cmd = py + ['-X', 'utf8'] + [a.format(T=T) for a in b['cmd']]
            journal = open(T / f"{b['nom']}.txt", 'w', encoding='utf-8')
            cwd = RACINE
            if b['nom'] == 'tests' and APPLI:
                cwd = APPLI.parent
            if wsl:
                cmd = en_wsl(cmd, e, cwd)
                journal.write(f'(Python de WSL : {_WSL["py"]})\n')
                journal.flush()
            p = subprocess.Popen(cmd, cwd=cwd, env=e, stdout=journal, stderr=subprocess.STDOUT)
            en_cours[b['nom']] = (b, p, journal, time.time())
            attente.remove(b)
            print(f"  [{time.time() - t0:5.0f} s] lancé  {b['nom']}", flush=True)
        time.sleep(1)
        for nom, (b, p, journal, t) in list(en_cours.items()):
            if p.poll() is not None:
                journal.close()
                fini[nom] = (p.returncode, round(time.time() - t))
                del en_cours[nom]
                print(f"  [{time.time() - t0:5.0f} s] fini   {nom} ({fini[nom][1]} s, code {p.returncode})", flush=True)
    return fini


# --- comparaison ------------------------------------------------------------------------------------------------

def compare(liste, mesures, ref):
    """Lignes du tableau, reculs (banc -> fichiers du réglage qui bougent le plus)."""
    lignes, reculs = [], {}
    for b in liste:
        m = mesures.get(b['nom'])
        r = ref.get('bancs', {}).get(b['nom'], {})
        if m is None:
            lignes.append((b['nom'], '—', '', '', '', 'NON MESURÉ'))
            continue
        if 'erreur' in m:
            lignes.append((b['nom'], m['erreur'][:70], '', '', '', 'PLANTÉ'))
            reculs[b['nom']] = []
            continue
        for k, lib, sens, seuil, fm in b['metriques']:
            v, v0 = m['chiffres'].get(k), r.get('chiffres', {}).get(k)
            if v is None:
                etat = 'ABSENT'
                reculs.setdefault(b['nom'], [])
            elif v0 is None:
                etat = 'nouveau'
            else:
                d = v - v0
                if abs(d) <= seuil + 1e-9:
                    etat = 'stable'
                elif sens == 0:
                    etat = 'changé'
                elif d * sens > 0:
                    etat = 'mieux'
                else:
                    etat = 'RECUL'
                    reculs.setdefault(b['nom'], [])
            f = (lambda x: '—' if x is None else fm.format(x))
            ecart = '' if v is None or v0 is None else (
                f"{(v - v0) * 100:+.2f} pt" if fm == P else f"{v - v0:+.0f}")
            lignes.append((b['nom'], lib, f(v0), f(v), ecart, etat))
        if b['nom'] in reculs:
            a, n = r.get('fichiers', {}), m.get('fichiers', {})
            bouge = sorted(((n[h][1] - a[h], n[h][0]) for h in n if h in a and n[h][1] != a[h]),
                           key=lambda x: x[0])
            reculs[b['nom']] = bouge[:8]
    return lignes, reculs


def affiche(lignes, reculs, durees):
    larg = [max(len(str(x[i])) for x in lignes) for i in range(6)]
    print()
    print(f"{'banc':{larg[0]}}  {'chiffre':{larg[1]}}  {'référence':>{max(9, larg[2])}}  "
          f"{'mesuré':>{max(6, larg[3])}}  {'écart':>{max(5, larg[4])}}  état")
    precedent = None
    for x in lignes:
        nom = x[0] if x[0] != precedent else ''
        precedent = x[0]
        print(f"{nom:{larg[0]}}  {x[1]:{larg[1]}}  {x[2]:>{max(9, larg[2])}}  {x[3]:>{max(6, larg[3])}}  "
              f"{x[4]:>{max(5, larg[4])}}  {x[5]}")
    for nom, bouge in reculs.items():
        if bouge:
            print(f"\n{nom} : fichiers du RÉGLAGE qui bougent le plus (piste de diagnostic) :")
            for d, f in bouge:
                print(f"   {d:+.4g}  {f}")
    print('\ndurées : ' + ', '.join(f'{k} {v[1]} s' for k, v in sorted(durees.items(), key=lambda kv: -kv[1][1])))


def main():
    liste = [b for b in bancs() if (b['rapide'] or not RAPIDE)]
    if OPTS.get('seul'):
        noms = set(OPTS['seul'].split(','))
        liste = [b for b in liste if b['nom'] in noms]
    if APPLI and not (APPLI.parent / 'tests').is_dir():
        liste = [b for b in liste if b['nom'] != 'tests']
    if any(b['nom'] == 'navigateur' for b in liste) and not RELIRE:
        pourquoi = navigateur_absent()
        if pourquoi:
            print(f'  navigateur : sauté ({pourquoi})', flush=True)
            liste = [b for b in liste if b['nom'] != 'navigateur']
    if APPLI and not RELIRE and any(b['py'] == 'x64' for b in liste) and outils_absents(APPLI):
        sys.exit(f"--appli : {APPLI} n'a pas {' ni '.join(outils_absents(APPLI))} ; ses chiffres des scans seraient faux")
    if VERITE and not (VERITE / 'moteur' / '__init__.py').is_file():
        sys.exit(f'--verite : pas de moteur dans {VERITE}')
    if VERITE and OPTS.get('reference'):
        sys.exit('--verite sert à expliquer un recul, pas à écrire la référence')
    T = RELIRE or Path(OPTS.get('travail') or RACINE / 'livraisons' / 'Q' / datetime.now().strftime('%Y%m%d-%H%M%S'))
    T.mkdir(parents=True, exist_ok=True)
    rev = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=RACINE, capture_output=True, text=True).stdout.strip()
    print(f"apres_fusion : {len(liste)} bancs{' (rapide)' if RAPIDE else ''}, moteur {APPLI or 'appli/ de ' + rev}, "
          f"{COEURS} cœurs, journaux dans {T}", flush=True)
    t0 = time.time()
    if RELIRE:  # relit les journaux d'une passe faite (autre référence, lecture corrigée), sans rien relancer
        r0 = _json(T / 'resultats.json') if (T / 'resultats.json').exists() else {}
        avant, t0 = r0.get('mesures', {}), t0 - r0.get('secondes', 0)
        liste = [b for b in liste if (T / f"{b['nom']}.txt").exists()]
        durees = {b['nom']: (0, avant.get(b['nom'], {}).get('secondes', 0)) for b in liste}
    else:
        durees = lance(liste, T)
        if (ICI / 'banc_attaques_apres_fusion.json').exists() and any(k.startswith('attaques') for k in durees):
            shutil.copy(ICI / 'banc_attaques_apres_fusion.json', T / 'attaques.json')
    mesures = {}
    for b in liste:
        code, _ = durees[b['nom']]
        texte = (T / f"{b['nom']}.txt").read_text(encoding='utf-8', errors='replace')
        try:
            # tests et navigateur : un code 1 est un échec mesuré (lu et comparé), pas un plantage
            if code != 0 and b['nom'] != 'tests' and not (b['nom'] == 'navigateur' and code == 1):
                raise RuntimeError(f'code {code}')
            mesures[b['nom']] = b['lit'](T, texte)
        except Exception as ex:  # noqa: BLE001
            derniere = [x for x in texte.strip().splitlines() if x.strip()][-1:] or ['']
            mesures[b['nom']] = {'erreur': f'{type(ex).__name__}: {ex} | {derniere[0][:80]}'}
    for b in liste:
        if 'erreur' not in mesures[b['nom']]:
            mesures[b['nom']]['secondes'] = durees[b['nom']][1]
    ref = _json(REF) if REF.exists() else {'bancs': {}}
    lignes, reculs = compare(liste, mesures, ref)
    affiche(lignes, reculs, durees)
    plante = any('erreur' in m for m in mesures.values())
    recule = bool(reculs)
    total = round(time.time() - t0)
    print(f"\ntotal {total // 60} min {total % 60:02d} s : "
          + ('RECUL ou ABSENT, voir le tableau' if recule else 'aucun recul') + (' ; un banc a planté' if plante else ''))
    (T / 'resultats.json').write_text(json.dumps({'revision': str(APPLI or rev), 'rapide': RAPIDE, 'mesures': mesures,
                                                  'secondes': total}, ensure_ascii=False, indent=1), encoding='utf-8')
    if OPTS.get('reference'):
        if (recule or plante) and not OPTS.get('force'):
            print('référence NON réécrite : cette passe recule (relancer avec --force si le recul est expliqué)')
        else:
            for nom, m in mesures.items():
                if 'erreur' not in m:  # fichiers : empreinte -> chiffre, sans leur nom
                    ref['bancs'][nom] = dict(m, fichiers={h: v[1] for h, v in m.get('fichiers', {}).items()})
            ref['revision'] = str(APPLI or rev)
            ref['date'] = datetime.now().strftime('%Y-%m-%d %H:%M')
            REF.write_text(json.dumps(ref, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')
            print(f'référence réécrite : {REF}')
    sys.exit(2 if plante else 1 if recule else 0)


if __name__ == '__main__':
    main()
