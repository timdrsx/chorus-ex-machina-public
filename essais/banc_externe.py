"""Banc du jeu d'essai externe (chantier B1) : partitions chorales d'autres éditeurs, PDF comparé à sa source.

Jeu de CONTRÔLE PUR : on n'y règle jamais rien, on ne fait qu'y mesurer si les règles du lecteur généralisent à des
partitions venues d'ailleurs. Le jeu est décrit par `livraisons/b1/jeu.json` (fait par `collecte_externe.py`).

Trois lectures par partition, comparées à la vérité (la source MusicXML / MuseScore de l'éditeur, lue par
`lecture.lire`) avec `justesse.compare` (son commun, attaques retrouvées) plus les mesures justes et les paroles :
  numerique : lecteur vectoriel seul (`vectoriel.lire_modele`) sur le PDF de l'éditeur ;
  appli     : ce que fait l'appli sur ce PDF (vectoriel si fiabilité ≥ 85 %, sinon reconnaissance optique) ;
  scan      : faux scan du même PDF (150, 200 ou 300 dpi, de travers, flou, bruité, JPEG ; `banc_scans.faux_scan`)
              lu par la reconnaissance optique de l'appli (Audiveris + homr + arbitre).

Usage (depuis la racine) :
  python -X utf8 essais/banc_externe.py numerique [-j 3]
  python -X utf8 essais/banc_externe.py appli [-j 3]
  python -X utf8 essais/banc_externe.py scan [-j 3] [--scans N]   (s'arrête de lui-même après N partitions, 30)
  python -X utf8 essais/banc_externe.py bilan            -> tableau par logiciel et par type
Les résultats vont dans livraisons/b1/resultats_<type>.json ; une partition déjà faite n'est pas refaite
(effacer le fichier pour tout refaire).
Mesurer le moteur d'une autre révision sans la modifier (le banc et la vérité restent ceux-ci) :
  git archive <rév> appli | tar -x -C <dossier>
  B1_APPLI=<dossier>/appli B1_ETIQUETTE=<nom> python -X utf8 essais/banc_externe.py numerique -j 2
  B1_ETIQUETTE=<nom> python -X utf8 essais/banc_externe.py bilan   -> resultats_<type>_<nom>.json, bilan_<nom>.md
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as F
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
B1 = RACINE / 'livraisons' / os.environ.get('JEU_EXTERNE', 'b1')  # ext_reglage : jeu de réglage externe (06d)
sys.path.insert(0, os.environ.get('B1_APPLI') or str(RACINE / 'appli'))
ETIQUETTE = os.environ.get('B1_ETIQUETTE', '')
sys.path.insert(0, str(ICI))
from justesse import GRILLE, compare  # noqa: E402

JUSTE = 0.98  # une partition est « juste » si au moins 98 % des mesures sonnent exactement comme la source
TYPES = ('numerique', 'appli', 'scan')
SCANS, PAGES_SCAN = 30, 4  # faux scans : les 30 premiers originaux du tirage d'au plus 4 pages (--scans N)
DELAI = {'numerique': 900, 'appli': 3600, 'scan': 3600}  # secondes par partition


# --- vérité ----------------------------------------------------------------------------------------

def verite(e):
    """Modèle lu dans la source de l'éditeur (export MuseScore pour .mscz), mis en cache."""
    from moteur import lecture
    cache = B1 / 'verite' / f'{e["id"]}.json'
    if cache.exists():
        return json.loads(cache.read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory() as t:
        m = lecture.lire(RACINE / e['source'], t, reprises=False)
    # mesure 0 de la source, muette dans toutes les portées (export capella : place d'un incipit, gravé à part dans le
    # PDF et qui ne se chante pas) : retirée, la musique commence après elle
    # (seulement pour un export de capella : MuseScore grave sa mesure 0 muette dans le PDF)
    mes = m['mesures']
    src = RACINE / e['source']
    capella = src.suffix.lower() in ('.xml', '.musicxml') and b'CapToMusic' in src.read_bytes()[:3000]
    if capella and len(mes) > 1 and mes[0]['num'] == '0' and not any(n['mesure'] == mes[0]['n'] for p in m['portees'] for n in p['notes']):
        d = mes[0]['duree']
        m['mesures'] = [dict(x, debut=x['debut'] - d) for x in mes[1:]]
        for p in m['portees']:
            p['notes'] = [dict(n, t=n['t'] - d) for n in p['notes']]
            p['silences'] = [dict(n, t=n['t'] - d) for n in p['silences'] if n['mesure'] != mes[0]['n']]
        m['tempos'] = [dict(x, t=max(F(0), x['t'] - d)) for x in m.get('tempos', [])]
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(m, ensure_ascii=False, default=str), encoding='utf-8')
    return json.loads(cache.read_text(encoding='utf-8'))


