"""Jeu d'essai externe (chantier B1) : collecte de partitions chorales libres de droits avec PDF et source.

La source (MusicXML ou MuseScore) publiée par le même éditeur que le PDF donne la vérité exacte. On interroge l'API
d'IMSLP (la CPDL est derrière une protection anti-robots), on ne garde que les éditions gravées (« Typeset ») sous
licence libre (domaine public, CC0, CC BY, CC BY-SA) qui ont un PDF de partition et une source lisible.
Une requête à la fois, avec une pause : on reste raisonnable avec le site.

Usage (depuis la racine) :
  python -X utf8 essais/collecte_externe.py inventaire          -> livraisons/b1/candidats.json
  python -X utf8 essais/collecte_externe.py telecharge [N]      -> livraisons/b1/brut/<id>/ (PDF + source)
  python -X utf8 essais/collecte_externe.py pdmx [mxl pdf]      -> tirage PDMX, livraisons/b1/brut/pdmx_<n>/
  python -X utf8 essais/collecte_externe.py prepare             -> livraisons/b1/jeu/<id>/ + livraisons/b1/jeu.json
  python -X utf8 essais/collecte_externe.py regrave             -> partition_ms4.pdf (MuseScore 4) de chaque retenue
  python -X utf8 essais/collecte_externe.py liste               -> livraisons/b1_liste.md (adresses, licences)

Jeu de RÉGLAGE externe (chantier 06d) : même collecte avec JEU_EXTERNE=ext_reglage (dossier livraisons/ext_reglage).
Son tirage PDMX exclut les 300 partitions tirées pour B1 (et toute partition de même titre et même compositeur) :
B1 reste un contrôle pur, le réglage externe sert à diagnostiquer et régler.
  python -X utf8 essais/collecte_externe.py pdmx_tous [mxl pdf]  -> tirages de b1 et ext_reglage, une seule lecture
                                                                    des archives de Zenodo pour les deux

Jeu des AUTRES LOGICIELS (chantier 06f) : éditions IMSLP gravées hors MuseScore, partagées par éditeur entre
JEU_EXTERNE=ext_logiciels (réglage) et JEU_EXTERNE=ext_logiciels_ctrl (contrôle pur). IMSLP demande une vérification
humaine et l'acceptation de ses conditions avant de servir un fichier : l'outil ne les fait pas à la place de
l'utilisateur. Il produit la liste des liens, l'utilisateur télécharge les fichiers dans son navigateur, puis l'outil
les range :
  JEU_EXTERNE=ext_logiciels python -X utf8 essais/collecte_externe.py inventaire      (API publique, une fois)
  JEU_EXTERNE=<jeu> python -X utf8 essais/collecte_externe.py taille | liens          -> <jeu>/a_telecharger.html
  JEU_EXTERNE=<jeu> python -X utf8 essais/collecte_externe.py ramasse <dossier>       -> <jeu>/brut/<id>/
  puis prepare, comme ci-dessus
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from fractions import Fraction as F
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
JEU = os.environ.get('JEU_EXTERNE', 'b1')  # b1 : contrôle pur ; ext_reglage : réglage externe (06d)
B1 = RACINE / 'livraisons' / JEU
CSV_PDMX = RACINE / 'livraisons' / 'b1' / 'pdmx' / 'PDMX.csv'  # partagé par les deux jeux
TIRAGE = {'b1': (300, 0), 'ext_reglage': (250, 1)}  # partitions tirées, graine
# Jeu des AUTRES LOGICIELS (chantier 06f) : éditions IMSLP gravées hors MuseScore (Finale, Sibelius, Dorico, LilyPond…),
# partagées par éditeur entre réglage (ext_logiciels) et contrôle (ext_logiciels_ctrl), d'un seul inventaire
INVENTAIRE = RACINE / 'livraisons' / ('ext_logiciels' if JEU.startswith('ext_logiciels') else JEU) / 'candidats.json'
CONTROLES = {'b1', 'ext_logiciels_ctrl'}  # jeux de contrôle pur : jamais diagnostiqués
API = 'https://imslp.org/api.php'
AGENT = 'ChorusExMachina-banc-essai/1.0 (jeu de controle, usage non commercial)'
PAUSE = 1.5
CATEGORIES = ['Scores featuring mixed chorus', 'Scores featuring mixed chorus (arr)',
              'Scores featuring female chorus', 'Scores featuring female chorus (arr)',
              'Scores featuring male chorus', 'Scores featuring male chorus (arr)']
SOURCES = ('.mxl', '.xml', '.musicxml', '.mscz', '.mscx')


def get(params=None, url=API, binaire=False):
    if params is not None:
        url = url + '?' + urllib.parse.urlencode({**params, 'format': 'json'})
    # (pas de cookie d'acceptation des conditions d'IMSLP : c'est à l'utilisateur de les accepter, pas à l'outil)
    req = urllib.request.Request(url, headers={'User-Agent': AGENT})
    for essai in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
                if binaire and ('text/html' in (r.headers.get('content-type') or '') or 'friendlytest' in r.geturl()):
                    # page de test anti-robots ou de conditions au lieu du fichier : c'est à l'utilisateur de
                    # télécharger (voir `liens` et `ramasse`), on ne contourne pas la vérification
                    raise PermissionError(f'vérification humaine demandée par le site : {r.geturl()}')
            time.sleep(PAUSE)
            return data if binaire else json.loads(data)
        except PermissionError:
            raise
        except Exception as e:  # noqa: BLE001 - réseau : on réessaie un peu plus tard
            print('  réseau :', type(e).__name__, e, flush=True)
            time.sleep(10 * (essai + 1))
    raise RuntimeError(f'échec : {url}')


# --- inventaire ------------------------------------------------------------------------------------

def licence(c):
    """'libre', 'nc' (non commercial ou sans modification) ou None (droits réservés, inconnu)."""
    c = (c or '').lower()
    if 'public domain' in c or 'cc0' in c or 'zero' in c:
        return 'libre'
    if 'creative commons' in c or c.startswith('cc'):
        if re.search(r'non.?commercial|noderiv|no deriv|-nd|nc-', c):
            return 'nc'
        return 'libre'
    return None


def blocs(texte):
    """Éditions d'une page d'œuvre : (titre de section, champs) pour chaque modèle imslpfile."""
    out = []
    pos = 0
    while (i := texte.find('{{#fte:imslpfile', pos)) >= 0:
        j = texte.find('\n}}', i)
        if j < 0:
            break
        avant = texte[texte.rfind('*****', 0, i):i].rstrip().split('\n')  # titres de la rubrique FILES
        section = next((x.strip('= ') for x in reversed(avant) if re.fullmatch(r'=+[^=].*=+', x.strip())), '')
        champs = {}
        for ligne in texte[i:j].split('\n|')[1:]:
            k, _, v = ligne.partition('=')
            champs[k.strip()] = v.strip()
        out.append((section, champs))
        pos = j + 3
    return out


def oeuvre(texte):
    champs = {}
    for k in ('Work Title', 'Language', 'Instrumentation', 'Piece Style', 'Tags'):
        m = re.search(r'^\|' + re.escape(k) + r'=(.*)$', texte, re.M)
        champs[k] = m.group(1).strip() if m else ''
    return champs


def candidats_page(titre, texte):
    out = []
    w = oeuvre(texte)
    for section, ch in blocs(texte):
        lic = licence(ch.get('Copyright'))
        if lic is None or 'typeset' not in ch.get('Image Type', '').lower():
            continue
        fichiers = [(ch[k], ch.get(k.replace('Name', 'Description'), '')) for k in ch if k.startswith('File Name')]
        pdfs = [(f, d) for f, d in fichiers if f.lower().endswith('.pdf')]
        srcs = [(f, d) for f, d in fichiers if f.lower().endswith(SOURCES)
                or (f.lower().endswith('.zip') and re.search(r'xml|muse|mscz', d, re.I))]
        if not pdfs or not srcs:
            continue
        out.append({'page': titre, 'section': section, 'licence': ch.get('Copyright'), 'libre': lic,
                    'editeur': re.sub(r'\{\{Link\w*\|([^|}]*)\|?([^}]*)\}\}', r'\1 \2', ch.get('Editor', '')
                                      or ch.get('Arranger', '') or ch.get('Publisher Information', '')).strip(),
                    'langue': ch.get('Language') or w['Language'], 'instrumentation': w['Instrumentation'],
                    'style': w['Piece Style'], 'pdfs': pdfs, 'sources': srcs,
                    'notes': ch.get('Misc. Notes', '')[:300]})
    return out


def inventaire():
    B1.mkdir(parents=True, exist_ok=True)
    sortie = INVENTAIRE
    sortie.parent.mkdir(parents=True, exist_ok=True)
    etat = json.loads(sortie.read_text(encoding='utf-8')) if sortie.exists() else {'faites': {}, 'candidats': []}
    vus = {(c['page'], c['section'], c['pdfs'][0][0]) for c in etat['candidats']}
    for cat in CATEGORIES:
        suite = etat['faites'].get(cat)
        if suite == 'fini':
            continue
        n = 0
        while True:
            p = {'action': 'query', 'generator': 'categorymembers', 'gcmtitle': 'Category:' + cat, 'gcmlimit': 50,
                 'gcmnamespace': 0, 'prop': 'revisions', 'rvprop': 'content'}
            if suite:
                p['gcmcontinue'] = suite
            d = get(p)
            for page in d.get('query', {}).get('pages', {}).values():
                rev = page.get('revisions')
                if not rev:
                    continue
                for c in candidats_page(page['title'], rev[0].get('*', '')):
                    cle = (c['page'], c['section'], c['pdfs'][0][0])
                    if cle not in vus:
                        vus.add(cle)
                        etat['candidats'].append(c)
            suite = d.get('query-continue', {}).get('categorymembers', {}).get('gcmcontinue')
            etat['faites'][cat] = suite or 'fini'
            n += 1
            if n % 10 == 0 or not suite:
                sortie.write_text(json.dumps(etat, ensure_ascii=False, indent=1), encoding='utf-8')
                libres = sum(c['libre'] == 'libre' for c in etat['candidats'])
                print(f'{cat} : {n * 50} pages, {len(etat["candidats"])} candidats ({libres} libres)', flush=True)
            if not suite:
                break


# --- téléchargement --------------------------------------------------------------------------------

def url_fichier(nom):
    d = get({'action': 'query', 'titles': 'File:' + nom, 'prop': 'imageinfo', 'iiprop': 'url|size'})
    for p in d['query']['pages'].values():
        ii = p.get('imageinfo')
        if ii:
            u = ii[0]['url']
            return ('https:' + u if u.startswith('//') else u), ii[0].get('size', 0)
    return None, 0


def ident(c):
    m = re.match(r'(PMLP\d+|WIMA\.[0-9a-f]+|IMSLP\d+)', c['pdfs'][0][0])
    base = m.group(1) if m else re.sub(r'\W+', '_', c['page'])[:30]
    return base + '_' + re.sub(r'\W+', '_', Path(c['pdfs'][0][0]).stem)[-40:]


INSTRUMENTAL = re.compile(r'^\*?For (?!.*(chor|voice|voci|choir|satb|ssa|ttb|vocal|soprano|unison|women|\bmen\b))', re.I)
PAR_EDITEUR = 6  # au plus tant d'éditions d'un même éditeur : on varie les éditeurs et leurs habitudes


def _musescore(c):
    """Édition faite avec MuseScore d'après ce qu'en dit IMSLP (source .mscz, mention dans les notes ou descriptions)."""
    t = (c['notes'] + ' ' + ' '.join(f + ' ' + d for f, d in c['sources'])).lower()
    return any(f.lower().endswith(('.mscz', '.mscx')) for f, _ in c['sources']) or 'musescore' in t or 'mscz' in t


PAR_EDITEUR_LOGICIELS = 20  # jeu des autres logiciels : peu d'éditeurs, on en prend plus de chacun


def selection_logiciels(cands, jeu):
    """Jeu des autres logiciels : éditions chorales hors MuseScore, licence libre ou non commerciale (banc d'essai
    privé), au plus PAR_EDITEUR_LOGICIELS par éditeur (tirage fixe). Partage PAR ÉDITEUR : le contrôle
    (ext_logiciels_ctrl) mesure des éditeurs, donc des habitudes de gravure, jamais vus au réglage ; on y met les
    éditeurs dans un ordre tiré au hasard (fixe) jusqu'au quart des éditions, sans y mettre un gros éditeur (plus de
    15 % du jeu), qui le réduirait à lui seul."""
    import hashlib
    import random
    garde = []
    for c in cands:
        if c['libre'] not in ('libre', 'nc') or INSTRUMENTAL.match(c['section']) or _musescore(c):
            continue
        pdfs = [p for p in c['pdfs'] if not re.search(r'part|parts$|organ|piano', p[1], re.I)
                or re.search(r'complete score|full score|vocal score|choral score', p[1], re.I)]
        pdfs = [p for p in pdfs if not re.search(r'& parts|and parts|parts$', p[1], re.I)]
        if pdfs:
            garde.append(dict(c, pdfs=pdfs[:1]))
    par = {}
    for c in garde:
        par.setdefault(re.split(r'[|,]', c['editeur'])[0].strip().lower(), []).append(c)
    for k, lst in par.items():
        random.Random(k).shuffle(lst)
        par[k] = lst[:PAR_EDITEUR_LOGICIELS]
    total = sum(len(v) for v in par.values())
    ctrl, n = set(), 0
    for k in sorted(par, key=lambda k: hashlib.md5(k.encode('utf-8')).hexdigest()):
        if n < total / 4 and len(par[k]) <= 0.15 * total:
            ctrl.add(k)
            n += len(par[k])
    return [dict(c, editeur_cle=k) for k, lst in par.items() for c in lst
            if (k in ctrl) == (jeu == 'ext_logiciels_ctrl')]


def selection(cands):
    """Éditions chorales libres, PDF de partition seule (pas les parties séparées), éditeurs alternés."""
    if JEU.startswith('ext_logiciels'):
        return selection_logiciels(cands, JEU)
    garde = []
    for c in cands:
        if c['libre'] != 'libre' or INSTRUMENTAL.match(c['section']):
            continue
        pdfs = [p for p in c['pdfs'] if not re.search(r'part|parts$|organ|piano', p[1], re.I)
                or re.search(r'complete score|full score|vocal score|choral score', p[1], re.I)]
        pdfs = [p for p in pdfs if not re.search(r'& parts|and parts|parts$', p[1], re.I)]
        if pdfs:
            garde.append(dict(c, pdfs=pdfs[:1]))
    par = {}
    for c in garde:
        par.setdefault(c['editeur'].split('|')[0].strip().lower(), []).append(c)
    out = []
    for k in range(PAR_EDITEUR):
        out += [lst[k] for lst in par.values() if k < len(lst)]
    return out


def telecharge(n_max=None):
    cands = selection(json.loads(INVENTAIRE.read_text(encoding='utf-8'))['candidats'])
    journal_f = B1 / 'telechargements.json'
    journal = json.loads(journal_f.read_text(encoding='utf-8')) if journal_f.exists() else {}
    faits = 0
    for c in cands:
        i = ident(c)
        if i in journal:
            continue
        if n_max is not None and faits >= n_max:
            break
        dossier = B1 / 'brut' / i
        dossier.mkdir(parents=True, exist_ok=True)
        e = {'page': c['page'], 'section': c['section'], 'licence': c['licence'], 'fichiers': {}}
        try:
            for f, desc in c['pdfs'][:1] + c['sources']:
                url, taille = url_fichier(f)
                if not url or taille > 40e6:
                    e['fichiers'][f] = {'erreur': 'introuvable' if not url else f'trop gros ({taille})'}
                    continue
                data = get(url=url, binaire=True)
                nom = re.sub(r'[^\w.\-]+', '_', f)
                (dossier / nom).write_bytes(data)
                e['fichiers'][f] = {'url': url, 'local': nom, 'octets': len(data), 'desc': desc}
        except Exception as ex:  # noqa: BLE001
            e['erreur'] = f'{type(ex).__name__}: {ex}'
        journal[i] = e
        journal_f.write_text(json.dumps(journal, ensure_ascii=False, indent=1), encoding='utf-8')
        faits += 1
        print(f'[{faits}] {i}  {", ".join(v.get("local", v.get("erreur", "?")) for v in e["fichiers"].values())}',
              flush=True)


def liens():
    """Page des liens directs des fichiers à télécharger (jeu des autres logiciels), pour l'utilisateur : IMSLP
    demande une vérification humaine et l'acceptation de ses conditions avant de servir un fichier, ce que l'outil
    ne fait pas à sa place. L'utilisateur ouvre la page dans son navigateur et télécharge les liens (un gestionnaire
    de téléchargements les prend tous d'un coup), puis `ramasse <dossier>` range les fichiers dans brut/<id>/."""
    import html
    cands = selection(json.loads(INVENTAIRE.read_text(encoding='utf-8'))['candidats'])
    lignes, attendus = [], {}
    for c in cands:
        i = ident(c)
        for f, _desc in c['pdfs'][:1] + c['sources']:
            url, taille = url_fichier(f)
            if not url:
                continue
            attendus[f] = {'id': i, 'url': url, 'octets': taille, 'page': c['page'], 'section': c['section'],
                           'licence': c['licence']}
            lignes.append(f'<li><a href="{html.escape(url)}">{html.escape(f)}</a> ({taille // 1000} ko) — '
                          f'{html.escape(c["page"])}</li>')
    B1.mkdir(parents=True, exist_ok=True)
    (B1 / 'attendus.json').write_text(json.dumps(attendus, ensure_ascii=False, indent=1), encoding='utf-8')
    page = B1 / 'a_telecharger.html'
    page.write_text('<!doctype html><meta charset="utf-8"><title>Fichiers IMSLP à télécharger</title>'
                    f'<h1>{JEU} : {len(attendus)} fichiers</h1><ol>' + '\n'.join(lignes) + '</ol>', encoding='utf-8')
    print(f'{page} : {len(attendus)} fichiers, {sum(a["octets"] for a in attendus.values()) / 1e6:.0f} Mo')


