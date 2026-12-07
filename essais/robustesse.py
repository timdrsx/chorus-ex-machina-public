"""Banc de robustesse de l'appli : des fichiers abîmés ou inattendus passés par serveur.py, comme un utilisateur.

Chaque cas est déposé par HTTP sur un serveur local lancé pour l'occasion (port 8652, durée de vie bornée, arrêté
par sa route /api/arret), puis suivi jusqu'à « prêt » ou « erreur » avec un délai maximal. Un cas réussit s'il finit
par un message clair (en français, sans nom d'exception Python) ou par une lecture utilisable dont les vues de
l'étape 2 répondent. On relève le temps et le pic de mémoire de l'arbre du serveur (Audiveris et homr compris).

  python -X utf8 essais/robustesse.py              tous les cas (fabrique d'abord les fichiers manquants)
  python -X utf8 essais/robustesse.py vide orgue   seulement ces cas
  python -X utf8 essais/robustesse.py gros [N]     temps et mémoire sur les N plus gros PDF du réglage (défaut 8)
  python -X utf8 essais/robustesse.py fabrique     refabrique les fichiers d'essai

Fichiers d'essai et résultats : livraisons/b6/ (hors git).
"""
import ctypes
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from ctypes import wintypes
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
FICHIERS = RACINE / 'livraisons' / 'b6' / 'fichiers'
RESULTATS = RACINE / 'livraisons' / 'b6'
PORT = 8652
URL = f'http://127.0.0.1:{PORT}'
LIBRE_MIN = 6 * 2**30  # mémoire libre exigée avant chaque cas
TECHNIQUE = re.compile(r'Traceback|Error\b|Exception|NoneType|object has no|errno|\[Win|Errno|OpenCV|'
                       r'^[A-Z]\w+: |Internal Server Error|Unprocessable|Bad Request|\bat 0x')

sys.path.insert(0, str(RACINE / 'essais'))


# --- mémoire de l'arbre du serveur (Windows, sans psutil) -----------------------------------

class _Compteurs(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
                ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]


class _Processus(ctypes.Structure):
    _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD),
                ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD),
                ('szExeFile', ctypes.c_wchar * 260)]


class _Etat(ctypes.Structure):
    _fields_ = [('dwLength', wintypes.DWORD), ('dwMemoryLoad', wintypes.DWORD),
                ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]


_k32 = ctypes.WinDLL('kernel32', use_last_error=True)
_psapi = ctypes.WinDLL('psapi', use_last_error=True)
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.OpenProcess.restype = wintypes.HANDLE


def libre():
    e = _Etat()
    e.dwLength = ctypes.sizeof(e)
    _k32.GlobalMemoryStatusEx(ctypes.byref(e))
    return e.ullAvailPhys


def _descendants(racine):
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)
    parents = {}
    p = _Processus()
    p.dwSize = ctypes.sizeof(p)
    ok = _k32.Process32FirstW(snap, ctypes.byref(p))
    while ok:
        parents[p.th32ProcessID] = p.th32ParentProcessID
        ok = _k32.Process32NextW(snap, ctypes.byref(p))
    _k32.CloseHandle(snap)
    arbre, ajout = {racine}, True
    while ajout:
        ajout = False
        for pid, pp in parents.items():
            if pp in arbre and pid not in arbre and pid != pp:
                arbre.add(pid)
                ajout = True
    return arbre


def _memoire(pid):
    h = _k32.OpenProcess(0x1000 | 0x0400, False, pid)
    if not h:
        return 0
    c = _Compteurs()
    c.cb = ctypes.sizeof(c)
    ok = _psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb)
    _k32.CloseHandle(h)
    return c.WorkingSetSize if ok else 0