# --- comparaison -----------------------------------------------------------------------------------

def _sons_par_case(m):
    out = defaultdict(set)
    for p in m['portees']:
        for n in p['notes']:
            if n.get('passage', 1) != 1:
                continue
            a, b = F(n['t']) * GRILLE, (F(n['t']) + F(n['dur'])) * GRILLE
            for c in range(round(a), round(b)):
                out[c].add(n['pitch'])
    return out


def mesures_justes(ref, lu):
    """Part des mesures de la source (premier passage) où ce qui sonne est exactement pareil dans la lecture."""
    sr, sl = _sons_par_case(ref), _sons_par_case(lu)
    mes = [m for m in ref['mesures'] if m.get('passage', 1) == 1]
    ok = 0
    for m in mes:
        a, b = round(F(m['debut']) * GRILLE), round((F(m['debut']) + F(m['duree'])) * GRILLE)
        ok += all(sr.get(c, set()) == sl.get(c, set()) for c in range(a, b))
    return ok / max(1, len(mes)), len(mes)


def _norm(s):
    s = unicodedata.normalize('NFKD', s.lower())
    return ''.join(c for c in s if c.isalnum())


def syllabes(m):
    """Ensemble des (instant, couplet, syllabe normalisée) chantés, toutes portées confondues : la source met les
    paroles sous chaque pupitre, la gravure souvent sous une seule portée ; on compare ce qui se chante quand."""
    out = set()
    for p in m['portees']:
        for n in p['notes']:
            if n.get('passage', 1) != 1:
                continue
            for k, s in (n.get('paroles') or {}).items():
                txt = _norm(s.get('texte', ''))
                if txt:
                    out.add((F(n['t']), int(k), txt))
    return out


def paroles(ref, lu):
    """(part des syllabes de la source retrouvées au même instant et au même couplet, syllabes source, lues)."""
    a, b = syllabes(ref), syllabes(lu)
    return (len(a & b) / len(a) if a else None), len(a), len(b)


VOCAL = re.compile(r'sop|alt|ten|bass|bas|bari|voice|voix|voce|chor|choeur|stimme|cant|treble|counter|discant|'
                   r'quint|sext|superius|^[satbmc]{1,4}\.?\s*\d*\.?$|^[satb]\s|men|women|vox', re.I)


def _cases_portee(p):
    out = set()
    for n in p['notes']:
        if n.get('passage', 1) == 1:
            a, b = F(n['t']) * GRILLE, (F(n['t']) + F(n['dur'])) * GRILLE
            out.update((c, n['pitch']) for c in range(round(a), round(b)))
    return out


def chantee(p):
    return any(n.get('paroles') for n in p['notes']) or bool(VOCAL.search(p['nom'].strip()))