def ramasse(dossier):
    """Range les fichiers téléchargés par l'utilisateur (reconnus à leur nom IMSLP) dans brut/<id>/ et le journal
    des téléchargements, comme `telecharge` l'aurait fait."""
    attendus = json.loads((B1 / 'attendus.json').read_text(encoding='utf-8'))
    par_nom = {re.sub(r'[^\w.\-]+', '_', f).lower(): f for f in attendus}
    journal_f = B1 / 'telechargements.json'
    journal = json.loads(journal_f.read_text(encoding='utf-8')) if journal_f.exists() else {}
    n = 0
    for p in dossier.iterdir():
        # les miroirs d'IMSLP préfixent le nom du fichier par son numéro : « IMSLP357899-PMLP44359-… »
        f = next((par_nom[k] for k in (re.sub(r'[^\w.\-]+', '_', n).lower()
                                        for n in (p.name, re.sub(r'^IMSLP\d+-', '', p.name))) if k in par_nom), None)
        if not f or not p.is_file() or p.read_bytes()[:400].lstrip().lower().startswith((b'<!doctype', b'<html')):
            continue
        a = attendus[f]
        nom = re.sub(r'[^\w.\-]+', '_', f)
        (B1 / 'brut' / a['id']).mkdir(parents=True, exist_ok=True)
        (B1 / 'brut' / a['id'] / nom).write_bytes(p.read_bytes())
        e = journal.setdefault(a['id'], {'page': a['page'], 'section': a['section'], 'licence': a['licence'],
                                         'fichiers': {}})
        e['fichiers'][f] = {'url': a['url'], 'local': nom, 'octets': p.stat().st_size, 'desc': ''}
        n += 1
    journal_f.write_text(json.dumps(journal, ensure_ascii=False, indent=1), encoding='utf-8')
    manque = [f for f in attendus if not any(f in e['fichiers'] for e in journal.values())]
    print(f'{n} fichiers rangés ; il en manque {len(manque)} : {manque[:10]}')