class Releveur(threading.Thread):
    """Relève toutes les 0,3 s la mémoire vive de l'arbre du serveur ; pic depuis le dernier remise à zéro."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.pid, self.pic, self.actuel, self.fin = pid, 0, 0, False

    def run(self):
        while not self.fin:
            self.actuel = sum(_memoire(p) for p in _descendants(self.pid))
            self.pic = max(self.pic, self.actuel)
            time.sleep(0.3)

    def zero(self):
        self.pic = self.actuel


# --- client HTTP -------------------------------------------------------------------------------

def requete(methode, chemin, corps=None, entetes=None, delai=60):
    """(code, contenu) ; code 0 si la requête n'a pas abouti dans le délai."""
    url = URL + urllib.parse.quote(chemin, safe='/?=&%')  # les noms de projets peuvent être accentués
    r = urllib.request.Request(url, data=corps, method=methode, headers=entetes or {})
    try:
        with urllib.request.urlopen(r, timeout=delai) as rep:
            return rep.status, rep.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        return 0, str(e).encode()


def depose(nom, data, route='/api/projets', delai=120):
    borne = uuid.uuid4().hex
    corps = (f'--{borne}\r\nContent-Disposition: form-data; name="fichier"; filename="{nom}"\r\n'
             f'Content-Type: application/octet-stream\r\n\r\n').encode() + data + f'\r\n--{borne}--\r\n'.encode()
    return requete('POST', route, corps, {'Content-Type': f'multipart/form-data; boundary={borne}'}, delai)


def detail(contenu):
    try:
        d = json.loads(contenu)
    except ValueError:
        return contenu.decode('utf-8', 'replace')[:300]
    return d.get('detail') if isinstance(d, dict) and 'detail' in d else d


def clair(msg):
    return bool(msg) and isinstance(msg, str) and not TECHNIQUE.search(msg)


# --- fabrication des fichiers d'essai -------------------------------------------------------------

PAROLES = ['Ah', 'vous', 'di', 'rai', 'je', 'ma', 'man', 'ce', 'qui', 'cau', 'se', 'mon', 'tour', 'ment']
SYL = ['single', 'single', 'begin', 'middle', 'end', 'begin', 'end', 'single', 'single', 'begin', 'end',
       'single', 'begin', 'end']


def _notes(hauteurs, paroles=False):
    from music21 import note
    out = []
    for i, p in enumerate(hauteurs):
        n = note.Note(p, quarterLength=1)
        if paroles:
            n.addLyric(PAROLES[i % len(PAROLES)])
            n.lyrics[0].syllabic = SYL[i % len(SYL)]
        out.append(n)
    return out


def _accords(basses, intervalles, nb=8):
    from music21 import chord
    return [chord.Chord([b + d for d in intervalles], quarterLength=2) for b in basses * nb][:nb * 2]


def _partie(cls, nom, instrument, cle, elements, ts='4/4'):
    from music21 import clef, meter, stream
    p = cls()
    p.partName = nom
    p.insert(0, instrument)
    p.append(cle)
    p.append(meter.TimeSignature(ts))
    for e in elements:
        p.append(e)
    p.makeMeasures(inPlace=True)
    return p


def _score(parties, groupe=None, titre='Essai'):
    from music21 import layout, metadata, stream
    s = stream.Score()
    s.metadata = metadata.Metadata(title=titre)
    for p in parties:
        s.insert(0, p)
    if groupe:
        s.insert(0, layout.StaffGroup(parties[:groupe[0]], name=groupe[1], symbol='brace'))
    return s


