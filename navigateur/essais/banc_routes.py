"""Banc des routes du site (chantier 07a) : les mêmes requêtes envoyées à l'appli locale (serveur.py) et au site
(Worker du navigateur, dans Chrome), réponse par réponse.

  .venv/Scripts/python.exe -X utf8 navigateur/essais/banc_routes.py [--rapide] [--sans-generation] [--projets=a,b]

Un scénario (le même code Python pour les deux côtés) dépose des partitions variées du jeu de réglage (PDF numérique
à divisions, MusicXML, messe en parties, chant à couplets), passe par chaque route, rejoue une série de corrections
de l'éditeur, change structure, réglages, découpage et couplets, enregistre chaque projet en fichier .chorus et le
rouvre de l'AUTRE côté (aller-retour site <-> appli locale), génère les pistes d'un chant, recharge l'onglet pendant
une génération (reprise) et fait le ménage. Les réponses sont comparées après avoir masqué ce qui dépend de l'heure
(identifiants, dates, durées) :
  - JSON : identiques ;
  - fichiers (MusicXML, partition d'origine, images des pages) : mêmes octets (pour une image, sinon mêmes pixels) ;
  - fichier projet : mêmes membres, même contenu (état comparé en JSON) ;
  - son (aperçu, pistes) : même format, même durée (le bruit des modèles diffère d'un moteur à l'autre ; l'identité
    du chant navigateur / Python est l'affaire de banc_navigateur.py) ;
  - place prise : mêmes projets (les tailles dépendent du format des fichiers recalculés).

Côté appli locale : serveur.py dans ce processus (uvicorn, port 8661), projets dans un dossier neuf. Côté site :
node navigateur/serveur.mjs 8663 --site, et Chrome sans tête (navigateur/faisabilite/pilote.mjs, profil neuf : OPFS
vide) sur navigateur/site/relais_routes.html, qui relaie chaque requête à /api/… par le Service Worker du site.
Résultat : livraisons/07a/banc_routes.json ; code de sortie 1 s'il y a un écart, 2 si le banc n'a pas pu tourner.
Durée sur le portable : ~10 min (--rapide, sans la messe ni la génération : ~3 min).
"""
import base64
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RACINE / 'appli'))
os.chdir(RACINE)

BASE = Path('base')
PROJETS = {'pdf_divisions': BASE / 'chant-divise.pdf', 'musicxml': Path('chant.musicxml'), 'messe': BASE / 'messe.pdf', 'couplets': BASE / 'chant-a-couplets.pdf'}  # à remplir avec ses propres fichiers
PORT_NATIF, PORT_RELAIS, PORT_SITE = 8661, 8662, 8663
SORTIE = Path('livraisons/07a')
NODE = Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'node-v26.13.1-win-arm64' / 'node.exe'
NODE = str(NODE) if NODE.exists() else 'node'
ATTENTE_LECTURE = 900
ATTENTE_GENERATION = 1800
ATTENTE_CHROME = 3600  # attente de son tour quand un autre Chrome d'essai tourne


# --- les deux côtés ---------------------------------------------------------------------------------------------

def multipart(nom, octets):
    b = uuid.uuid4().hex
    corps = (f'--{b}\r\nContent-Disposition: form-data; name="fichier"; filename="{nom}"\r\n'
             'Content-Type: application/octet-stream\r\n\r\n').encode() + octets + f'\r\n--{b}--\r\n'.encode()
    return corps, f'multipart/form-data; boundary={b}'