# --- préparation -----------------------------------------------------------------------------------

def _source_du_zip(z, dest):
    """Extrait d'une archive la source lisible (MusicXML ou MuseScore) la plus grosse ; noms nettoyés."""
    membres = [m for m in z.infolist() if m.filename.lower().endswith(SOURCES) and not m.is_dir()
               and '__macosx' not in m.filename.lower() and m.file_size < 50e6]
    if not membres:
        return None
    m = max(membres, key=lambda m: m.file_size)
    nom = re.sub(r'[^\w.\-]+', '_', Path(m.filename).name)
    (dest / nom).write_bytes(z.read(m))
    return nom


LOGICIELS = [  # (nom, motif dans producteur / créateur / polices du PDF), dans l'ordre de priorité
    ('Dorico', r'dorico'), ('Sibelius', r'sibelius|opus|helsinki|inkpen'), ('Finale', r'finale|maestro|jazz|broadway'),
    ('LilyPond', r'lilypond|emmentaler|feta'), ('MuseScore', r'musescore|mscore|leland|edwin'),
    ('Noteworthy', r'noteworthy|nwc'), ('Capella', r'capella'), ('Encore', r'encore'), ('Notion', r'notion'),
    ('MusiXTeX', r'musix|pmx|tex'), ('abc', r'abcm2ps|abc2'), ('Harmony Assistant', r'harmony|myriad'),
    ('Musink', r'musink')]