def _png(chemin, largeur, hauteur):
    """PNG gris uni écrit ligne par ligne (sans tenir l'image en mémoire), avec quelques lignes noires."""
    import struct

    def bloc(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    z = zlib.compressobj(9)
    blanc, noir = b'\0' + b'\xff' * largeur, b'\0' + b'\x00' * largeur
    with open(chemin, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + bloc(b'IHDR', struct.pack('>IIBBBBB', largeur, hauteur, 8, 0, 0, 0, 0)))
        for y in range(hauteur):
            d = z.compress(noir if y % 400 in (100, 120, 140, 160, 180) else blanc)
            if d:
                f.write(bloc(b'IDAT', d))
        f.write(bloc(b'IDAT', z.flush()) + bloc(b'IEND', b''))


def _musescore_pdf(xml, pdf):
    sys.path.insert(0, str(RACINE / 'appli'))
    from moteur.lecture import MUSESCORE
    ms = MUSESCORE[-1] if MUSESCORE else None
    if not ms:
        print(f'  MuseScore introuvable : {pdf.name} non fabriqué')
        return
    subprocess.run([ms, '-o', str(pdf), str(xml)], capture_output=True, timeout=180)


def fabrique(force=False):
    """Fabrique les fichiers d'essai dans livraisons/b6/fichiers (seulement ceux qui manquent, sauf force)."""
    import numpy as np
    import pymupdf
    from music21 import clef, instrument
    FICHIERS.mkdir(parents=True, exist_ok=True)

    def faire(nom, fn):
        f = FICHIERS / nom
        if force or not f.exists():
            print(f'  fabrique {nom}')
            fn(f)
        return f

    melodie = [60, 62, 64, 65, 67, 67, 69, 67, 65, 64, 62, 60, 64, 62, 60, 60] * 2
    une_voix = lambda f: _score([_partie(  # noqa: E731
        __import__('music21').stream.Part, 'Soprano', instrument.Soprano(), clef.TrebleClef(),
        _notes(melodie, paroles=True))], titre='Chant à une voix').write('musicxml', fp=str(f))
    faire('chant_une_voix.musicxml', une_voix)

    def piano(f):
        from music21 import stream
        md = _partie(stream.PartStaff, 'Piano', instrument.Piano(), clef.TrebleClef(),
                     _accords([60, 65, 67, 60], (0, 4, 7)))
        mg = _partie(stream.PartStaff, 'Piano', instrument.Piano(), clef.BassClef(),
                     _notes([48, 53, 55, 48] * 8))
        _score([md, mg], (2, 'Piano'), 'Piano seul').write('musicxml', fp=str(f))
    faire('piano_seul.musicxml', piano)

    def orgue(f):
        from music21 import stream
        g = _partie(stream.PartStaff, 'Orgue', instrument.PipeOrgan(), clef.TrebleClef(),
                    _accords([60, 65, 67, 60], (0, 4, 7)))
        d = _partie(stream.PartStaff, 'Orgue', instrument.PipeOrgan(), clef.BassClef(),
                    _notes([48, 53, 55, 48] * 8))
        pedale = _partie(stream.Part, 'Pédale', instrument.PipeOrgan(), clef.BassClef(),
                         _notes([36, 41, 43, 36] * 8))
        _score([g, d, pedale], (2, 'Orgue'), 'Orgue').write('musicxml', fp=str(f))
    faire('orgue.musicxml', orgue)

    for base in ('chant_une_voix', 'piano_seul', 'orgue'):
        faire(f'{base}.pdf', lambda f, b=base: _musescore_pdf(FICHIERS / f'{b}.musicxml', f))

    def longue(f):
        from music21 import stream
        _score([_partie(stream.Part, 'Soprano', instrument.Soprano(), clef.TrebleClef(),
                        _notes(melodie * 250, paroles=True))], titre='Très longue').write('musicxml', fp=str(f))
    faire('longue_2000_mesures.musicxml', longue)

    faire('vide.pdf', lambda f: f.write_bytes(b''))
    faire('vide.musicxml', lambda f: f.write_bytes(b''))
    faire('vide.mscz', lambda f: f.write_bytes(b''))
    faire('faux.pdf', lambda f: f.write_text('Ceci est un texte, pas un PDF.\n' * 20, encoding='utf-8'))
    faire('faux.mxl', lambda f: f.write_text('pas une archive', encoding='utf-8'))
    faire('faux.mscz', lambda f: f.write_text('pas une archive MuseScore', encoding='utf-8'))
    faire('faux.png', lambda f: f.write_text('pas une image', encoding='utf-8'))
    src = (FICHIERS / 'chant_une_voix.musicxml').read_bytes()
    faire('invalide.musicxml', lambda f: f.write_bytes(src[:len(src) // 2]))
    faire('pas_musicxml.xml', lambda f: f.write_text('<?xml version="1.0"?><html><body>Bonjour</body></html>',
                                                     encoding='utf-8'))
    faire('sans_portee.musicxml', lambda f: f.write_text(
        '<?xml version="1.0"?><score-partwise version="3.1"><part-list/></score-partwise>', encoding='utf-8'))
    pdf = FICHIERS / 'chant_une_voix.pdf'

    def chiffre(f, user):
        d = pymupdf.open(str(pdf))
        d.save(str(f), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=user, owner_pw='proprietaire',
               permissions=pymupdf.PDF_PERM_PRINT)
    if pdf.exists():
        faire('chiffre.pdf', lambda f: chiffre(f, 'secret'))
        faire('chiffre_lisible.pdf', lambda f: chiffre(f, ''))
        faire('tronque.pdf', lambda f: f.write_bytes(pdf.read_bytes()[:pdf.stat().st_size // 2]))

        def numerique200(f):
            d, s = pymupdf.open(), pymupdf.open(str(pdf))
            for _ in range(200):
                d.insert_pdf(s, from_page=0, to_page=0)
            d.save(str(f), garbage=4, deflate=True)
        faire('pages200_numerique.pdf', numerique200)

        def scan200(f):
            s = pymupdf.open(str(pdf))
            img = s[0].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY).tobytes('png')
            d = pymupdf.open()
            xref = 0
            for _ in range(200):
                pg = d.new_page(width=595, height=842)
                xref = pg.insert_image(pg.rect, stream=img) if not xref else pg.insert_image(pg.rect, xref=xref)
            d.save(str(f), garbage=4, deflate=True)
        faire('pages200_scan.pdf', scan200)

    def blanche(f):
        d = pymupdf.open()
        d.new_page()
        d.save(str(f))
    faire('page_blanche.pdf', blanche)

    def texte(f):
        d = pymupdf.open()
        pg = d.new_page()
        pg.insert_textbox(pymupdf.Rect(50, 50, 545, 800), 'Compte rendu de la réunion du conseil.\n\n' +
                          'Le budget de la chorale est adopté à l\'unanimité. ' * 40, fontsize=11)
        d.save(str(f))
    faire('texte.pdf', texte)

    def texte40(f):
        d, s = pymupdf.open(), pymupdf.open(str(FICHIERS / 'texte.pdf'))
        for _ in range(40):
            d.insert_pdf(s)
        d.save(str(f), garbage=4, deflate=True)
    faire('texte_40_pages.pdf', texte40)

    def photo(f):
        import cv2
        y, x = np.mgrid[0:1500, 0:2000]
        im = np.dstack([(x * 255 // 2000), (y * 255 // 1500), ((x + y) % 256)]).astype(np.uint8)
        cv2.imwrite(str(f), im)
    faire('photo.jpg', photo)
    faire('grande.png', lambda f: _png(f, 9000, 12000))       # 108 mégapixels
    faire('geante.png', lambda f: _png(f, 40000, 40000))      # 1,6 gigapixel (bombe de décompression)


# --- les cas ----------------------------------------------------------------------------------------

# nom du cas : (fichier, délai en secondes, attendu) ; attendu = 'refus' (message dès le dépôt),
# 'erreur' (message après lecture), 'pret' (lecture utilisable), 'message' (refus ou erreur)
CAS = {
    'vide_pdf': ('vide.pdf', 60, 'message'),
    'vide_musicxml': ('vide.musicxml', 60, 'message'),
    'vide_mscz': ('vide.mscz', 60, 'message'),
    'faux_pdf': ('faux.pdf', 60, 'message'),
    'faux_mxl': ('faux.mxl', 60, 'message'),
    'faux_mscz': ('faux.mscz', 60, 'message'),
    'faux_png': ('faux.png', 60, 'message'),
    'chiffre': ('chiffre.pdf', 60, 'message'),
    'chiffre_lisible': ('chiffre_lisible.pdf', 120, 'pret'),
    'tronque': ('tronque.pdf', 300, 'message'),
    'page_blanche': ('page_blanche.pdf', 300, 'message'),
    'texte': ('texte.pdf', 600, 'message'),
    'texte_40_pages': ('texte_40_pages.pdf', 300, 'message'),
    'photo': ('photo.jpg', 600, 'message'),
    'invalide_musicxml': ('invalide.musicxml', 60, 'message'),
    'pas_musicxml': ('pas_musicxml.xml', 60, 'message'),
    'sans_portee': ('sans_portee.musicxml', 60, 'message'),
    'piano_xml': ('piano_seul.musicxml', 120, 'pret'),
    'piano_pdf': ('piano_seul.pdf', 300, 'pret'),
    'orgue_xml': ('orgue.musicxml', 120, 'pret'),
    'orgue_pdf': ('orgue.pdf', 300, 'pret'),
    'une_voix_xml': ('chant_une_voix.musicxml', 120, 'pret'),
    'une_voix_pdf': ('chant_une_voix.pdf', 300, 'pret'),
    'longue': ('longue_2000_mesures.musicxml', 300, 'pret'),
    'pages200_numerique': ('pages200_numerique.pdf', 300, 'message'),
    'pages200_scan': ('pages200_scan.pdf', 120, 'message'),
    'grande_image': ('grande.png', 120, 'message'),
    'geante_image': ('geante.png', 120, 'message'),
    'extension': ('lettre.docx', 30, 'refus'),
    'sans_extension': ('partition', 30, 'refus'),
    'nom_bizarre': ('../..\\<b>Ça</b> & "co".musicxml', 120, 'pret'),
    'enorme': ('enorme.pdf', 120, 'refus'),
}
# fichiers qu'on n'écrit pas sur le disque : (contenu fabriqué à la volée)
VOLANTS = {'lettre.docx': lambda: b'PK\x03\x04 pas vraiment un docx',
           'partition': lambda: (FICHIERS / 'chant_une_voix.musicxml').read_bytes(),
           '../..\\<b>Ça</b> & "co".musicxml': lambda: (FICHIERS / 'chant_une_voix.musicxml').read_bytes(),
           'enorme.pdf': lambda: b'%PDF-1.4\n' + b'\0' * (120 * 2**20)}
VUES = ['/lignes', '/controle.musicxml', '/edition/index', '/prononciation']


def attend_memoire():
    t = time.time()
    while libre() < LIBRE_MIN:
        if time.time() - t > 600:
            raise SystemExit('Moins de 6 Go libres depuis 10 minutes : banc arrêté.')
        print(f'  attente : {libre() / 2**30:.1f} Go libres (il en faut 6)')
        time.sleep(20)


def un_cas(nom, fichier, delai, attendu, rel):
    attend_memoire()
    data = VOLANTS[fichier]() if fichier in VOLANTS else (FICHIERS / fichier).read_bytes()
    rel.zero()
    t0 = time.time()
    res = {'cas': nom, 'fichier': fichier, 'attendu': attendu, 'taille': len(data)}
    code, contenu = depose(fichier, data)
    del data
    if code != 200:
        msg = detail(contenu)
        res.update(fin='refus', code=code, message=msg, duree=round(time.time() - t0, 1))
    else:
        ident = json.loads(contenu)['id']
        res['id'] = ident
        statut, P = 'lecture', {}
        while time.time() - t0 < delai:
            c, ct = requete('GET', f'/api/projets/{ident}', delai=30)
            if c != 200:
                statut, P = f'http {c}', {'erreur': detail(ct)}
                break
            P = json.loads(ct)
            statut = P.get('statut')
            if statut != 'lecture':
                break
            time.sleep(0.5)
        res['duree'] = round(time.time() - t0, 1)
        if statut == 'lecture':
            res.update(fin='trop long', message=P.get('progres'))
        elif statut == 'erreur' or statut.startswith('http'):
            res.update(fin='erreur', message=P.get('erreur'), code=statut)
        else:
            res.update(fin='pret', mesures=P.get('mesures'), lignes=list(P.get('lignes', {})),
                       alertes=[a['texte'] for a in P.get('alertes', [])][:5], source=P.get('source'))
            vues = {}
            for v in VUES:
                c, ct = requete('GET', f'/api/projets/{ident}{v}', delai=60)
                vues[v] = c if c == 200 else f'{c} {detail(ct)}'
            res['vues'] = vues
        if res['fin'] != 'trop long':
            requete('DELETE', f'/api/projets/{ident}', delai=30)
    res['memoire_mo'] = round(rel.pic / 2**20)
    res['ok'] = juge(res)
    return res


def juge(r):
    if r['fin'] == 'trop long':
        return False
    if r['fin'] in ('refus', 'erreur'):
        if not clair(r.get('message')) or str(r.get('code', '')).startswith('5'):
            return False
        return r['attendu'] in ('message', 'refus') or (r['attendu'] == 'erreur' and r['fin'] == 'erreur')
    vues_ok = all(v == 200 for v in r.get('vues', {}).values())
    return vues_ok and r['attendu'] in ('pret', 'message') and bool(r.get('lignes'))


def lance_serveur(duree):
    attend_memoire()
    proc = subprocess.Popen([sys.executable, '-X', 'utf8', str(RACINE / 'appli' / 'serveur.py'), '--sans-navigateur',
                             '--port', str(PORT), '--duree-max', str(duree), '--essai'],
                            cwd=str(RACINE), stdout=open(RESULTATS / 'serveur.log', 'w', encoding='utf-8'),
                            stderr=subprocess.STDOUT)
    for _ in range(120):
        if requete('GET', '/api/voix', delai=5)[0] == 200:
            return proc
        if proc.poll() is not None:
            raise SystemExit(f'Le serveur ne démarre pas (voir {RESULTATS / "serveur.log"}).')
        time.sleep(0.5)
    raise SystemExit('Le serveur ne répond pas.')


def arrete(proc):
    requete('POST', '/api/arret', b'', delai=10)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        print('  le serveur ne s\'est pas arrêté par sa route : il s\'arrêtera à la fin de sa durée de vie')


def affiche(r):
    etat = 'OK ' if r['ok'] else 'ÉCHEC'
    msg = r.get('message') or (f"{r.get('mesures')} mesures, lignes {r.get('lignes')}" if r['fin'] == 'pret' else '')
    vues = '' if all(v == 200 for v in r.get('vues', {}).values()) else f" vues {r.get('vues')}"
    print(f"{etat} {r['cas']:20s} {r['fin']:9s} {r['duree']:6.1f} s {r['memoire_mo']:6d} Mo  {str(msg)[:150]}{vues}")


# --- parcours : ce qu'un utilisateur fait d'inattendu après le dépôt -----------------------------------

def _attend(ident, delai=120):
    t0 = time.time()
    while time.time() - t0 < delai:
        c, ct = requete('GET', f'/api/projets/{ident}', delai=30)
        if c != 200:
            return {'statut': f'http {c}', 'erreur': detail(ct)}
        P = json.loads(ct)
        if P.get('statut') != 'lecture':
            return P
        time.sleep(0.5)
    return {'statut': 'trop long'}


def _verdict(nom, code, contenu, attendus):
    msg = detail(contenu)
    return {'cas': nom, 'code': code, 'message': msg, 'ok': code in attendus and clair(msg)}


def parcours():
    """Chaque parcours renvoie un résultat {cas, ok, message}. Le serveur doit déjà tourner."""
    xml = (FICHIERS / 'chant_une_voix.musicxml').read_bytes()
    out = [_verdict('projet_inconnu', *requete('GET', '/api/projets/n-existe-pas'), (404,)),
           _verdict('projet_nom_invalide', *requete('GET', '/api/projets/..%5C..%5Cetat'), (404,))]
    c, ct = depose('une_voix.musicxml', xml)
    ident = json.loads(ct)['id']
    _attend(ident)
    base = f'/api/projets/{ident}'
    struct = json.loads(requete('GET', base)[1])['structure']
    rien = json.dumps([dict(s, chante=False) for s in struct]).encode()
    out.append(_verdict('aucune_portee_chantee', *requete('PUT', base + '/structure', rien,
                                                           {'Content-Type': 'application/json'}), (400,)))
    out.append(_verdict('edition_incomplete', *requete('POST', base + '/edition', b'{}',
                                                        {'Content-Type': 'application/json'}), (400,)))
    out.append(_verdict('json_abime', *requete('PUT', base + '/reglages', b'{pas du json',
                                                {'Content-Type': 'application/json'}), (422,)))
    out.append(_verdict('apercu_piste_inconnue', *requete('POST', base + '/apercu', b'{"ligne": "Basse 9"}',
                                                           {'Content-Type': 'application/json'}), (404,)))
    out.append(_verdict('correction_pdf', *depose('corrige.pdf', (FICHIERS / 'chant_une_voix.pdf').read_bytes(),
                                                  base + '/corrige'), (400,)))
    out.append(_verdict('correction_abimee', *depose('corrige.musicxml', xml[:len(xml) // 3], base + '/corrige'),
                        (400,)))
    requete('DELETE', base)
    # deux dépôts de suite : le second attend son tour, avec un message, puis les deux sont lus
    longue = (FICHIERS / 'longue_2000_mesures.musicxml').read_bytes()
    a = json.loads(depose('longue.musicxml', longue)[1])['id']
    b = json.loads(depose('une_voix.musicxml', xml)[1])['id']
    time.sleep(1)
    Pb = json.loads(requete('GET', f'/api/projets/{b}')[1])
    code, ct = requete('GET', f'/api/projets/{a}/lignes')  # vue de l'étape 2 demandée pendant la lecture
    out.append(_verdict('vue_pendant_lecture', code, ct, (409,)))
    Pa, Pb2 = _attend(a, 300), _attend(b, 300)
    out.append({'cas': 'deux_depots', 'message': Pb.get('progres'),
                'ok': Pa.get('statut') == Pb2.get('statut') == 'pret' and 'attente' in str(Pb.get('progres')).lower()})
    for x in (a, b):
        requete('DELETE', f'/api/projets/{x}')
    # lecture interrompue (appli fermée pendant la lecture) et dossier abîmé (écriture coupée)
    racine = RACINE / 'appli' / 'projets'
    for nom, contenu in (('essai-interrompue', {'id': 'essai-interrompue', 'titre': 'x', 'fichier': 'x.pdf',
                                                  'ext': '.pdf', 'cree': '', 'statut': 'lecture'}),
                         ('essai-abime', None)):
        (racine / nom).mkdir(exist_ok=True)
        (racine / nom / 'etat.json').write_text(json.dumps(contenu) if contenu else '{"id": "essai-ab',
                                                 encoding='utf-8')
    P = _attend('essai-interrompue', 10)
    out.append({'cas': 'lecture_interrompue', 'message': P.get('erreur'),
                'ok': P.get('statut') == 'erreur' and clair(P.get('erreur'))})
    code, ct = requete('GET', '/api/projets')
    out.append({'cas': 'liste_avec_dossier_abime', 'code': code, 'message': f'{code}',
                'ok': code == 200 and 'essai-abime' not in ct.decode()})
    out.append(_verdict('dossier_abime', *requete('GET', '/api/projets/essai-abime'), (500,)))
    for nom in ('essai-interrompue', 'essai-abime'):
        shutil.rmtree(racine / nom, ignore_errors=True)
    return out


def banc(noms, sortie):
    RESULTATS.mkdir(parents=True, exist_ok=True)
    fabrique()
    cas = {k: v for k, v in CAS.items() if not noms or k in noms}
    proc = lance_serveur(sum(v[1] for v in cas.values()) + 900)
    rel = Releveur(proc.pid)
    rel.start()
    out = []
    try:
        for nom, (fichier, delai, attendu) in cas.items():
            r = un_cas(nom, fichier, delai, attendu, rel)
            affiche(r)
            out.append(r)
        if not noms or 'parcours' in noms:
            for r in parcours():
                print(f"{'OK ' if r['ok'] else 'ÉCHEC'} {r['cas']:24s} {str(r.get('message'))[:150]}")
                out.append(r)
    finally:
        rel.fin = True
        arrete(proc)
    sortie.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f"\n{sum(r['ok'] for r in out)}/{len(out)} cas finissent proprement ; détail : {sortie}")


# --- temps et mémoire sur les plus gros PDF du réglage -----------------------------------------

def plus_gros(n):
    """Les plus gros PDF du réglage : numériques les plus lourds et les plus longs, puis scans les plus lourds et
    les plus longs (en alternant), sans doublon (même chant rangé deux fois dans la base)."""
    import pymupdf
    import jeux
    base = RACINE / 'base'
    lignes, vus = [], set()
    for f in sorted(base.rglob('*.pdf')):
        rel = f.relative_to(RACINE)
        if jeux.controle(rel) or (f.name, f.stat().st_size) in vus:
            continue
        vus.add((f.name, f.stat().st_size))
        try:
            d = pymupdf.open(str(f))
            pages, scan = len(d), bool(d[0].get_images()) and len(d[0].get_drawings()) < 50
        except Exception:  # noqa: BLE001
            continue
        lignes.append((f.stat().st_size, pages, scan, f))
    listes = [sorted((x for x in lignes if x[2] == scan), key=lambda x: -x[k])
              for scan in (False, True) for k in (0, 1)]
    choix = []
    for rang in range(len(lignes)):
        for liste in listes:
            if rang < len(liste) and liste[rang][3] not in [c[3] for c in choix] and len(choix) < n:
                choix.append(liste[rang])
    return sorted(choix, key=lambda x: (x[2], x[1] * (40 if x[2] else 1)))  # les plus légers d'abord


def gros(n, sortie):
    RESULTATS.mkdir(parents=True, exist_ok=True)
    choix = plus_gros(n)
    for taille, pages, scan, f in choix:
        print(f"  {taille / 2**20:5.1f} Mo {pages:3d} p. {'scan' if scan else 'numérique'}  {f.relative_to(RACINE)}")
    proc = lance_serveur(sum(1800 for _ in choix) + 300)
    rel = Releveur(proc.pid)
    rel.start()
    out = []
    try:
        for taille, pages, scan, f in choix:
            nom = f.stem[:20]
            VOLANTS[f.name] = f.read_bytes
            r = un_cas(nom, f.name, 1800, 'pret', rel)
            r.update(pages=pages, scan=scan, chemin=str(f.relative_to(RACINE)))
            affiche(r)
            out.append(r)
    finally:
        rel.fin = True
        arrete(proc)
    sortie.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'détail : {sortie}')


if __name__ == '__main__':
    args = sys.argv[1:]
    if args[:1] == ['fabrique']:
        fabrique(force=True)
    elif args[:1] == ['gros']:
        gros(int(args[1]) if len(args) > 1 else 8, RESULTATS / 'gros.json')
    else:
        etiquette = next((a[len('--sortie='):] for a in args if a.startswith('--sortie=')), 'robustesse')
        banc([a for a in args if not a.startswith('--')], RESULTATS / f'{etiquette}.json')