def par_voix(ref, lu):
    """Justesse par pupitre : chaque portée chantée de la source est associée à la portée lue qui lui ressemble le
    plus (son commun / son réuni ; une portée lue ne sert qu'une fois) ; on compte les mesures de cette portée qui sonnent exactement pareil,
    le son commun et les attaques retrouvées. Indépendant des portées d'accompagnement, lues ou cachées."""
    refs = [(k, p, _cases_portee(p)) for k, p in enumerate(ref['portees']) if p['notes'] and chantee(p)]
    lues = [_cases_portee(p) for p in lu['portees']]
    # ressemblance = son commun / son réuni : une portée de piano qui double les voix ressemble moins que la voix
    couples = sorted(((len(c & l) / max(1, len(c | l)), k, j) for k, _, c in refs for j, l in enumerate(lues)),
                     reverse=True)
    choix, pris = {}, set()
    for ok, k, j in couples:
        if k not in choix and j not in pris and ok > 0:
            choix[k] = j
            pris.add(j)
    mes = [(round(F(m['debut']) * GRILLE), round((F(m['debut']) + F(m['duree'])) * GRILLE))
           for m in ref['mesures'] if m.get('passage', 1) == 1]
    justes = total = commun = union = 0
    att_ok = att_n = al_ok = al_n = 0
    for k, p, c in refs:
        l = lues[choix[k]] if k in choix else set()
        commun, union = commun + len(c & l), union + len(c | l)
        for a, b in mes:
            cr = {x for x in c if a <= x[0] < b}
            cl = {x for x in l if a <= x[0] < b}
            if cr or cl:
                total += 1
                justes += cr == cl
        attr = {(F(n['t']), n['pitch']) for n in p['notes'] if n.get('passage', 1) == 1}
        attl = ({(F(n['t']), n['pitch']) for n in lu['portees'][choix[k]]['notes'] if n.get('passage', 1) == 1}
                if k in choix else set())
        att_ok, att_n = att_ok + len(attr & attl), att_n + len(attr)
        a_ok, a_n = _alignees(p, lu['portees'][choix[k]] if k in choix else None, ref, lu)
        al_ok, al_n = al_ok + a_ok, al_n + a_n
    return {'voix_mesures_justes': round(justes / max(1, total), 4), 'voix_son': round(commun / max(1, union), 4),
            'voix_attaques': round(att_ok / max(1, att_n), 4), 'n_voix': len(refs),
            'voix_non_trouvees': sum(k not in choix for k, _, _ in refs),
            'voix_mesures_alignees': round(al_ok / max(1, al_n), 4)}


def _par_rang(portee, modele):
    """Ce qui sonne dans chaque mesure (premier passage), par rang : {rang: {(case depuis le début de la mesure,
    hauteur)}}. Par cases de la grille, comme `mesures_justes` : une note liée découpée autrement reste pareille."""
    cases = _cases_portee(portee) if portee else set()
    out = {}
    for k, m in enumerate(m for m in modele['mesures'] if m.get('passage', 1) == 1):
        a, b = round(F(m['debut']) * GRILLE), round((F(m['debut']) + F(m['duree'])) * GRILLE)
        out[k] = {(c - a, h) for c, h in cases if a <= c < b}
    return out


def _alignees(pr, pl, ref, lu):
    """Mesures justes comptées mesure par mesure (k-ième mesure de la source contre k-ième mesure lue, instants pris
    depuis le début de la mesure) : une mesure de mauvaise durée ne décale plus toute la suite, on voit si l'erreur
    est locale. (mesures justes, mesures non vides)."""
    a, b = _par_rang(pr, ref), _par_rang(pl, lu)
    rangs = [k for k in set(a) | set(b) if a.get(k) or b.get(k)]
    return sum(a.get(k, set()) == b.get(k, set()) for k in rangs), len(rangs)


def mesure(ref, lu):
    son, att, na, nb = compare(ref, lu)
    mj, nm = mesures_justes(ref, lu)
    pa, ns, nsl = paroles(ref, lu)
    return {'son': round(son, 4), 'attaques': round(att, 4), 'mesures_justes': round(mj, 4), 'paroles':
            None if pa is None else round(pa, 4), 'n_attaques': na, 'n_lues': nb, 'n_mesures': nm,
            'n_syllabes': ns, 'n_syllabes_lues': nsl, **par_voix(ref, lu)}


# --- portées cachées -------------------------------------------------------------------------------