def logiciel(pdf):
    """Logiciel de gravure d'après les métadonnées et les polices du PDF ; version de MuseScore quand on la lit."""
    import pymupdf
    doc = pymupdf.open(str(pdf))
    meta = ' '.join(str(v) for v in (doc.metadata or {}).values() if v)
    polices = ' '.join(f[3] for p in doc.pages(0, min(2, len(doc))) for f in p.get_fonts())
    for nom, motif in LOGICIELS:
        if re.search(motif, meta, re.I):
            break
    else:
        nom = next((n for n, m in LOGICIELS if re.search(m, polices, re.I)), 'inconnu')
    if nom == 'MuseScore':
        v = re.search(r'MuseScore\s*(?:Version:?\s*)?(\d)', meta, re.I)
        nom += f' {v.group(1)}' if v else (' 4' if 'Leland' in polices else '')
    return nom, meta[:200], polices[:300]


MOTS = {  # mots courants et propres à chaque langue, pour deviner la langue des paroles
    'latin': 'et est non qui quae deus domine dominus sanctus nobis ecce mihi sed cum meum mea tuam eius sunt '
             'gloria pater filii spiritus amen alleluia christe kyrie eleison dei ad ab nos',
    'anglais': 'the and of to my is thou thy with that be on all for his he love lord o your you we our',
    'allemand': 'und der die das ich mein nicht ist zu den mit ein dich du auf sich wie herr gott',
    'français': 'le la les des je mon ma qui que une dans est pour sur nous vous et seigneur',
    'italien': 'il di che non per mi ti io con del una mio ch amor cor sei gli',
    'espagnol': 'y el que los las mi con por para del se tu señor',
    'néerlandais': 'en het een van ik niet dat met op zijn wij hij ons',
    'scandinave': 'och att det som på är jag med og er til af ikke',
}


