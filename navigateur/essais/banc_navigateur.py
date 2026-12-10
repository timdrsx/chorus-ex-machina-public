"""Banc d'identité navigateur / Python en une commande (chantier 04b) : le prototype du navigateur chante-t-il
exactement comme le moteur de la branche ?

Pour chaque partition (PDF numérique du réglage) :
  1. lecture native par l'appli (projet.Projet.creer puis lire), dans livraisons/04/projets/ (le projet du banc
     d'avant, même fichier, est remplacé : il a pu être lu par un autre code) ;
  2. en même temps :
     - rendu Python « même bruit » (rendu_python.py meme_bruit : le moteur sur onnxruntime processeur, modèles du
       prototype, bruit tiré par numpy avec la graine 1) ;
     - dans Chrome sans tête (faisabilite/pilote.mjs) : la même partition lue DANS la page puis chantée (WebGPU par
       défaut), résultats rangés sous le projet natif ;
  3. comparaison (compare_synthese.py) et verdict.

Verdict (code de retour 1 si un critère tombe) :
  - syllabes et entrées du modèle acoustique (phonèmes, langues, durées) identiques sur toutes les phrases : la
    lecture et les paroles du navigateur sont celles du natif ;
  - f0 au plus F0_MAX_HZ du rendu « même bruit » (le modèle de hauteur tourne en WebGPU : arrondi seulement) ;
  - onde au plus ONDE_MAX du rendu « même bruit » (5e-4 mesuré, écart naturel d'un tirage à l'autre 0,4) ;
  - controle_chant : autant de notes justes que le rendu « même bruit ».
Essai de mutation : --graine-navigateur=2 fait tirer au navigateur un autre bruit que le Python ; le banc doit
alors rendre 1 (onde ~1,3 au lieu de 5e-4).
Code 2 : le banc ne peut pas tourner ici (Node, node_modules, modèles web ou Chrome absents) ; rien n'est mesuré.

  .venv/Scripts/python.exe -X utf8 navigateur/essais/banc_navigateur.py [--json f.json] [--ep webgpu|wasm] [<PDF> ...]
Partition par défaut : un chant en espagnol (réglage, espagnol, 24 s, 4 lignes) : ~5 min sur le portable (x64 émulé),
~2 min sur le Ryzen. Préparation (une fois) : navigateur/LISEZ-MOI.md (npm, prepare.mjs, prepare_modeles.py).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import quote
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
os.chdir(RACINE)
sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')

PDF_DEFAUT = []  # à remplir avec ses propres fichiers
F0_MAX_HZ = 0.01
ONDE_MAX = 2e-3
VARIANTE = 'navigateur_banc'
PROJETS = Path('livraisons/04/projets')
SYNTH = Path('livraisons/04/synthese')
MODELES = Path('livraisons/04/modeles/web')
CHROME = os.environ.get('CHROME', 'C:/Program Files/Google/Chrome/Application/chrome.exe')


def node():
    """node.exe : variable NODE, sinon le PATH, sinon une version portable dans %LOCALAPPDATA%/Programs."""
    if os.environ.get('NODE'):
        return os.environ['NODE']
    n = shutil.which('node')
    if n:
        return n
    progs = Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs'
    cands = sorted(progs.glob('node-v*/node.exe')) if progs.exists() else []
    return str(cands[-1]) if cands else None


def manque():
    """Ce qui empêche le banc de tourner ici (liste vide : tout est là)."""
    out = []
    if not node():
        out.append('Node.js')
    if not Path('navigateur/node_modules/onnxruntime-web').exists() or not Path('navigateur/paquets/liste.json').exists():
        out.append('navigateur/node_modules ou navigateur/paquets (npm install, prepare.mjs)')
    for m in ('llane_avant.onnx', 'llane_diffusion.onnx', 'albus_avant.onnx', 'albus_diffusion.onnx', 'vocoder.onnx',
              'linguistique.onnx', 'hauteur.onnx', 'llane_acoustic.onnx', 'albus_acoustic.onnx'):
        if not (MODELES / m).exists():
            out.append(f'{MODELES / m} (prepare_modeles.py)')
    if not Path(CHROME).exists():
        out.append(f'Chrome ({CHROME})')
    return out


def port_libre():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def lit_natif(pdf):
    """Projet natif de la partition, lu à neuf (le projet d'un banc précédent, même fichier, est remplacé)."""
    from moteur import projet
    projet.RACINE = PROJETS.resolve()
    projet.RACINE.mkdir(parents=True, exist_ok=True)
    for d in projet.RACINE.iterdir():
        e = d / 'etat.json'
        if e.exists() and json.loads(e.read_text(encoding='utf-8')).get('fichier') == Path(pdf).name \
                and json.loads(e.read_text(encoding='utf-8')).get('banc_navigateur'):
            shutil.rmtree(d)
            shutil.rmtree(SYNTH / d.name, ignore_errors=True)
    P = projet.Projet.creer(Path(pdf).name, Path(pdf).read_bytes())
    P.lire()
    P = projet.Projet(P.id)
    P.etat['banc_navigateur'] = True
    (projet.RACINE / P.id / 'etat.json').write_text(json.dumps(P.etat, ensure_ascii=False), encoding='utf-8')
    return P


def verdict(c, nav):
    e = c['entrees'].get(f'{nav} / meme_bruit', {})
    a, _, b = e.get('phrases', '/').partition('/')
    onde = c['audio'].get(f'{nav} / meme_bruit', {}).get('onde_relatif_moyen')
    cn, cm = c['controle'].get(nav, {}), c['controle'].get('meme_bruit', {})
    crit = {
        'phonemes_identiques': bool(e.get('syllabes_identiques')) and a == b and a != '',
        'f0_proche': e.get('f0_ecart_max_hz') is not None and e['f0_ecart_max_hz'] <= F0_MAX_HZ,
        'onde_proche': onde is not None and onde <= ONDE_MAX,
        'controle_egal': bool(cn) and cn.get('justes') == cm.get('justes'),
    }
    return crit, {'phrases': e.get('phrases'), 'f0_ecart_max_hz': e.get('f0_ecart_max_hz'), 'onde': onde,
                  'controle_nav': [cn.get('justes'), cn.get('notes_jugees')],
                  'controle_meme_bruit': [cm.get('justes'), cm.get('notes_jugees')]}


def main(pdfs, ep='webgpu', sortie=None, graine_nav=1):
    m = manque()
    if m:
        print('Banc navigateur impossible ici, il manque :', '; '.join(m))
        return 2, {'manque': m}
    import compare_synthese
    port = port_libre()
    serveur = subprocess.Popen([node(), 'navigateur/serveur.mjs', str(port), '--depot'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    res = {'ep': ep, 'partitions': {}}
    ok = True
    try:
        for pdf in pdfs:
            t0 = time.time()
            P = lit_natif(pdf)
            dossier = SYNTH / P.id
            shutil.rmtree(dossier, ignore_errors=True)
            dossier.mkdir(parents=True)
            rel = Path(pdf).relative_to('base').as_posix()
            url = (f'http://127.0.0.1:{port}/?auto=1&pdf={quote(rel)}&ep={ep}&fils=4&graine={graine_nav}&dossier={P.id}'
                   f'&depot={VARIANTE}')
            env = {**os.environ, 'PATH': str(Path(node()).parent) + os.pathsep + os.environ.get('PATH', '')}
            nav = subprocess.Popen([node(), 'navigateur/faisabilite/pilote.mjs', url, '--sortie',
                                    str(dossier / f'{VARIANTE}.page.json'), '--delai', '1500'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env, text=True,
                                   encoding='utf-8', errors='replace')
            py = subprocess.run([sys.executable, '-X', 'utf8', 'navigateur/essais/rendu_python.py', P.id,
                                 'meme_bruit', '1', '3'], capture_output=True, text=True, encoding='utf-8',
                                errors='replace')
            _, err = nav.communicate()
            page = json.loads((dossier / f'{VARIANTE}.page.json').read_text(encoding='utf-8')) \
                if (dossier / f'{VARIANTE}.page.json').exists() else {'erreur': err[-500:]}
            if py.returncode or page.get('erreur') or not (dossier / VARIANTE / 'journal.json').exists():
                res['partitions'][pdf] = {'erreur': page.get('erreur') or py.stderr[-800:]}
                ok = False
                continue
            c = compare_synthese.main(P.id, ['meme_bruit', VARIANTE])
            crit, chiffres = verdict(c, VARIANTE)
            ok &= all(crit.values())
            res['partitions'][pdf] = {'projet': P.id, 'criteres': crit, **chiffres,
                                      'lecture_page_s': page.get('lecture', {}).get('lecture_s'),
                                      'chant_page_s': page.get('secondes'),
                                      'secondes_pistes': page.get('secondes_pistes'),
                                      'memoire_max_mo': page.get('memoire_processus', {}).get('prive_max_mo'),
                                      'navigateur': page.get('navigateur'),
                                      'duree_banc_s': round(time.time() - t0)}
    finally:
        serveur.terminate()
    res['ok'] = ok
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if sortie:
        Path(sortie).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    return (0 if ok else 1), res


if __name__ == '__main__':
    a = sys.argv[1:]
    opts = {}
    for k in ('--json', '--ep'):
        if k in a:
            opts[k] = a.pop(a.index(k) + 1)
            a.remove(k)
        for x in [x for x in a if x.startswith(k + '=')]:
            opts[k] = x.split('=', 1)[1]
            a.remove(x)
    gn = [x for x in a if x.startswith('--graine-navigateur=')]
    for x in gn:
        a.remove(x)
    code, _ = main(a or PDF_DEFAUT, opts.get('--ep', 'webgpu'), opts.get('--json'),
                   int(gn[0].split('=', 1)[1]) if gn else 1)
    sys.exit(code)