def _portees_page(page):
    """Nombre de portées (5 traits horizontaux équidistants) dessinées sur une page de PDF vectoriel."""
    ys = []
    for d in page.get_drawings():
        for it in d['items']:
            if it[0] == 'l' and abs(it[1].y - it[2].y) < 0.3 and abs(it[1].x - it[2].x) > 60:
                ys.append(round((it[1].y + it[2].y) / 2, 1))
            elif it[0] == 're' and it[1].height < 1.2 and it[1].width > 60:
                ys.append(round(it[1].y0 + it[1].height / 2, 1))
    ys, n, i = sorted(set(ys)), 0, 0
    while i + 4 < len(ys):
        g = [ys[i + k + 1] - ys[i + k] for k in range(4)]
        if 2.5 < g[0] < 15 and max(g) - min(g) < 0.15 * g[0]:
            n, i = n + 1, i + 5
        else:
            i += 1
    return n


def cachees(e, ref):
    """Portées de la source absentes du PDF (instrument masqué dans MuseScore, que l'export MusicXML garde) :
    portées dessinées en page 1 / systèmes de la page 1 d'après la mise en page exportée, comparé au nombre de
    portées de la source. None si on ne peut pas le savoir (source sans mise en page, PDF sans traits)."""
    import zipfile
    import pymupdf
    src = RACINE / e['source']
    if src.suffix.lower() != '.mxl':
        return None
    with zipfile.ZipFile(src) as z:
        nom = next(x for x in z.namelist() if x.endswith(('.xml', '.musicxml')) and 'META-INF' not in x)
        xml = z.read(nom).decode('utf-8', 'replace')
    p1 = re.search(r'<part id="[^"]+">(.*?)</part>', xml, re.S)
    if not p1 or 'new-system="yes"' not in xml:
        return None
    zone = p1.group(1).split('new-page="yes"')[0]
    systemes = zone.count('new-system="yes"') + 1
    imprimees = _portees_page(pymupdf.open(str(RACINE / e['pdf']))[0])
    if not imprimees:
        return None
    return max(0, len(ref['portees']) - -(-imprimees // systemes))


# --- lectures --------------------------------------------------------------------------------------

def lit_numerique(e, _travail):
    from moteur import vectoriel
    m = vectoriel.lire_modele(str(RACINE / e['pdf']))
    if m is None:
        raise RuntimeError('illisible par le lecteur vectoriel')
    return m, {'fiab': round(float(vectoriel.fiabilite(m)), 4)}


def lit_appli(e, travail):
    from moteur import lecture
    m = lecture.lire(RACINE / e['pdf'], travail, reprises=False)
    return m, {'voie': 'vectoriel' if 'fiabilite' in m else 'omr', 'fiab': m.get('fiabilite')}


def fabrique_scan(e):
    """PDF d'images abîmées du PDF de l'éditeur ; dpi tiré au sort par partition (graine = identifiant)."""
    import pymupdf
    from banc_scans import DPI, faux_scan
    out = B1 / 'scans' / f'{e["id"]}.pdf'
    rng = random.Random(e['id'])
    dpi = rng.choice(DPI)
    if out.exists():
        return out, dpi
    out.parent.mkdir(parents=True, exist_ok=True)
    doc, res = pymupdf.open(str(RACINE / e['pdf'])), pymupdf.open()
    for page in doc:
        im = faux_scan(page, dpi, rng.randrange(1 << 30))
        fd, nom = tempfile.mkstemp(suffix='.jpg')
        os.close(fd)  # sous Windows, un fichier encore ouvert ne s'efface pas
        f = Path(nom)
        im.convert('L').save(f, 'JPEG', quality=95)
        p = res.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, filename=str(f))
        f.unlink()
    res.save(str(out))
    return out, dpi


def lit_scan(e, travail):
    from moteur import lecture
    pdf, dpi = fabrique_scan(e)
    m = lecture.lire(pdf, travail, reprises=False)
    return m, {'dpi': dpi, 'voie': 'omr'}


LECTURES = {'numerique': lit_numerique, 'appli': lit_appli, 'scan': lit_scan}


def un(type_, e):
    t0 = time.time()
    r = {'id': e['id'], 'logiciel': e['logiciel']}
    travail = Path(tempfile.mkdtemp(prefix='b1_'))
    try:
        ref = verite(e)
        m, info = LECTURES[type_](e, travail)
        if type_ in OCR:  # modèle lu gardé, pour rejouer une règle de l'arbitre sans relire (essais/rejoue_b1.py)
            lu = lus(type_) / f'{e["id"]}.json'
            lu.parent.mkdir(parents=True, exist_ok=True)
            lu.write_text(json.dumps(m, ensure_ascii=False, default=str), encoding='utf-8')
        r.update(info)
        r.update(mesure(ref, m))
        if e.get('gravure') == 'origine':
            r['cachees'] = cachees(e, ref)
    except Exception as ex:  # noqa: BLE001 - une partition en échec compte zéro dans le bilan
        traceback.print_exc()
        r['erreur'] = f'{type(ex).__name__}: {ex}'[:300]
    finally:
        r['delais_audiveris'] = sum(f.read_text(encoding='utf-8', errors='replace').count('TimeoutException')
                                    for f in travail.rglob('audiveris.log'))
        journaux = [json.loads(f.read_text(encoding='utf-8')) for f in sorted(travail.rglob('arbitre.json'))]
        if journaux:  # décisions de l'arbitre par page (portées remplacées, octaves descendues)
            lus(type_).mkdir(parents=True, exist_ok=True)
            (lus(type_) / f'{e["id"]}.arbitre.json').write_text(json.dumps(journaux, ensure_ascii=False),
                                                                 encoding='utf-8')
        shutil.rmtree(travail, ignore_errors=True)
    r['s'] = round(time.time() - t0, 1)
    r['debut'] = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t0))
    r['economie'] = economie_pendant(t0, time.time())
    return r