def langue(m):
    """Langue des paroles de la source : mots refaits avec les syllabes (premier couplet) comparés aux mots courants
    de chaque langue."""
    mots = []
    for p in m['portees']:
        mot = ''
        for n in sorted(p['notes'], key=lambda n: float(F(n['t']))):
            s = n['paroles'].get(1) or n['paroles'].get('1')
            if s:
                mot += re.sub(r'\W', '', s['texte'].lower())
                if s['syl'] in ('single', 'end'):
                    mots.append(mot)
                    mot = ''
    mots = [x for x in mots if x]
    if not mots:
        return 'sans paroles'
    scores = {k: sum(w in v.split() for w in mots) / len(mots) for k, v in MOTS.items()}
    k = max(scores, key=scores.get)
    return k if scores[k] >= 0.06 else 'autre'


def choral(source):
    """Lit la source (vérité) : portées, portées chantées, accompagnement, langue."""
    import tempfile
    sys.path.insert(0, str(RACINE / 'appli'))
    from moteur import lecture
    with tempfile.TemporaryDirectory() as t:
        m = lecture.lire(source, t, reprises=False)
    avec = [p for p in m['portees'] if any(n['paroles'] for n in p['notes'])]
    sans = [p for p in m['portees'] if p['notes'] and p not in avec]
    return {'portees': len(m['portees']), 'portees_paroles': len(avec), 'accompagnement': len(sans),
            'noms': ' / '.join(p['nom'] for p in m['portees'])[:200], 'langue': langue(m),
            'notes': sum(len(p['notes']) for p in m['portees']), 'mesures': len(m['mesures']),
            'couplets': max((int(k) for p in avec for n in p['notes'] for k in n['paroles']), default=0)}


def formation(v):
    n = v['portees_paroles']
    return f'{n} portée{"s" * (n > 1)} chantée{"s" * (n > 1)}' + (' + accompagnement' * bool(v['accompagnement']))