class Natif:
    """L'appli locale : serveur.py (FastAPI) servi par uvicorn dans ce processus, projets dans un dossier neuf."""
    nom = 'natif'

    def __init__(self, dossier):
        from moteur import projet
        projet.RACINE = dossier
        import serveur
        import uvicorn
        self.serveur = uvicorn.Server(uvicorn.Config(serveur.app, host='127.0.0.1', port=PORT_NATIF,
                                                     log_level='warning'))
        threading.Thread(target=self.serveur.run, daemon=True).start()
        for _ in range(100):
            if self.serveur.started:
                break
            time.sleep(0.1)

    def req(self, methode, chemin, corps=None, fichier=None):
        h, data = {}, None
        if fichier:
            data, h['Content-Type'] = multipart(*fichier)
        elif corps is not None:
            data, h['Content-Type'] = json.dumps(corps).encode(), 'application/json'
        r = urllib.request.Request(f'http://127.0.0.1:{PORT_NATIF}' + urllib.parse.quote(chemin, safe='/'),
                                   data=data, method=methode, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=600) as x:
                return x.status, {k.lower(): v for k, v in x.headers.items()}, x.read()
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()

    def recharge(self):
        pass  # l'appli locale n'a pas d'onglet à fermer : sa génération continue

    def ferme(self):
        self.serveur.should_exit = True