# mode économie de la machine (processus ralentis ou mis en pause), dans un dossier parent du dépôt
ECONOMIE = next((d / 'economie' for d in RACINE.parents if (d / 'economie' / 'etat.json').exists()), RACINE / 'economie')
BRIDES = ('economie', 'pause')  # modes qui ralentissent ou gèlent le projet ; « garde » ne gèle qu'au-delà de 22 Go


def economie_pendant(t0, t1):
    """Vrai si le mode économie a été allumé à un moment entre t0 et t1 (d'après son journal et son état), ou si un
    processus a été gelé dans l'intervalle. La « garde » mémoire seule ne ralentit rien : elle ne compte pas."""
    try:
        if json.loads((ECONOMIE / 'etat.json').read_text(encoding='utf-8')).get('mode') in BRIDES:
            return True
        allume = False
        for ligne in (ECONOMIE / 'economie.log').read_text(encoding='utf-8', errors='replace').splitlines():
            m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (?:mode économie (allumé|éteint)|(gel) de )', ligne)
            if not m:
                continue
            t = time.mktime(time.strptime(m.group(1), '%Y-%m-%d %H:%M:%S'))
            if t > t1:
                break
            if m.group(3):  # gel d'un arbre de processus (garde ou mode économie) : peut-être le nôtre
                if t >= t0:
                    return True
                continue
            if (allume and t >= t0) or (m.group(2) == 'allumé' and t >= t0):
                return True
            allume = m.group(2) == 'allumé'
        return allume
    except (OSError, ValueError):
        return False


def a_refaire(r):
    """Résultat à refaire : machine à court de mémoire, processus tombé, délai dépassé, ou pages d'Audiveris en délai
    pendant le mode économie (Audiveris ralenti, pas une faute de lecture)."""
    return bool(re.search(r'MemoryError|tombé|délai', r.get('erreur', ''))
                or (r.get('delais_audiveris') and r.get('economie')))


def jeu():
    """Partitions d'origine retenues (collecte_externe.retenues) et leurs regravures MuseScore 4."""
    from collecte_externe import retenues
    tout = json.loads((B1 / 'jeu.json').read_text(encoding='utf-8'))
    ids = {e['id'] for e in retenues(tout)}
    return [e for e in tout if e.get('garde') and (e['id'] in ids or e.get('origine') in ids)]