# œuvres récentes sous droits que leur page déclare à tort du domaine public : écartées par prudence
SOUS_DROITS = re.compile(r'witcher|lonely mountain|happy day|pentatonix|mary did you know|hallelujah.*cohen|disney|'
                         r'frozen|lion king|star wars|harry potter|beatles|queen|abba|toto|africa|bohemian', re.I)


def _prepare_un(r, pdf, source):
    """Copie PDF et source dans jeu/<id>/, lit le logiciel du PDF et la vérité ; garde les partitions chorales."""
    import shutil
    dest = B1 / 'jeu' / r['id']
    if SOUS_DROITS.search(r['titre']):
        return dict(r, garde=False, erreur='œuvre récente probablement sous droits')
    try:
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy(pdf, dest / 'partition.pdf')
        if source.parent != dest:
            shutil.copy(source, dest / source.name)
        r['pdf'] = str((dest / 'partition.pdf').relative_to(RACINE))
        r['source'] = str((dest / source.name).relative_to(RACINE))
        r['logiciel'], r['meta'], r['polices'] = logiciel(dest / 'partition.pdf')
        r['verite'] = choral(dest / source.name)
        r['formation'] = formation(r['verite'])
        r['langue'] = r['verite']['langue']
        r['garde'] = r['verite']['portees_paroles'] >= 1 and r['verite']['notes'] > 0
        if not r['garde']:
            r['erreur'] = 'aucune parole dans la source'
    except Exception as ex:  # noqa: BLE001
        r['erreur'] = f'{type(ex).__name__}: {ex}'[:300]
        r['garde'] = False
    return r