class Site:
    """Le site : chaque requête passe par la page de relais (fetch -> Service Worker -> Worker) dans Chrome."""
    nom = 'site'

    def __init__(self):
        self.file = queue.Queue()
        self.reponses = {}
        self.pret = threading.Event()
        self.stats = {}
        self.n = 0
        self.verrou = threading.Lock()
        site = self

        class Relais(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def entetes(self, code=200):
                self.send_response(code)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.send_header('Cross-Origin-Resource-Policy', 'cross-origin')
                self.send_header('Content-Type', 'application/json')
                self.end_headers()

            def do_GET(self):
                if self.path.startswith('/suivante'):
                    m = site.file.get()
                    self.entetes()
                    self.wfile.write(json.dumps(m).encode())
                else:
                    self.entetes(404)

            def do_POST(self):
                corps = json.loads(self.rfile.read(int(self.headers['Content-Length'])) or b'{}')
                if self.path.startswith('/pret'):
                    site.stats = corps
                    site.pret.set()
                elif self.path.startswith('/reponse'):
                    ev = site.reponses[corps['n']]
                    site.reponses[corps['n']] = corps
                    ev.set()
                self.entetes()
                self.wfile.write(b'{}')

        self.relais = ThreadingHTTPServer(('127.0.0.1', PORT_RELAIS), Relais)
        threading.Thread(target=self.relais.serve_forever, daemon=True).start()
        self.fichiers = subprocess.Popen([NODE, 'navigateur/serveur.mjs', str(PORT_SITE), '--site'],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        time.sleep(1.5)
        self.sortie_pilote = Path(tempfile.mkdtemp()) / 'pilote.json'
        # un seul Chrome d'essai à la fois sur la machine (pilote.mjs le refuse sinon, code 2) : on attend son tour
        attente = time.time()
        while True:
            t = time.time()
            self.journal = open(SORTIE / 'pilote.log', 'w', encoding='utf-8')
            self.pilote = subprocess.Popen(
                [NODE, 'navigateur/faisabilite/pilote.mjs',
                 f'http://127.0.0.1:{PORT_SITE}/relais_routes.html?relais={PORT_RELAIS}',
                 '--sortie', str(self.sortie_pilote), '--delai', '7200'],
                stdout=self.journal, stderr=subprocess.STDOUT)
            while not self.pret.wait(2) and self.pilote.poll() is None:
                if time.time() - t > 600:
                    raise RuntimeError("Le moteur du site n'a pas démarré en 10 min")
            if self.pret.is_set():
                break
            self.journal.close()
            if self.pilote.returncode != 2 or time.time() - attente > ATTENTE_CHROME:
                raise RuntimeError(f"Chrome s'est arrêté avant le démarrage du moteur (voir {SORTIE / 'pilote.log'})")
            print("Un autre Chrome d'essai tourne : nouvel essai dans 30 s.", flush=True)
            time.sleep(30)

    def req(self, methode, chemin, corps=None, fichier=None):
        with self.verrou:
            self.n += 1
            n = self.n
        ev = threading.Event()
        self.reponses[n] = ev
        m = {'n': n, 'methode': methode, 'chemin': urllib.parse.quote(chemin, safe='/')}
        if fichier:
            m['fichier'] = {'nom': fichier[0], 'octets': base64.b64encode(fichier[1]).decode()}
        elif corps is not None:
            m['corps'] = base64.b64encode(json.dumps(corps).encode()).decode()
        self.file.put(m)
        if not ev.wait(1200):
            raise RuntimeError(f'pas de réponse du site : {methode} {chemin}')
        r = self.reponses.pop(n)
        return r['statut'], {k.lower(): v for k, v in r['entetes'].items()}, base64.b64decode(r['corps'])

    def recharge(self):
        """Onglet rechargé (comme fermé puis rouvert) : le Worker repart de l'OPFS."""
        self.pret.clear()
        self.file.put({'recharge': True})
        if not self.pret.wait(600):
            raise RuntimeError('le site n\'a pas redémarré après rechargement')

    def ferme(self):
        self.file.put({'fin': True})
        try:
            self.pilote.wait(120)
        except subprocess.TimeoutExpired:
            self.pilote.kill()
        self.fichiers.kill()
        self.relais.shutdown()
        self.journal.close()


# --- scénario ---------------------------------------------------------------------------------------------------

class Releve:
    """Ce qu'un côté a répondu, étape par étape."""

    def __init__(self, c):
        self.c, self.etapes, self.ids = c, [], {}

    def __call__(self, cle, methode, chemin, corps=None, fichier=None, nature=None):
        t = time.time()
        s, h, b = self.c.req(methode, chemin, corps, fichier)
        self.etapes.append({'cle': cle, 'route': f'{methode} {gabarit(chemin)}', 'statut': s,
                            'type': h.get('content-type', ''), 'disposition': h.get('content-disposition'),
                            'corps': b, 'nature': nature, 'secondes': round(time.time() - t, 2)})
        return s, h, b

    def json(self, *a, **k):
        s, h, b = self(*a, **k)
        try:
            return json.loads(b)
        except ValueError:
            return None


def gabarit(chemin):
    return re.sub(r'/api/projets/[^/]+', '/api/projets/{id}', chemin)


def attend_lecture(R, ident, cle, delai=ATTENTE_LECTURE):
    t = time.time()
    while True:
        s, h, b = R.c.req('GET', f'/api/projets/{ident}')
        e = json.loads(b) if s == 200 else {}
        if s != 200 or e.get('statut') != 'lecture':
            break
        if time.time() - t > delai:
            raise RuntimeError(f'{R.c.nom} : lecture de {ident} trop longue')
        time.sleep(0.5)
    R.etapes.append({'cle': cle, 'route': 'GET /api/projets/{id}', 'statut': s, 'type': h.get('content-type', ''),
                     'disposition': None, 'corps': b, 'nature': None, 'secondes': round(time.time() - t, 2)})
    return e


def attend_generation(R, ident, cle, recharge_a=None):
    t = time.time()
    recharge = False
    while True:
        s, h, b = R.c.req('GET', f'/api/projets/{ident}/travail')
        j = json.loads(b) if s == 200 else {}
        if s != 200 or j.get('etat') != 'en cours':
            break
        if recharge_a is not None and not recharge and j.get('lignes') and \
                sum(v >= 1 for v in j['lignes'].values()) >= recharge_a:
            R.c.recharge()  # onglet fermé et rouvert au milieu de la génération
            recharge = True
            R.reprise = {'lignes_avant': {k: v for k, v in j['lignes'].items()}}
        if time.time() - t > ATTENTE_GENERATION:
            raise RuntimeError(f'{R.c.nom} : génération de {ident} trop longue')
        time.sleep(1)
    R.etapes.append({'cle': cle, 'route': 'GET /api/projets/{id}/travail', 'statut': s,
                     'type': h.get('content-type', ''), 'disposition': None, 'corps': b, 'nature': 'travail',
                     'secondes': round(time.time() - t, 2)})
    return j


def premiere_note(index, portee=0, sauf=()):
    for x in index['portees'][portee]:
        if not x['silence'] and x['id'] not in sauf and not x['accord']:
            return x['id']
    return None


def projet_complet(R, nom, f, generation=False):
    """Toutes les routes sur une partition ; rend son identifiant."""
    r = R.json(f'{nom}/depose', 'POST', '/api/projets', fichier=(f.name, f.read_bytes()))
    i = r['id']
    R.ids[nom] = i
    e = attend_lecture(R, i, f'{nom}/lu')
    if e.get('statut') != 'pret':
        return i
    p = f'/api/projets/{i}'
    R(f'{nom}/liste', 'GET', '/api/projets')
    for x in ('edition/index', 'edition/places', 'tempo/reperes', 'lignes', 'prononciation', 'travail'):
        R(f'{nom}/{x}', 'GET', f'{p}/{x}')
    R(f'{nom}/controle', 'GET', f'{p}/controle.musicxml')
    R(f'{nom}/edition.musicxml', 'GET', f'{p}/edition.musicxml')
    R(f'{nom}/original', 'GET', f'{p}/original')
    for n in range(1, min(2, e.get('nb_pages') or 0) + 1):
        R(f'{nom}/page{n}', 'GET', f'{p}/pages/{n}.png', nature='image')
    R(f'{nom}/page_absente', 'GET', f'{p}/pages/99.png')
    # réglages, titre
    R(f'{nom}/reglages', 'PUT', f'{p}/reglages', {'titre': f'{e["titre"]} (essai)', 'vibrato': 0.8,
                                                   'qualite': 12, 'debit': 128})
    # structure : première portée chantée divisée en deux, puis remise
    st = e['structure']
    k = next(j for j, s in enumerate(st) if s['chante'])
    st2 = json.loads(json.dumps(st))
    st2[k]['pupitres'][0]['divisions'] = 2
    st2[k]['pupitres'][0]['lignes'] = []
    R(f'{nom}/structure_divisee', 'PUT', f'{p}/structure', st2)
    R(f'{nom}/lignes_divisees', 'GET', f'{p}/lignes')
    R(f'{nom}/structure_remise', 'PUT', f'{p}/structure', st)
    R(f'{nom}/structure_vide', 'PUT', f'{p}/structure', [dict(s, chante=False) for s in st])
    return i


def scenario(c, choisis, generation):
    R = c.releve = Releve(c)
    R.reprise = None
    R('voix', 'GET', '/api/voix')
    R('liste_vide', 'GET', '/api/projets')
    R('inconnu', 'GET', '/api/projets/20000101-000000-inconnu')
    R('route_inconnue', 'GET', '/api/rien')
    R('format_refuse', 'POST', '/api/projets', fichier=('notes.txt', b'pas une partition'))
    R('fichier_vide', 'POST', '/api/projets', fichier=('vide.pdf', b''))
    R('pdf_abime', 'POST', '/api/projets', fichier=('abime.pdf', b'%PDF-1.4\n%abime'))
    R('projet_abime', 'POST', '/api/projets/ouvrir', fichier=('x.chorus', b'PK\x03\x04abime'))

    if 'pdf_divisions' in choisis:
        nom = 'pdf_divisions'
        i = projet_complet(R, nom, PROJETS[nom])
        p = f'/api/projets/{i}'
        # série de corrections de l'éditeur
        idx = R.json(f'{nom}/ed/index', 'GET', f'{p}/edition/index')
        a = premiere_note(idx, 0)
        b = premiere_note(idx, 0, {a})
        d = premiere_note(idx, len(idx['portees']) - 1)
        R(f'{nom}/ed/hauteur', 'POST', f'{p}/edition', {'op': 'hauteur', 'id': a, 'pas': 1})
        R(f'{nom}/ed/paroles', 'POST', f'{p}/edition', {'op': 'paroles', 'id': b, 'texte': 'Lu-', 'couplet': '1'})
        R(f'{nom}/ed/point_orgue', 'POST', f'{p}/edition', {'op': 'point_orgue', 'id': d})
        R(f'{nom}/ed/duree', 'POST', f'{p}/edition', {'op': 'duree', 'id': d, 'type': 'half'})
        R(f'{nom}/ed/annuler', 'POST', f'{p}/edition/annuler')
        R(f'{nom}/ed/op_inconnue', 'POST', f'{p}/edition', {'op': 'rien', 'id': a})
        R(f'{nom}/ed/sans_cible', 'POST', f'{p}/edition', {'op': 'hauteur'})
        R(f'{nom}/ed/corps_illisible', 'PUT', f'{p}/reglages', 'pas un objet')
        R(f'{nom}/ed/relire', 'POST', f'{p}/relire')
        R(f'{nom}/ed/index_apres', 'GET', f'{p}/edition/index')
        R(f'{nom}/ed/lignes_apres', 'GET', f'{p}/lignes')
        R(f'{nom}/ed/edition.musicxml', 'GET', f'{p}/edition.musicxml')
        R(f'{nom}/ed/controle', 'GET', f'{p}/controle.musicxml')
        R(f'{nom}/apercu', 'POST', f'{p}/apercu', {'ligne': 'Alto', 'm1': 1, 'm2': 2}, nature='son')
        R(f'{nom}/apercu_inconnu', 'POST', f'{p}/apercu', {'ligne': 'Personne'})

    if 'musicxml' in choisis:
        nom = 'musicxml'
        i = projet_complet(R, nom, PROJETS[nom])
        p = f'/api/projets/{i}'
        R(f'{nom}/couplet2', 'PUT', f'{p}/reglages', {'couplet': '2', 'langues': ['fr'], 'r_roule': False})
        R(f'{nom}/prononciation2', 'GET', f'{p}/prononciation')
        R(f'{nom}/corrige', 'POST', f'{p}/corrige', fichier=(PROJETS[nom].name, PROJETS[nom].read_bytes()))
        attend_lecture(R, i, f'{nom}/corrige_lu')
        R(f'{nom}/original_corrige', 'GET', f'{p}/original')
        R(f'{nom}/corrige_refuse', 'POST', f'{p}/corrige', fichier=('x.pdf', b'%PDF-1.4'))

    if 'messe' in choisis:
        nom = 'messe'
        i = projet_complet(R, nom, PROJETS[nom])
        p = f'/api/projets/{i}'
        e = R.json(f'{nom}/resume', 'GET', p)
        parties = e.get('parties') or []
        if parties:
            q = f"/api/projets/{parties[0]['id']}"
            attend_lecture(R, parties[0]['id'], f'{nom}/p1/lu')
            for x in ('lignes', 'edition/index', 'prononciation'):
                R(f'{nom}/p1/{x}', 'GET', f'{q}/{x}')
            R(f'{nom}/p1/page1', 'GET', f'{q}/pages/1.png', nature='image')
            idx = R.json(f'{nom}/p1/ed/index', 'GET', f'{q}/edition/index')
            R(f'{nom}/p1/ed/hauteur', 'POST', f'{q}/edition', {'op': 'hauteur', 'id': premiere_note(idx), 'pas': -1})
            R(f'{nom}/p1/relire', 'POST', f'{q}/relire')
            R(f'{nom}/p1/decoupe_refuse', 'PUT', f'{q}/parties', [{'nom': 'A', 'debut': '1'}])
            # découpage à la main : les deux premières parties fusionnées
            liste = [{'nom': x['nom'], 'debut': x['de']} for k, x in enumerate(parties) if k != 1]
            R(f'{nom}/decoupe', 'PUT', f'{p}/parties', liste)
            e = attend_lecture(R, i, f'{nom}/decoupe_lu')
            R(f'{nom}/liste_parties', 'GET', '/api/projets')
            R(f'{nom}/decoupe_mesure_absente', 'PUT', f'{p}/parties', [{'nom': 'A', 'debut': '1'},
                                                                     {'nom': 'B', 'debut': '999'}])

    if 'couplets' in choisis:
        nom = 'couplets'
        i = projet_complet(R, nom, PROJETS[nom])
        p = f'/api/projets/{i}'
        R(f'{nom}/enchainer2', 'PUT', f'{p}/enchainer', {'n': 2})
        attend_lecture(R, i, f'{nom}/enchaine_lu')
        R(f'{nom}/lignes2', 'GET', f'{p}/lignes')
        R(f'{nom}/enchainer1', 'PUT', f'{p}/enchainer', {'n': 1})
        attend_lecture(R, i, f'{nom}/une_fois_lu')
        if generation:
            R(f'{nom}/generer', 'POST', f'{p}/generer')
            R(f'{nom}/generer_deux_fois', 'POST', f'{p}/generer')
            j = attend_generation(R, i, f'{nom}/genere', recharge_a=1)
            for f in (j.get('fichiers') or [])[:3] + ([j['zip']] if j.get('zip') else []):
                R(f'{nom}/piste/{f}', 'GET', f'{p}/pistes/{f}', nature='son')
            R(f'{nom}/piste_absente', 'GET', f'{p}/pistes/rien.mp3')
            R(f'{nom}/place', 'GET', '/api/place', nature='place')
            R(f'{nom}/purge', 'DELETE', f'{p}/pistes', nature='purge')
            R(f'{nom}/travail_apres_purge', 'GET', f'{p}/travail')

    # fichiers projet : enregistrés ici, rouverts ici (et de l'autre côté, plus loin)
    R.exports = {}
    for nom, i in list(R.ids.items()):
        s, h, z = R(f'{nom}/fichier_projet', 'GET', f'/api/projets/{i}/projet.chorus', nature='zip')
        R.exports[nom] = z
        (SORTIE / 'exports').mkdir(parents=True, exist_ok=True)  # gardés pour comprendre un écart
        (SORTIE / 'exports' / f'{c.nom}_{nom}.chorus').write_bytes(z)
    R('place', 'GET', '/api/place', nature='place')
    return R


def rouvre(R, exports):
    """Ouvre les fichiers projet de l'autre côté ; compare ce qui en sort."""
    for nom, z in exports.items():
        r = R.json(f'ouvert/{nom}/ouvre', 'POST', '/api/projets/ouvrir', fichier=(f'{nom}.chorus', z))
        i = r.get('id') if r else None
        if not i:
            continue
        e = attend_lecture(R, i, f'ouvert/{nom}/lu')
        p = f'/api/projets/{i}'
        for x in ('lignes', 'prononciation', 'edition/index'):
            R(f'ouvert/{nom}/{x}', 'GET', f'{p}/{x}')
        for k, x in enumerate(e.get('parties') or []):
            attend_lecture(R, x['id'], f'ouvert/{nom}/p{k + 1}/lu')
            R(f'ouvert/{nom}/p{k + 1}/lignes', 'GET', f"/api/projets/{x['id']}/lignes")
    # ménage
    for nom, i in list(R.ids.items()):
        R(f'menage/{nom}/supprime', 'DELETE', f'/api/projets/{i}')
        R(f'menage/{nom}/apres', 'GET', f'/api/projets/{i}')
    R('menage/place', 'GET', '/api/place', nature='place')


# --- comparaison --------------------------------------------------------------------------------------------------

HEURE = {'cree', 'quand', 'enregistre', 'debut', 'lecture_depuis'}


def masque(x):
    if isinstance(x, dict):
        return {masque_texte(k): ('…' if k in HEURE else masque(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [masque(v) for v in x]
    if isinstance(x, str):
        return masque_texte(x)
    return x


def masque_texte(s):
    s = re.sub(r'\d{8}-\d{6}-', 'ID-', s)
    return re.sub(r'Terminé en \d+ s', 'Terminé en … s', s)


# différences voulues : le site n'ouvre pas les fichiers MuseScore (.mscz), ses messages de formats ne les citent pas
VOULUES = {'format_refuse': 'formats du site (sans MuseScore)', 'musicxml/corrige_refuse': 'formats du site (sans MuseScore)'}


def xml_norme(b):
    """MusicXML sans ce qui tient à la machine : fins de ligne (Windows écrit CRLF en mode texte), version de music21
    (10.5.1 dans .venv, 10.5.2 dans Pyodide), date d'encodage et identifiants de parties que music21 tire au hasard
    (P + 32 chiffres hexadécimaux : ils changent d'une lecture à l'autre, même dans l'appli locale), renumérotés."""
    b = b.replace(b'\r\n', b'\n')
    b = re.sub(rb'<software>music21 v\.[^<]*</software>', b'<software>music21</software>', b)
    b = re.sub(rb'<encoding-date>[^<]*</encoding-date>', b'<encoding-date/>', b)
    ids = {}
    return re.sub(rb'P[0-9a-f]{32}', lambda m: ids.setdefault(m.group(), b'P%d' % len(ids)), b)


def contenu_zip(b):
    z = zipfile.ZipFile(io.BytesIO(b))
    out = {}
    for n in z.namelist():
        x = z.read(n)
        if n.endswith('.json'):
            j = json.loads(x)
            if n == 'chorus-projet.json':
                j = {k: v for k, v in j.items() if k not in ('id', 'enregistre')}
            out[n] = masque(j)
        else:
            out[n] = xml_norme(x) if n.endswith(('.musicxml', '.xml')) else x
    return out


def wav_duree(b):
    import wave
    with wave.open(io.BytesIO(b)) as w:
        return round(w.getnframes() / w.getframerate(), 3), w.getnchannels(), w.getframerate()


def pixels(b):
    import cv2
    import numpy as np
    return cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_UNCHANGED)


def compare(a, b):
    """'identique', ou ce qui diffère (texte court)."""
    if a['statut'] != b['statut']:
        return f"statut {a['statut']} / {b['statut']}"
    ta, tb = a['type'].split(';')[0].strip(), b['type'].split(';')[0].strip()
    if ta != tb:
        return f'type {ta} / {tb}'
    if (a['disposition'] or '') != (b['disposition'] or ''):
        da, db = masque_texte(a['disposition'] or ''), masque_texte(b['disposition'] or '')
        if da != db:
            return f'nom de fichier {da} / {db}'
    nature = a['nature']
    x, y = a['corps'], b['corps']
    if ta == 'application/json':
        ja, jb = masque(json.loads(x)), masque(json.loads(y))
        if nature == 'place':
            ja = sorted(masque_texte(k) for k in ja['projets']) if isinstance(ja, dict) and 'projets' in ja else ja
            jb = sorted(masque_texte(k) for k in jb['projets']) if isinstance(jb, dict) and 'projets' in jb else jb
        if nature == 'purge':
            ja, jb = ja.get('ok') and ja.get('liberes', 0) > 0, jb.get('ok') and jb.get('liberes', 0) > 0
        if nature == 'travail' and isinstance(ja, dict) and isinstance(jb, dict):
            ja.pop('message', None), jb.pop('message', None)
        if ja != jb:
            return 'JSON différent : ' + premier_ecart(ja, jb)
        return 'identique'
    if nature == 'zip':
        za, zb = contenu_zip(x), contenu_zip(y)
        if sorted(za) != sorted(zb):
            return f'membres différents : {sorted(set(za) ^ set(zb))}'
        diff = [n for n in za if za[n] != zb[n]]
        return f'contenu différent : {diff}' if diff else 'identique'
    if nature == 'son':
        if ta.startswith('audio/wav'):
            return 'identique (format, durée)' if wav_duree(x) == wav_duree(y) else \
                f'son : {wav_duree(x)} / {wav_duree(y)}'
        r = len(x) / max(1, len(y))
        return 'identique (fichier présent, taille ±5 %)' if 0.95 < r < 1.05 else f'son : {len(x)} / {len(y)} octets'
    if x == y:
        return 'identique'
    if 'musicxml' in ta and xml_norme(x) == xml_norme(y):
        return 'identique (MusicXML : fins de ligne, version de music21)'
    if nature == 'image' or ta == 'image/png':
        pa, pb = pixels(x), pixels(y)
        if pa is not None and pb is not None and pa.shape == pb.shape:
            import numpy as np
            e = int(np.abs(pa.astype(int) - pb.astype(int)).max())
            return 'identique (pixels)' if e == 0 else f'image : écart de pixel max {e}'
        return f"image : {None if pa is None else pa.shape} / {None if pb is None else pb.shape}"
    return f'octets différents ({len(x)} / {len(y)})'


def premier_ecart(a, b, chemin=''):
    if type(a) is not type(b):
        return f'{chemin or "/"} : {str(a)[:80]} / {str(b)[:80]}'
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b), key=str):
            if a.get(k, '∅') != b.get(k, '∅'):
                return premier_ecart(a.get(k, '∅'), b.get(k, '∅'), f'{chemin}/{k}')
    if isinstance(a, list):
        if len(a) != len(b):
            return f'{chemin} : {len(a)} / {len(b)} éléments'
        for k, (u, v) in enumerate(zip(a, b)):
            if u != v:
                return premier_ecart(u, v, f'{chemin}/{k}')
    return f'{chemin or "/"} : {str(a)[:80]} / {str(b)[:80]}'


def main():
    rapide = '--rapide' in sys.argv
    generation = not rapide and '--sans-generation' not in sys.argv
    choisis = next((a.split('=', 1)[1].split(',') for a in sys.argv if a.startswith('--projets=')),
                   ['pdf_divisions', 'musicxml', 'couplets'] if rapide else list(PROJETS))
    SORTIE.mkdir(parents=True, exist_ok=True)
    dossier = SORTIE / 'projets_natif'
    shutil.rmtree(dossier, ignore_errors=True)
    dossier.mkdir(parents=True)
    t0 = time.time()
    try:
        natif = Natif(dossier.resolve())
        site = Site()
    except Exception as e:  # noqa: BLE001
        print(f'Banc impossible : {e}')
        return 2
    print(f'Moteur du site prêt en {time.time() - t0:.0f} s ({site.stats.get("ep")}).', flush=True)
    res = {}

    def cote(c):
        try:
            res[c.nom] = scenario(c, choisis, generation)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            res[c.nom] = e
            for x in getattr(c, 'releve', Releve(c)).etapes[-4:]:  # les dernières réponses, pour comprendre
                print(f"  {c.nom} {x['cle']} {x['route']} : {x['statut']} {x['corps'][:300]!r}", flush=True)
    fils = [threading.Thread(target=cote, args=(c,)) for c in (natif, site)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    erreurs = {k: repr(v) for k, v in res.items() if isinstance(v, Exception)}
    if not erreurs:
        # aller-retour du fichier projet : chaque côté rouvre ce que l'autre a enregistré
        fils = [threading.Thread(target=rouvre, args=(res['natif'], res['site'].exports)),
                threading.Thread(target=rouvre, args=(res['site'], res['natif'].exports))]
        for f in fils:
            f.start()
        for f in fils:
            f.join()
    site.ferme()
    natif.ferme()
    lignes = []
    if not erreurs:
        A, B = res['natif'].etapes, res['site'].etapes
        if [x['cle'] for x in A] != [x['cle'] for x in B]:
            erreurs['etapes'] = 'les deux côtés n\'ont pas fait les mêmes étapes'
        for a, b in zip(A, B):
            r = compare(a, b)
            if a['cle'] in VOULUES and not r.startswith('identique'):
                r = f"différence voulue : {VOULUES[a['cle']]}"
            lignes.append({'etape': a['cle'], 'route': a['route'], 'resultat': r,
                           'secondes_natif': a['secondes'], 'secondes_site': b['secondes']})
    routes = sorted({x['route'] for x in lignes})
    ecarts = [x for x in lignes if not x['resultat'].startswith(('identique', 'différence voulue'))]
    voulues = sum(x['resultat'].startswith('différence voulue') for x in lignes)
    bilan = {'commande': ' '.join(['banc_routes.py'] + sys.argv[1:]), 'projets': choisis, 'generation': generation,
             'duree_s': round(time.time() - t0), 'moteur_site': site.stats, 'erreurs': erreurs,
             'etapes': len(lignes), 'identiques': len(lignes) - len(ecarts) - voulues, 'voulues': voulues, 'routes': routes,
             'reprise_site': getattr(res.get('site'), 'reprise', None), 'ecarts': ecarts, 'detail': lignes}
    (SORTIE / 'banc_routes.json').write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f"{len(lignes) - len(ecarts) - voulues}/{len(lignes)} réponses identiques ({voulues} différences voulues), "
          f"{len(routes)} routes, "
          f"{bilan['duree_s']} s ; écarts : {len(ecarts)} ; erreurs : {erreurs or 'aucune'}")
    for x in ecarts:
        print(f"  {x['etape']} ({x['route']}) : {x['resultat']}")
    return 1 if ecarts or erreurs else 0


if __name__ == '__main__':
    sys.exit(main())