def choisis_scan():
    """Partitions des faux scans : reconnaissance optique ~1 min par page, donc PDF d'origine seulement, les SCANS
    premiers (ordre du tirage stratifié) d'au plus PAGES_SCAN pages."""
    import pymupdf
    return [e['id'] for e in jeu() if e.get('gravure') == 'origine'
            and len(pymupdf.open(str(RACINE / e['pdf']))) <= PAGES_SCAN][:SCANS]


def lus(type_):
    """Modèles lus gardés (reconnaissance optique) : livraisons/b1/lus/<type>[_<étiquette>]/."""
    return B1 / 'lus' / f'{type_}{"_" + ETIQUETTE if ETIQUETTE else ""}'


def resultats(type_):
    return B1 / f'resultats_{type_}{"_" + ETIQUETTE if ETIQUETTE else ""}.json'


def lance(type_, j, tour=1):
    sortie = resultats(type_)
    res = {r['id']: r for r in json.loads(sortie.read_text(encoding='utf-8'))} if sortie.exists() else {}
    # machine partagée : un manque de mémoire ou le mode économie ne sont pas des fautes du lecteur
    res = {i: r for i, r in res.items() if not a_refaire(r)}
    a_faire = [e for e in jeu() if e['id'] not in res]
    if type_ == 'scan':
        choisis = choisis_scan()
        a_faire = [e for e in a_faire if e['id'] in choisis]
    if type_ == 'appli':
        # l'appli ne diffère du lecteur vectoriel que sous le seuil de fiabilité : on ne relit que ceux-là
        num = {r['id']: r for r in json.loads(resultats('numerique').read_text(encoding='utf-8'))}
        for e in list(a_faire):
            r = num.get(e['id'])
            if r and 'erreur' not in r and r['fiab'] >= 0.85:
                res[e['id']] = dict(r, voie='vectoriel')
                a_faire.remove(e)
    print(f'{type_} : {len(a_faire)} partitions à lire, {len(res)} déjà faites', flush=True)
    # une partition = un processus Python à part : si la lecture d'une partition fait tomber son processus, seule
    # cette partition est en échec (les files de multiprocessing tombent sous Windows sur cette machine)
    with ThreadPoolExecutor(j) as ex:
        for k, r in enumerate(ex.map(lambda e: dans_un_processus(type_, e), a_faire), 1):
            _note(res, r, sortie, k, len(a_faire))
    # partitions lues pendant le mode économie avec des pages en délai : on les refait (au plus 3 tours)
    if type_ in OCR and tour < 3 and any(a_refaire(r) for r in res.values()):
        lance(type_, j, tour + 1)


OCR = ('appli', 'scan')  # lectures par reconnaissance optique : Audiveris ralenti par le mode économie


def attend_mode_normal():
    """Pendant le mode économie, Audiveris tombe en délai et la lecture serait à refaire : on attend qu'il
    s'éteigne avant de lancer une reconnaissance optique."""
    dit = False
    while economie_pendant(time.time(), time.time()):
        if not dit:
            print(f'{time.strftime("%H:%M")} mode économie allumé : reconnaissance optique en attente', flush=True)
            dit = True
        time.sleep(60)
    if dit:
        print(f'{time.strftime("%H:%M")} mode économie éteint : on reprend', flush=True)


def dans_un_processus(type_, e):
    if type_ in OCR:
        attend_mode_normal()
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / 'r.json'
        try:
            p = subprocess.run([sys.executable, '-X', 'utf8', str(Path(__file__)), 'un', type_, e['id'], str(f)],
                               cwd=RACINE, capture_output=True, timeout=DELAI[type_])
        except subprocess.TimeoutExpired:
            return {'id': e['id'], 'logiciel': e['logiciel'], 's': DELAI[type_], 'erreur': 'délai dépassé'}
        if f.exists():
            return json.loads(f.read_text(encoding='utf-8'))
        fin = p.stderr.decode('utf-8', 'replace').strip().splitlines()[-1:] or ['']
        return {'id': e['id'], 'logiciel': e['logiciel'], 's': 0,
                'erreur': f'processus tombé (code {p.returncode}) {fin[0][:200]}'}