def prepare():
    """brut/<id>/ -> jeu/<id>/{partition.pdf, source} et jeu.json (PDMX, et IMSLP si des fichiers ont pu être pris)."""
    sortie = B1 / 'jeu.json'
    jeu = {e['id']: e for e in json.loads(sortie.read_text(encoding='utf-8'))} if sortie.exists() else {}
    entrees = []
    f = B1 / 'pdmx' / 'selection.json'
    for e in json.loads(f.read_text(encoding='utf-8')) if f.exists() else []:
        brut = B1 / 'brut' / e['id']
        r = {'id': e['id'], 'collection': 'PDMX (musescore.com)', 'gravure': 'origine', 'titre': e['titre'],
             'compositeur': e['compositeur'], 'url_page': e['url_page'], 'licence': e['licence'],
             'version_fichier': e['version']}
        entrees.append((r, brut / 'partition.pdf', brut / 'source.mxl'))
    f = B1 / 'telechargements.json'
    for i, e in (json.loads(f.read_text(encoding='utf-8')).items() if f.exists() else []):
        if 'erreur' in e:
            continue
        brut = B1 / 'brut' / i
        locaux = [v for v in e['fichiers'].values() if 'local' in v]
        r = {'id': i, 'collection': 'IMSLP', 'gravure': 'origine', 'titre': e['page'], 'licence': e['licence'],
             'url_page': 'https://imslp.org/wiki/' + urllib.parse.quote(e['page'].replace(' ', '_')),
             'urls': [v['url'] for v in locaux]}
        pdf = next((brut / v['local'] for v in locaux if v['local'].lower().endswith('.pdf')), None)
        source = next((brut / v['local'] for v in locaux if v['local'].lower().endswith(SOURCES)), None)
        for v in locaux:
            if source is None and v['local'].lower().endswith('.zip'):
                with zipfile.ZipFile(brut / v['local']) as z:
                    nom = _source_du_zip(z, brut)
                source = brut / nom if nom else None
        if pdf and source:
            entrees.append((r, pdf, source))
    for r, pdf, source in entrees:
        if r['id'] in jeu or not pdf.exists() or not source.exists():
            continue
        jeu[r['id']] = r = _prepare_un(r, pdf, source)
        sortie.write_text(json.dumps(list(jeu.values()), ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'{r["id"][:40]:40s} {r.get("logiciel", "-"):12s} {r.get("formation", "")[:36]:36s} '
              f'{r.get("langue", "")[:10]:10s} {"garde" if r["garde"] else r.get("erreur", "écarté")}', flush=True)


MAX_JEU = 200  # partitions d'origine gardées dans le jeu (ordre du tirage stratifié)


def retenues(jeu):
    """Les MAX_JEU premières partitions d'origine gardées, dans l'ordre du tirage stratifié (stable d'une reprise à
    l'autre, quel que soit l'ordre où elles ont été préparées)."""
    f = B1 / 'pdmx' / 'selection.json'
    rang = {e['id']: k for k, e in enumerate(json.loads(f.read_text(encoding='utf-8')))} if f.exists() else {}
    gardees = [e for e in jeu if e['gravure'] == 'origine' and e['garde']]
    return sorted(gardees, key=lambda e: rang.get(e['id'], len(rang)))[:MAX_JEU]


def regrave(j=3):
    """Deuxième gravure de chaque partition gardée : la source refaite en PDF par MuseScore 4 installé ici. Elle
    donne d'autres mises en page, polices (Leland, Edwin) et une version du logiciel que les originaux n'ont pas."""
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    sys.path.insert(0, str(RACINE / 'appli'))
    from moteur import lecture
    sortie = B1 / 'jeu.json'
    jeu = json.loads(sortie.read_text(encoding='utf-8'))
    ids = {e['id'] for e in jeu}
    origines = retenues(jeu)

    def un(e):
        pdf = RACINE / e['pdf'].replace('partition.pdf', 'partition_ms4.pdf')
        if not pdf.exists():
            subprocess.run([lecture.MUSESCORE[-1], '-o', str(pdf), str(RACINE / e['source'])], capture_output=True,
                           timeout=600)
        r = {k: v for k, v in e.items() if k not in ('pdf', 'meta', 'polices', 'logiciel')}
        r.update(id=e['id'] + '_ms4', gravure='regravure MuseScore 4', origine=e['id'])
        if not pdf.exists():
            return dict(r, garde=False, erreur="MuseScore 4 n'a pas produit de PDF")
        r['pdf'] = str(pdf.relative_to(RACINE))
        r['logiciel'], r['meta'], r['polices'] = logiciel(pdf)
        return r

    with ThreadPoolExecutor(j) as ex:
        for r in ex.map(un, [e for e in origines if e['id'] + '_ms4' not in ids]):
            jeu.append(r)
            sortie.write_text(json.dumps(jeu, ensure_ascii=False, indent=1), encoding='utf-8')
            print(r['id'], r.get('logiciel'), r.get('erreur', ''), flush=True)


def liste():
    """Liste des partitions retenues (adresse, licence, formation, langue), pour le rapport."""
    jeu = json.loads((B1 / 'jeu.json').read_text(encoding='utf-8'))
    noms = {'https://creativecommons.org/publicdomain/zero/1.0/': 'CC0',
            'https://creativecommons.org/publicdomain/mark/1.0/': 'domaine public'}
    regravees = {e['origine'] for e in jeu if e.get('origine') and e.get('garde')}
    lignes = ['# B1 — Partitions du jeu externe', '',
              'Source : PDMX (Zenodo, enregistrement 15571083, licence CC BY 4.0 du jeu), partitions publiées sur '
              'musescore.com sous licence domaine public ou CC0. Pour chacune : le PDF et le MXL exportés par '
              'MuseScore du même fichier. « MS4 » : regravée aussi par MuseScore 4.7.6 (`collecte_externe.py '
              'regrave`).', '',
              '| identifiant | titre | compositeur | adresse | licence | formation | langue | MS4 |',
              '|---|---|---|---|---|---|---|---|']
    for e in retenues(jeu):
        cel = [e['id'], e.get('titre', ''), e.get('compositeur', ''), e['url_page'],
               noms.get(e['licence'], e['licence']), e.get('formation', ''), e.get('langue', ''),
               'oui' if e['id'] in regravees else 'non']
        lignes.append('| ' + ' | '.join(str(c).replace('|', '/').strip()[:70] for c in cel) + ' |')
    out = RACINE / 'livraisons' / 'b1_liste.md'
    out.write_text('\n'.join(lignes) + '\n', encoding='utf-8')
    print(f'{out} : {len(lignes) - 6} partitions')


# --- PDMX (partitions MuseScore du domaine public ou CC0, publiées sur musescore.com) ---------------------------
# IMSLP et la CPDL demandent une vérification humaine pour télécharger (captcha, Cloudflare) : on ne la contourne
# pas. PDMX (Zenodo, CC BY 4.0) rassemble 254 077 partitions de musescore.com sous licence domaine public ou CC0, avec
# pour chacune la source (MXL exporté du fichier MuseScore) et le PDF ; on en tire les partitions chorales.

PDMX = 'https://zenodo.org/api/records/15571083/files/{}/content'
VOIX_MIDI = {'52', '53', '54'}  # programmes General MIDI « Choir Aahs », « Voice Oohs », « Synth Voice »
N_PDMX = 300


def _nvoix(r):
    return sum(t in VOIX_MIDI for t in r['tracks'].split('-'))


def _choraux():
    """Partitions chorales de PDMX (filtre du chantier B1)."""
    import csv
    csv.field_size_limit(10 ** 8)
    lignes = list(csv.DictReader(open(CSV_PDMX, encoding='utf-8')))
    return [r for r in lignes if r['has_lyrics'] == 'True' and r['subset:no_license_conflict'] == 'True'
            and r['subset:all_valid'] == 'True' and r['subset:deduplicated'] == 'True' and _nvoix(r) >= 2
            and _nvoix(r) * 2 >= int(r['n_tracks']) and int(r['n_lyrics']) >= 16
            and 8 <= int(r['song_length.bars']) <= 250
            # prudence : la licence est celle déclarée par l'auteur de la page ; les genres « pop », « rock »,
            # « soundtrack »… sont souvent des œuvres sous droits mal déclarées, on les écarte
            and re.fullmatch(r'(classical|folk|religiousmusic)([-_ ](classical|folk|religiousmusic))*', r['genres'])]


def _tirage(ok, n, graine):
    """Tirage stratifié (version de MuseScore, nombre de pupitres, accompagnement)."""
    import random
    ok = list(ok)
    random.Random(graine).shuffle(ok)
    strates = {}
    for r in ok:
        cle = (r['version'], min(_nvoix(r), 5), _nvoix(r) < int(r['n_tracks']))
        strates.setdefault(cle, []).append(r)
    choix = []
    while len(choix) < n and any(strates.values()):
        for lst in strates.values():
            if lst and len(choix) < n:
                choix.append(lst.pop())
    return choix


def _oeuvre(r):
    return (re.sub(r'\W+', ' ', r['title'].lower()).strip(), re.sub(r'\W+', ' ', r['composer_name'].lower()).strip())


def pdmx_selection(jeu=None):
    """Tirage du jeu `jeu` (celui de JEU_EXTERNE par défaut). Celui de b1 est celui du chantier B1 (graine 0, 300
    partitions) ; celui d'ext_reglage exclut tout ce que b1 a tiré, et les autres arrangements d'une même œuvre
    (même titre et même compositeur)."""
    jeu = jeu or JEU
    ok = _choraux()
    n, graine = TIRAGE[jeu]
    if jeu != 'b1':
        b1 = _tirage(ok, *TIRAGE['b1'])
        exclus = {r['metadata'] for r in b1}
        oeuvres = {_oeuvre(r) for r in b1}
        ok = [r for r in ok if r['metadata'] not in exclus and _oeuvre(r) not in oeuvres]
    choix = _tirage(ok, n, graine)
    sel = [{'id': 'pdmx_' + Path(r['metadata']).stem, 'score': Path(r['metadata']).stem,
            'url_page': 'https://musescore.com/score/' + Path(r['metadata']).stem,
            'licence': r['license_url'], 'titre': r['title'], 'compositeur': r['composer_name'],
            'version': r['version'], 'pistes': r['tracks'], 'mesures': r['song_length.bars'],
            'mxl': r['mxl'].lstrip('./'), 'pdf': r['pdf'].lstrip('./')} for r in choix]
    dossier = RACINE / 'livraisons' / jeu / 'pdmx'
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / 'selection.json').write_text(json.dumps(sel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(jeu, ':', len(ok), 'partitions chorales candidates ;', len(sel), 'tirées', flush=True)
    return sel


def pdmx_extrait(archive, jeux=None):
    """Lit l'archive en flux depuis Zenodo et n'en garde que les fichiers des partitions tirées (de tous les `jeux`
    à la fois : une seule lecture des 9,6 Go de PDF)."""
    import tarfile
    cle = lambda chemin: '/'.join(chemin.split('/')[-3:])  # noqa: E731 - « 1/11/Qm….mxl », quelle que soit la racine
    fichier = 'source.mxl' if archive == 'mxl' else 'partition.pdf'
    voulus = {}
    for jeu in jeux or [JEU]:
        base = RACINE / 'livraisons' / jeu
        for e in json.loads((base / 'pdmx' / 'selection.json').read_text(encoding='utf-8')):
            d = base / 'brut' / e['id']
            if not (d / fichier).exists():  # reprise après une coupure
                voulus.setdefault(cle(e['mxl' if archive == 'mxl' else 'pdf']), []).append(d)
    if not voulus:
        print(f'{archive} : rien à extraire', flush=True)
        return
    req = urllib.request.Request(PDMX.format(archive + '.tar.gz'), headers={'User-Agent': AGENT})
    n = 0
    with urllib.request.urlopen(req, timeout=600) as flux, tarfile.open(fileobj=flux, mode='r|gz') as tar:
        for m in tar:
            tar.members = []  # en flux, inutile de garder les 254 077 en-têtes
            nom = cle(m.name)
            if m.isfile() and nom in voulus:
                data = tar.extractfile(m).read()
                for d in voulus[nom]:
                    d.mkdir(parents=True, exist_ok=True)
                    (d / fichier).write_bytes(data)
                n += 1
                if n % 25 == 0:
                    print(f'{archive} : {n}/{len(voulus)}', flush=True)
                if n == len(voulus):
                    break
    print(f'{archive} : {n}/{len(voulus)} extraits', flush=True)


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'inventaire':
        inventaire()
    elif cmd == 'taille':
        cands = selection(json.loads(INVENTAIRE.read_text(encoding='utf-8'))['candidats'])
        tot, n = 0, 0
        for c in cands:
            for f, _ in c['pdfs'][:1] + c['sources']:
                n += 1
                tot += url_fichier(f)[1]
        print(f'{JEU} : {len(cands)} éditions, {n} fichiers, {tot / 1e6:.0f} Mo')
    elif cmd == 'liens':
        liens()
    elif cmd == 'ramasse':
        ramasse(Path(sys.argv[2]))
    elif cmd == 'telecharge':
        telecharge(int(sys.argv[2]) if len(sys.argv) > 2 else None)
    elif cmd == 'prepare':
        prepare()
    elif cmd == 'regrave':
        regrave()
    elif cmd == 'liste':
        liste()
    elif cmd == 'pdmx':
        pdmx_selection()
        for a in sys.argv[2:] or ['mxl', 'pdf']:
            pdmx_extrait(a)
    elif cmd == 'pdmx_tous':
        for jeu in TIRAGE:
            pdmx_selection(jeu)
        for a in sys.argv[2:] or ['mxl', 'pdf']:
            pdmx_extrait(a, list(TIRAGE))
    else:
        raise SystemExit(__doc__)