def _note(res, r, sortie, k, n):
    res[r['id']] = r
    sortie.write_text(json.dumps(list(res.values()), ensure_ascii=False, indent=1), encoding='utf-8')
    txt = r.get('erreur') or (f'son {r["son"]:.1%} att {r["attaques"]:.1%} mes {r["mesures_justes"]:.1%} '
                              f'voix {r["voix_mesures_justes"]:.1%} '
                              f'par {"-" if r["paroles"] is None else format(r["paroles"], ".1%")}')
    print(f'[{k}/{n}] {r["logiciel"]:12s} {r["id"][:45]:45s} {r["s"]:6.0f}s  {txt}', flush=True)


# --- bilan -----------------------------------------------------------------------------------------

TRAITS = {  # caractère de la partition -> motif dans le MusicXML de la source (indépendant du lecteur)
    'n-olets': r'<time-modification>',
    "clé d'ut": r'<sign>C</sign>',
    'clé de sol octaviée': r'<clef-octave-change>-1',
    'brèves ou longues': r'<type>(breve|long)</type>',
    'deux voix sur une portée': r'<voice>2</voice>',
    'reprises': r'<repeat ',
    'fins alternatives': r'<ending ',
    'anacrouse': r'<measure[^>]*implicit="yes"',
    'plusieurs couplets': r'<lyric[^>]*number="2"',
    "notes d'agrément": r'<grace',
    'accords dans une voix': r'<chord/>',
}


def traits(e, r):
    """Caractères de la partition tirés de sa source, pour trouver les familles qui échouent."""
    import zipfile
    src = RACINE / e['source']
    xml = ''
    if src.suffix.lower() == '.mxl':
        with zipfile.ZipFile(src) as z:
            nom = next(x for x in z.namelist() if x.endswith(('.xml', '.musicxml')) and 'META-INF' not in x)
            xml = z.read(nom).decode('utf-8', 'replace')
    out = [k for k, m in TRAITS.items() if re.search(m, xml)]
    p1 = re.search(r'<part id="[^"]+">(.*?)</part>', xml, re.S)
    if p1 and len(set(re.findall(r'<time[^>]*>(.*?)</time>', p1.group(1), re.S))) > 1:
        out.append('changements de chiffrage')
    v = e.get('verite', {})
    if v.get('accompagnement'):
        out.append('accompagnement')
    if v.get('portees', 0) > 6:
        out.append('plus de 6 portées')
    if v.get('portees_paroles', 0) < v.get('portees', 0) - v.get('accompagnement', 0):
        out.append('portée chantée sans paroles')
    if r.get('cachees'):
        out.append('portées cachées dans le PDF')
    if r.get('fiab') is not None and r['fiab'] < 0.85:
        out.append('fiabilité < 85 %')
    return out


def _pct(v):
    return f'{sum(v) / len(v):.1%}' if v else '-'


def _ligne(nom, rs):
    """Une ligne de tableau ; une partition en échec (exception) compte zéro."""
    ok = [r for r in rs if 'erreur' not in r]

    def val(cle):
        return [0 if 'erreur' in r else r[cle] for r in rs if 'erreur' in r or r.get(cle) is not None]
    justes = sum(r['voix_mesures_justes'] >= JUSTE for r in ok)
    return (f'| {nom} | {len(rs)} | {len(rs) - len(ok)} | {justes}/{len(rs)} ({justes / max(1, len(rs)):.0%}) | '
            f'{_pct(val("voix_mesures_justes"))} | {_pct(val("voix_mesures_alignees"))} | {_pct(val("voix_son"))} | {_pct(val("voix_attaques"))} | '
            f'{_pct(val("paroles"))} | {_pct(val("son"))} |')


ENTETE = ['| {} | partitions | échecs | ≥ 98 % mesures justes | mesures justes | mesure par mesure | son commun | '
          'attaques | paroles | son commun (toutes portées) |', '|---|---|---|---|---|---|---|---|---|---|']


def bilan():
    """Tableaux par logiciel et par type, puis par caractère de la partition (familles qui échouent)."""
    jeu_ = {e['id']: e for e in jeu()}
    lignes = ['# Jeu externe B1 : bilan', '',
              'Mesures justes, son commun et attaques : par pupitre (portées chantées de la source, chacune comparée '
              'à la portée lue qui lui ressemble le plus). Paroles : syllabes de la source retrouvées au même instant '
              'et au même couplet. « Mesure par mesure » : la k-ième mesure de la source contre la k-ième mesure '
              'lue, instants pris depuis le début de la mesure (une mesure de mauvaise durée ne fausse plus toute la '
              'suite). Dernière colonne : `justesse.compare` sur toutes les portées (accompagnement '
              'compris, y compris les portées cachées dans le PDF).']
    for type_ in TYPES:
        f = resultats(type_)
        if not f.exists():
            continue
        rs = [r for r in json.loads(f.read_text(encoding='utf-8')) if r['id'] in jeu_ and not a_refaire(r)]
        if type_ == 'scan':
            garde = set(choisis_scan())
            rs = [r for r in rs if r['id'] in garde]
        for r in rs:
            r['traits'] = traits(jeu_[r['id']], r)
        par = defaultdict(list)
        for r in rs:
            par[r['logiciel']].append(r)
        lignes += ['', f'## {type_}', '', ENTETE[0].format('logiciel'), ENTETE[1]]
        lignes += [_ligne(lo, x) for lo, x in sorted(par.items(), key=lambda x: -len(x[1]))]
        lignes.append(_ligne('**tous**', rs))
        if type_ == 'numerique':
            bas = sum(r.get('fiab') is not None and r['fiab'] < 0.85 for r in rs)
            lignes += ['', f'Fiabilité du lecteur sous 85 % (l\'appli passerait à la reconnaissance optique) : '
                           f'{bas}/{len(rs)}.']
        lignes += ['', f'### {type_} : par caractère de la partition', '', ENTETE[0].format('caractère'), ENTETE[1]]
        noms = sorted({t for r in rs for t in r['traits']}, key=lambda t: -sum(t in r['traits'] for r in rs))
        for t in noms:
            avec = [r for r in rs if t in r['traits']]
            lignes.append(_ligne(t, avec))
        lignes.append(_ligne('aucun de ces caractères', [r for r in rs if not r['traits']]))
        mauvais = sorted((r for r in rs if 'erreur' in r or r['voix_mesures_justes'] < 0.9),
                         key=lambda r: r.get('voix_mesures_justes', 0))
        lignes += ['', f'### {type_} : partitions sous 90 % de mesures justes ({len(mauvais)})', '',
                   '| partition | mesures justes | mesure par mesure | paroles | caractères | erreur |',
                   '|---|---|---|---|---|---|']
        for r in mauvais:
            al = r.get('voix_mesures_alignees')
            lignes.append(f'| {r["id"]} | {r.get("voix_mesures_justes", 0):.0%} | '
                          f'{"-" if al is None else format(al, ".0%")} | '
                          f'{"-" if r.get("paroles") is None else format(r["paroles"], ".0%")} | '
                          f'{", ".join(r["traits"])} | {r.get("erreur", "")[:80]} |')
    txt = '\n'.join(lignes) + '\n'
    print(txt)
    (B1 / f'bilan{"_" + ETIQUETTE if ETIQUETTE else ""}.md').write_text(txt, encoding='utf-8')


if __name__ == '__main__':
    quoi = sys.argv[1] if len(sys.argv) > 1 else 'bilan'
    nj = int(sys.argv[sys.argv.index('-j') + 1]) if '-j' in sys.argv else 3
    if '--scans' in sys.argv:
        SCANS = int(sys.argv[sys.argv.index('--scans') + 1])
    if quoi == 'bilan':
        bilan()
    elif quoi == 'un':  # une partition, dans un processus à part (appelé par lance)
        e = next(x for x in jeu() if x['id'] == sys.argv[3])
        Path(sys.argv[4]).write_text(json.dumps(un(sys.argv[2], e), ensure_ascii=False), encoding='utf-8')
    elif quoi in LECTURES:
        lance(quoi, nj)
    else:
        raise SystemExit(__doc__)
