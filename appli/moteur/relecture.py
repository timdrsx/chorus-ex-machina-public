"""Relecture IA facultative des passages douteux d'un scan (prototype, chantier F).

Le moteur sait où il doute : mesures dont une voix ne remplit pas le chiffrage, mesures où les lecteurs d'images
(Audiveris, homr) ne lisent pas les mêmes notes. Pour chaque système de la page qui contient de tels passages, on
envoie à Claude l'image du système, la lecture actuelle des seules mesures douteuses sous forme compacte, et la
question ; Claude renvoie des corrections structurées (portée, mesure, voix, notes), jamais une partition entière.
Une correction n'est acceptée que si les contrôles de cohérence passent (total de la mesure, tessiture, paroles
qui gardent une note chacune).

Appel : `claude -p` (Claude Code en mode non interactif), avec l'abonnement de l'utilisateur. **Usage personnel et
local seulement** : l'abonnement ne peut pas servir à une appli publique. Désactivé par défaut ; le moteur marche
sans. Chaque question est mise en cache par empreinte (image + texte + modèle) : on ne paie jamais deux fois.
"""
import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from fractions import Fraction as F
from pathlib import Path

import numpy as np

MODELE = os.environ.get('CHORUS_RELECTURE_MODELE', 'haiku')  # sur le réglage, aussi bon que Sonnet pour les paroles, bien moins cher
DELAI = int(os.environ.get('CHORUS_RELECTURE_DELAI', '240'))  # secondes par appel
ECHECS_MAX = 2  # échecs de suite (quota épuisé, réseau, délai) après lesquels la relecture s'arrête
EFFORT = os.environ.get('CHORUS_RELECTURE_EFFORT', '')  # vide = réglage par défaut de Claude Code
CACHE = Path(os.environ.get('CHORUS_RELECTURE_CACHE', Path(__file__).resolve().parents[2] / 'livraisons' / 'F' / 'cache'))
NOMS = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
DEMI = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}

CONSIGNE = (
    "Tu relis la lecture automatique d'une partition de chorale scannée. On te donne l'image d'un système et, pour "
    "quelques mesures douteuses, ce que le lecteur a lu. Pour chaque mesure douteuse, recopie exactement ce qui est "
    "écrit sur l'image pour cette portée : toutes les voix, chaque note avec sa hauteur réelle (armure et "
    "altérations accidentelles comprises, clé lue sur l'image) et sa durée en noires. Si la lecture est déjà juste, "
    "renvoie-la telle quelle. Si tu ne vois pas assez bien, mets sur=false. Réponds seulement par le JSON.")

FORMAT = (
    "Notation : une note = hauteur anglaise + octave (C4 = do du milieu, Bb3, F#5), puis ':' et la durée en noires "
    "(1 = noire, 0.5 = croche, 1.5 = noire pointée, 2 = blanche, 1/3 = croche de triolet) ; un accord = hauteurs "
    "jointes par '+' (C4+E4:1) ; un silence = R:durée. Les voix d'une portée sont séparées ; chaque voix remplit "
    "la mesure.")

SCHEMA = {
    'type': 'object',
    'properties': {
        'mesures': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {
                'portee': {'type': 'integer'}, 'mesure': {'type': 'integer'},
                'voix': {'type': 'array', 'items': {'type': 'string'}},
                'sur': {'type': 'boolean'}},
            'required': ['portee', 'mesure', 'voix', 'sur'], 'additionalProperties': False}}},
    'required': ['mesures'], 'additionalProperties': False}


# --- passages douteux -------------------------------------------------------------------------------------------

def _premier(lst):
    return [n for n in lst if n.get('passage', 1) == 1]


def evenements(portee, n):
    """Par voix, les événements de la mesure n : (début, durée, [hauteurs]) ; hauteurs vides = silence."""
    ev = {}
    for n_ in _premier(portee['notes']):
        if n_['mesure'] == n:
            e = ev.setdefault(n_['voix'], {}).setdefault(F(n_['t']), [F(n_['dur']), []])
            e[1].append(n_['pitch'])
    for s in _premier(portee.get('silences', [])):
        if s['mesure'] == n:
            ev.setdefault(s['voix'], {}).setdefault(F(s['t']), [F(s['dur']), []])
    return {v: sorted((t, d, sorted(h)) for t, (d, h) in e.items()) for v, e in sorted(ev.items())}


def attendu(mesure):
    ts = mesure.get('ts') or [4, 4]
    return F(4 * ts[0], ts[1])


def remplit(voix, debut, long):
    """La voix couvre exactement la mesure, sans trou ni chevauchement."""
    t = debut
    for t0, d, _ in voix:
        if t0 != t:
            return False
        t += d
    return t == debut + long


def doutes(M, autres=()):
    """Passages douteux de la lecture retenue M : {(portée, n): [raisons]}. « autres » : lectures des autres
    lecteurs de la page, comparées portée par portée (appariement et recalage de l'arbitre)."""
    from . import arbitre
    out = {}
    mes = {m['n']: m for m in M['mesures'] if m.get('passage', 1) == 1}
    bornes = (min(mes), max(mes)) if mes else (0, 0)
    for j, p in enumerate(M['portees']):
        if not _premier(p['notes']):
            continue
        for n, m in mes.items():
            ev = evenements(p, n)
            long = attendu(m)
            for v, e in ev.items():
                if not remplit(e, F(m['debut']), long):
                    # levée et fin de page : mesure incomplète tolérée si rien ne déborde
                    fin = sum((d for _, d, _ in e), F(0))
                    if n in bornes and fin < long:
                        continue
                    out.setdefault((j, n), []).append('duree')
                    break
    for L in autres:
        if not L or len(L['mesures']) != len(M['mesures']):
            continue
        for i, k in arbitre.apparie(M, L):
            if i is None or k is None or not _premier(M['portees'][i]['notes']):
                continue
            q = arbitre._recale(L['portees'][k], L, M)
            for n in mes:
                a = sorted(x['pitch'] for x in _premier(M['portees'][i]['notes']) if x['mesure'] == n)
                b = sorted(x['pitch'] for x in _premier(q['notes']) if x['mesure'] == n)
                if a != b:
                    r = out.setdefault((i, n), [])
                    if 'desaccord' not in r:
                        r.append('desaccord')
    return out


# --- forme compacte -----------------------------------------------------------------------------------------------

def nom_hauteur(p):
    return f'{NOMS[p % 12]}{p // 12 - 1}'


def hauteur(nom):
    m = re.fullmatch(r'([A-Ga-g])([#b]{0,2})(-?\d)', nom.strip())
    if not m:
        raise ValueError(nom)
    alt = m.group(2).count('#') - m.group(2).count('b')
    return 12 * (int(m.group(3)) + 1) + DEMI[m.group(1).upper()] + alt


def nom_duree(d):
    d = F(d)
    return str(d.numerator) if d.denominator == 1 else (f'{float(d):g}' if d.denominator in (2, 4, 8, 16)
                                                         else f'{d.numerator}/{d.denominator}')


def duree(txt):
    txt = txt.strip()
    return F(txt) if '/' in txt else F(txt).limit_denominator(48)


def compacte(portee, n):
    """Lecture compacte d'une mesure d'une portée : une chaîne par voix."""
    return ['  '.join(('+'.join(nom_hauteur(h) for h in hs) if hs else 'R') + ':' + nom_duree(d)
                      for _, d, hs in e) for e in evenements(portee, n).values()]


def lit_voix(txt):
    """« C4+E4:1  R:0.5 ... » -> [(durée, [hauteurs])]."""
    out = []
    for tok in re.split(r'[\s,;|]+', txt.strip()):
        if not tok:
            continue
        h, _, d = tok.rpartition(':')
        if not h:
            raise ValueError(tok)
        hs = [] if h.upper() in ('R', 'REST', 'S') else [hauteur(x) for x in h.split('+')]
        out.append((duree(d), sorted(hs)))
    return out


# --- image : systèmes de la page --------------------------------------------------------------------------------

def redresse(gris):
    """Image PIL en gris redressée (lignes de portée horizontales), comme nettoyage.nettoie."""
    import cv2
    from PIL import Image
    from . import nettoyage
    a = np.asarray(gris, dtype=np.uint8)
    ang = nettoyage.angle(a)
    if abs(ang) >= 0.1:
        h, w = a.shape
        R = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1)
        a = cv2.warpAffine(a, R, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    return Image.fromarray(a)


def portees_image(gris):
    """Rangées (haut, bas, interligne) des portées de 5 lignes d'une image redressée, par projection horizontale
    de la noirceur moyenne (pas de pixels seuillés : lignes grisées par le flou à 150 dpi)."""
    a = 255.0 - np.asarray(gris, dtype=np.float32)
    w = a.shape[1]
    prof = a[:, int(w * 0.1):int(w * 0.9)].mean(axis=1)
    med = float(np.median(prof))
    lignes = np.where(prof > med + 0.45 * (float(np.percentile(prof, 99.5)) - med))[0]
    if not len(lignes):
        return []
    # lignes épaisses : rangées voisines regroupées
    centres, debut = [], lignes[0]
    for x, y in zip(lignes, list(lignes[1:]) + [None]):
        if y is None or y > x + 1:
            centres.append((debut + x) / 2)
            debut = y
    out, i = [], 0
    while i + 4 < len(centres):
        g = np.diff(centres[i:i + 5])
        if g.min() > 2 and g.max() < 1.4 * g.min():
            out.append((centres[i], centres[i + 4], float(g.mean())))
            i += 5
        else:
            i += 1
    return out


def systemes_image(gris, nb_systemes):
    """Bandes (haut, bas) des systèmes : les portées repérées regroupées en « nb_systemes » systèmes égaux."""
    ps = portees_image(gris)
    if not ps or nb_systemes <= 0 or len(ps) % nb_systemes:
        return None
    par_systeme = len(ps) // nb_systemes
    h = gris.size[1] if hasattr(gris, 'size') else len(gris)
    sys_ = [ps[k:k + par_systeme] for k in range(0, len(ps), par_systeme)]
    out = []
    for k, s in enumerate(sys_):
        inter = s[0][2]
        haut = s[0][0] - 5 * inter
        bas = s[-1][1] + 6 * inter  # paroles sous la dernière portée
        if k:
            haut = max(haut, (sys_[k - 1][-1][1] + s[0][0]) / 2)
        if k + 1 < len(sys_):
            bas = min(bas, (s[-1][1] + sys_[k + 1][0][0]) / 2)
        out.append((int(max(0, haut)), int(min(h, bas))))
    return out


def systemes_xml(xml):
    """Numéros de mesures (1, 2, ... dans l'ordre de la page) qui commencent un système, d'après le MusicXML du
    lecteur (<print new-system>)."""
    root = ET.parse(xml).getroot()
    part = root.find('part')
    debuts = []
    for i, m in enumerate(part.findall('measure'), 1):
        if i == 1 or m.find('print[@new-system="yes"]') is not None or m.find('print[@new-page="yes"]') is not None:
            debuts.append(i)
    return debuts


# --- appel ------------------------------------------------------------------------------------------------------

def disponible():
    return shutil.which('claude') is not None


def _png(im):
    buf = io.BytesIO()
    im.save(buf, 'PNG', optimize=True)
    return buf.getvalue()


def appelle(texte, images, schema=SCHEMA, modele=None, consigne=CONSIGNE, cache=None, effort=None):
    """Une question à Claude par `claude -p`. Renvoie (réponse structurée ou None, compte rendu). Mise en cache
    par empreinte des images, du texte et du modèle."""
    modele = modele or MODELE
    effort = EFFORT if effort is None else effort
    cache = Path(cache or CACHE)
    pngs = [_png(im) for im in images]
    h = hashlib.sha256()
    for x in pngs + [texte.encode(), consigne.encode(), json.dumps(schema).encode(), (modele + effort).encode()]:
        h.update(hashlib.sha256(x).digest())
    cle = h.hexdigest()
    f = cache / f'{cle}.json'
    if f.exists():
        d = json.loads(f.read_text(encoding='utf-8'))
        return d.get('reponse'), dict(d.get('compte', {}), cache=True)
    contenu = [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png',
                                            'data': base64.b64encode(b).decode()}} for b in pngs]
    contenu.append({'type': 'text', 'text': texte})
    msg = {'type': 'user', 'message': {'role': 'user', 'content': contenu}}
    cmd = [shutil.which('claude') or 'claude', '-p', '--input-format', 'stream-json', '--output-format',
           'stream-json', '--verbose', '--json-schema', json.dumps(schema), '--tools', '', '--setting-sources', '',
           '--strict-mcp-config', '--no-session-persistence', '--model', modele, '--system-prompt', consigne] + (['--effort', effort] if effort else [])
    t0 = time.time()
    # dossier neutre : aucun CLAUDE.md du projet n'est lu
    neutre = cache / '_cwd'
    neutre.mkdir(parents=True, exist_ok=True)
    try:
        p = subprocess.run(cmd, input=json.dumps(msg) + '\n', capture_output=True, text=True, encoding='utf-8',
                           cwd=neutre, timeout=DELAI, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        return None, {'secondes': round(time.time() - t0, 1), 'modele': modele, 'erreur': 'délai dépassé'}
    except OSError as e:  # claude introuvable ou impossible à lancer
        return None, {'secondes': round(time.time() - t0, 1), 'modele': modele, 'erreur': f'lancement : {e}'}
    compte = {'secondes': round(time.time() - t0, 1), 'code': p.returncode, 'modele': modele, 'effort': effort}
    rep = None
    for ligne in p.stdout.splitlines():
        try:
            d = json.loads(ligne)
        except ValueError:
            continue
        if d.get('type') == 'result':
            u = d.get('usage') or {}
            compte.update(entree=u.get('input_tokens', 0) + u.get('cache_creation_input_tokens', 0)
                          + u.get('cache_read_input_tokens', 0), sortie=u.get('output_tokens', 0),
                          cout_usd=d.get('total_cost_usd'), erreur=d.get('is_error'), sous_type=d.get('subtype'))
            rep = d.get('structured_output')
    if rep is None:
        compte['stderr'] = p.stderr[-500:]
        return None, compte  # pas de cache des échecs (quota, réseau) : on pourra réessayer
    cache.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({'reponse': rep, 'compte': compte}, ensure_ascii=False), encoding='utf-8')
    return rep, compte


# --- garde-fous et application ----------------------------------------------------------------------------------

def tessiture(portee, marge=4):
    hs = [n['pitch'] for n in _premier(portee['notes'])]
    if not hs:
        return (33, 88)
    lo, hi = np.percentile(hs, 2), np.percentile(hs, 98)
    return (max(33, int(lo) - marge), min(88, int(hi) + marge))


def verifie(M, j, n, voix, tess=None):
    """Raison du refus d'une correction (portée j, mesure n, voix = [[(durée, [hauteurs])]]), ou None."""
    mes = next((m for m in M['mesures'] if m['n'] == n and m.get('passage', 1) == 1), None)
    if mes is None:
        return 'mesure inconnue'
    long = attendu(mes)
    if not voix or not any(voix):
        return 'vide'
    bornes = (min(m['n'] for m in M['mesures']), max(m['n'] for m in M['mesures']))
    for v in voix:
        tot = sum((d for d, _ in v), F(0))
        if tot != long and not (n in bornes and tot < long):
            return f'total {nom_duree(tot)} au lieu de {nom_duree(long)}'
        if any(d <= 0 for d, _ in v):
            return 'durée nulle'
    lo, hi = tess or tessiture(M['portees'][j])
    if any(not lo <= h <= hi for v in voix for _, hs in v for h in hs):
        return 'tessiture'
    anciennes = [x for x in _premier(M['portees'][j]['notes']) if x['mesure'] == n]
    avec_paroles = len({(x['voix'], F(x['t'])) for x in anciennes if any(x.get('paroles', {}).values())})
    attaques = sum(1 for v in voix for _, hs in v if hs)
    if avec_paroles > attaques:
        return 'syllabes sans note'
    return None


def remplace(M, j, n, voix):
    """Copie de M où la mesure n de la portée j porte les voix données ; les paroles des anciennes notes sont
    reportées dans l'ordre sur les nouvelles attaques de la voix 1."""
    mes = next(m for m in M['mesures'] if m['n'] == n and m.get('passage', 1) == 1)
    p = M['portees'][j]
    anciennes = sorted((x for x in p['notes'] if x['mesure'] == n and x.get('passage', 1) == 1),
                       key=lambda x: (F(x['t']), x['voix']))
    syl, vus = [], set()
    for x in anciennes:
        if any(x.get('paroles', {}).values()) and (x['voix'], F(x['t'])) not in vus:
            vus.add((x['voix'], F(x['t'])))
            syl.append(x['paroles'])
    gabarit = anciennes[0] if anciennes else {'po': False}
    notes = [x for x in p['notes'] if not (x['mesure'] == n and x.get('passage', 1) == 1)]
    silences = [x for x in p.get('silences', []) if not (x['mesure'] == n and x.get('passage', 1) == 1)]
    accord = 10 ** 6 + 1000 * j + 10 * n
    for vi, v in enumerate(voix, 1):
        t = F(mes['debut'])
        for d, hs in v:
            if hs:
                accord += 1
                par = syl.pop(0) if syl and vi == 1 else {}
                for h in hs:
                    notes.append(dict(gabarit, t=t, dur=d, pitch=h, voix=str(vi), accord=accord, paroles=par,
                                      po=False, mesure=n, passage=1, lie=None))
                    par = {}
            else:
                silences.append({'t': t, 'dur': d, 'voix': str(vi), 'po': False, 'visible': True, 'mesure': n,
                                 'passage': 1})
            t += d
    notes.sort(key=lambda x: (F(x['t']), x['pitch']))
    portees = list(M['portees'])
    portees[j] = dict(p, notes=notes, silences=silences)
    return dict(M, portees=portees)


def applique(M, reponse, demandees):
    """Applique les corrections de Claude qui passent les garde-fous. Renvoie (M corrigé, journal)."""
    journal = {'acceptees': [], 'refusees': [], 'inchangees': 0, 'incertaines': 0}
    tess = {j: tessiture(p) for j, p in enumerate(M['portees'])}
    for c in (reponse or {}).get('mesures', []):
        j, n = c.get('portee'), c.get('mesure')
        if (j, n) not in demandees:
            journal['refusees'].append({'portee': j, 'mesure': n, 'raison': 'non demandée'})
            continue
        if not c.get('sur', True):
            journal['incertaines'] += 1
            continue
        try:
            voix = [lit_voix(v) for v in c.get('voix', []) if v.strip()]
        except (ValueError, ZeroDivisionError) as e:
            journal['refusees'].append({'portee': j, 'mesure': n, 'raison': f'illisible {e}'})
            continue
        avant = [[(d, hs) for _, d, hs in e] for e in evenements(M['portees'][j], n).values()]
        if voix == avant:
            journal['inchangees'] += 1
            continue
        raison = verifie(M, j, n, voix, tess[j])
        if raison:
            journal['refusees'].append({'portee': j, 'mesure': n, 'raison': raison})
            continue
        M = remplace(M, j, n, voix)
        journal['acceptees'].append({'portee': j, 'mesure': n})
    return M, journal


# --- une page -------------------------------------------------------------------------------------------------

def noms_portees(M):
    return [p.get('nom') or f'portée {j}' for j, p in enumerate(M['portees'])]


def demandes_page(M, png, xml_base, autres=(), max_par_systeme=6):
    """Questions pour une page : [(image du système, texte, {(portée, n)})]. Sans repérage fiable des systèmes
    sur l'image, la page entière est envoyée (une seule question)."""
    from PIL import Image
    dts = doutes(M, autres)
    if not dts:
        return [], dts
    gris = redresse(Image.open(png).convert('L'))
    debuts = systemes_xml(xml_base)
    ns = sorted(m['n'] for m in M['mesures'] if m.get('passage', 1) == 1)
    debuts = [d for d in debuts if d <= len(ns)]
    bandes = systemes_image(gris, len(debuts))
    fins = debuts[1:] + [len(ns) + 1]
    sys_de = {}
    for s, (d, f) in enumerate(zip(debuts, fins), 1):
        for r, i in enumerate(range(d, f), 1):
            sys_de[ns[i - 1]] = (s, r)
    if bandes is not None:
        groupes = [(b, [ns[i - 1] for i in range(d, f)]) for b, d, f in zip(bandes, debuts, fins)]
    else:
        # systèmes non repérés sur l'image : la page entière, une seule question (plus de passages admis)
        groupes = [(None, ns)]
        max_par_systeme *= 2
    noms = noms_portees(M)
    mes = {m['n']: m for m in M['mesures']}
    out = []
    for bande, ns_sys in groupes:
        cibles = sorted(((j, n) for (j, n) in dts if n in ns_sys), key=lambda c: (c[1], c[0]))
        if len(cibles) > max_par_systeme:
            # d'abord les mesures au total faux (sûrement fausses), puis les désaccords
            cibles = sorted(cibles, key=lambda c: ('duree' not in dts[c], c[1], c[0]))[:max_par_systeme]
            cibles.sort(key=lambda c: (c[1], c[0]))
        if not cibles:
            continue
        if bande is None:
            im = gris
            entete = f'Page entière, {len(debuts)} systèmes ; mesures {ns_sys[0]} à {ns_sys[-1]} de la page.'
        else:
            im = gris.crop((0, bande[0], gris.size[0], bande[1]))
            entete = (f'Ce système contient les mesures {ns_sys[0]} à {ns_sys[-1]} '
                      f'(la mesure {ns_sys[0]} est la première à gauche).')
        cote = 1568  # Claude réduit au-delà : on réduit nous-mêmes, image plus légère à envoyer
        if max(im.size) > cote:
            r = cote / max(im.size)
            im = im.resize((max(1, int(im.size[0] * r)), max(1, int(im.size[1] * r))), Image.LANCZOS)
        lignes = [entete, 'Portées de la lecture, de haut en bas dans chaque système : '
                  + ', '.join(f'{j} = {nm}' for j, nm in enumerate(noms)) + '.', FORMAT,
                  'Mesures douteuses (lecture actuelle) :']
        for j, n in cibles:
            ts = mes[n].get('ts') or [4, 4]
            v = compacte(M['portees'][j], n) or ['(rien lu)']
            s, r = sys_de.get(n, (None, None))
            ou = f'système {s}, rang {r}' if bande is None and s else f'rang {r} dans le système'
            lignes.append(f'- portée {j}, mesure {n} ({ts[0]}/{ts[1]}, {ou}) : '
                          + ' / '.join(f'voix {k}: {x}' for k, x in enumerate(v, 1)))
        out.append((im, '\n'.join(lignes), set(cibles)))
    return out, dts


def relit_page(M, png, xml_base, autres=(), modele=None, cache=None, decoupe='systeme'):
    """Relecture d'une page : (M corrigé, journal). decoupe : « systeme » (une question par système) ou
    « mesure » (une question par mesure douteuse, image de la mesure seule)."""
    if decoupe == 'mesure':
        demandes, dts = demandes_mesures(M, png, xml_base, autres)
    else:
        demandes, dts = demandes_page(M, png, xml_base, autres)
    journal = {'doutes': len(dts), 'appels': 0, 'en_cache': 0, 'secondes': 0.0, 'entree': 0, 'sortie': 0,
               'acceptees': [], 'refusees': [], 'inchangees': 0, 'incertaines': 0, 'echecs': 0}
    for im, texte, cibles in demandes:
        rep, compte = appelle(texte, [im], modele=modele, cache=cache)
        if compte.get('cache'):
            journal['en_cache'] += 1
        else:
            journal['appels'] += 1
            journal['secondes'] += compte.get('secondes', 0)
        journal['entree'] += compte.get('entree', 0) or 0
        journal['sortie'] += compte.get('sortie', 0) or 0
        if rep is None:
            journal['echecs'] += 1
            continue
        M, j = applique(M, rep, cibles)
        for k in ('acceptees', 'refusees'):
            journal[k] += j[k]
        journal['inchangees'] += j['inchangees']
        journal['incertaines'] += j['incertaines']
    return M, journal


# --- paroles ------------------------------------------------------------------------------------------------------

CONSIGNE_PAROLES = (
    "Tu relis les paroles lues automatiquement sous une partition de chorale scannée. On te donne l'image d'un "
    "système et, pour quelques lignes de paroles douteuses, la suite des notes de la portée avec la syllabe lue "
    "sous chacune. Pour chaque ligne, recopie la syllabe réellement écrite sous chaque note, dans le même ordre "
    "et en même nombre : chaîne vide si aucune syllabe ne commence sous cette note (tenue, mélisme), syllabe "
    "suivie de '-' si le mot continue sur la note suivante. Garde la ponctuation et les accents. Les couplets "
    "superposés sont numérotés de haut en bas. Si tu ne vois pas assez bien, mets sur=false. Réponds seulement "
    "par le JSON.")

SCHEMA_PAROLES = {
    'type': 'object',
    'properties': {
        'lignes': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {
                'portee': {'type': 'integer'}, 'couplet': {'type': 'integer'}, 'systeme': {'type': 'integer'},
                'syllabes': {'type': 'array', 'items': {'type': 'string'}},
                'sur': {'type': 'boolean'}},
            'required': ['portee', 'couplet', 'systeme', 'syllabes', 'sur'], 'additionalProperties': False}}},
    'required': ['lignes'], 'additionalProperties': False}


def _forme(t):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFC', t or '').lower() if c.isalpha())


def attaques(portee, ns):
    """Attaques (début, [notes]) de la portée dans les mesures ns, dans l'ordre ; une attaque = un instant."""
    par_t = {}
    for n in _premier(portee['notes']):
        if n['mesure'] in ns:
            par_t.setdefault(F(n['t']), []).append(n)
    return [(t, sorted(v, key=lambda n: -n['pitch'])) for t, v in sorted(par_t.items())]


def syllabe_de(notes, k):
    for n in notes:
        p = (n.get('paroles') or {}).get(k)
        if p and _forme(p.get('texte')):
            return p
    return None


def lignes_douteuses(M, systemes, lexique):
    """Lignes de paroles douteuses : [(système, portée, couplet, attaques, raisons)]. systemes : [[n, ...]] par
    système. Raisons : mot inconnu du lexique (« mot »), mot coupé (syllabe « begin » ou « middle » suivie
    d'une syllabe qui commence un autre mot : « coupe »)."""
    out = []
    for s, ns in enumerate(systemes, 1):
        ns = set(ns)
        for j, p in enumerate(M['portees']):
            att = attaques(p, ns)
            couplets = sorted({k for _, v in att for n in v for k in (n.get('paroles') or {})}, key=str)
            for k in couplets:
                syl = [syllabe_de(v, k) for _, v in att]
                if sum(x is not None for x in syl) < 2:
                    continue
                raisons = set()
                mot = []
                for x in syl:
                    if x is None:
                        continue
                    mot.append(x['texte'])
                    if x.get('syl', 'single') in ('single', 'end'):
                        w = ''.join(_forme(t) for t in mot)
                        if len(w) > 1 and w not in lexique.mots:
                            raisons.add('mot')
                        mot = []
                prec = None
                for x in syl:
                    if x is None:
                        continue
                    if prec is not None and prec.get('syl') in ('begin', 'middle') and x.get('syl') in ('begin', 'single'):
                        raisons.add('coupe')
                    prec = x
                if raisons:
                    out.append((s, j, k, att, sorted(raisons)))
    return out


def _syllabique(textes):
    """Textes renvoyés (« Jé- », « sus, ») -> [(texte, syllabic)] ; '' -> None."""
    out, suite = [], False
    for t in textes:
        t = (t or '').strip()
        if not _forme(t):
            out.append(None)
            continue
        fin = t.endswith('-')
        t = t.rstrip('-').strip() or t
        syl = ('middle' if fin else 'end') if suite else ('begin' if fin else 'single')
        out.append((t, syl))
        suite = fin
    return out


def remplace_ligne(M, j, k, att, textes):
    """Copie de M où la ligne (portée j, couplet k) porte les syllabes données, une par attaque."""
    nouv = _syllabique(textes)
    cibles = {}
    for (t, notes), x in zip(att, nouv):
        # seulement la note qui porte déjà les paroles de l'instant (à défaut la plus haute) : une autre voix sans
        # paroles propres prend celles de la portée au même instant (lignes.py) et doit le rester
        porteuses = [n for n in notes if n.get('paroles')] or notes[:1]
        for n in porteuses:
            cibles[id(n)] = x
    p = M['portees'][j]
    notes = []
    for n in p['notes']:
        if id(n) in cibles:
            par = {c: v for c, v in (n.get('paroles') or {}).items() if c != k}
            x = cibles[id(n)]
            if x is not None:
                par[k] = {'texte': x[0], 'syl': x[1]}
            n = dict(n, paroles=par)
        notes.append(n)
    portees = list(M['portees'])
    portees[j] = dict(p, notes=notes)
    return dict(M, portees=portees)


def verifie_ligne(att, k, textes, part_max=0.6):
    """Raison du refus d'une ligne corrigée, ou None : une syllabe par note, et pas une ligne réécrite presque
    entièrement (Claude a lu une autre ligne ou un autre couplet)."""
    if len(textes) != len(att):
        return f'{len(textes)} syllabes pour {len(att)} notes'
    avant = [syllabe_de(v, k) for _, v in att]
    nouv = _syllabique(textes)
    lues = sum(x is not None for x in avant)
    changees = sum(1 for a, b in zip(avant, nouv)
                   if (a is None) != (b is None) or (a and b and _forme(a['texte']) != _forme(b[0])))
    if lues and changees > part_max * max(lues, sum(b is not None for b in nouv)):
        return 'ligne réécrite'
    return None


def _ecarts(att, k, textes):
    """Syllabes qui diffèrent entre la ligne lue (couplet k) et les textes renvoyés."""
    nouv = _syllabique(textes)
    avant = [syllabe_de(v, k) for _, v in att]
    return sum(1 for a, b in zip(avant, nouv)
               if (a is None) != (b is None) or (a and b and _forme(a['texte']) != _forme(b[0])))


def autre_couplet(att, k, textes):
    """Refus si la ligne renvoyée ressemble autant ou plus à un autre couplet lu sur la même portée qu'au couplet
    demandé : un couplet perdu à la lecture décale la numérotation « de haut en bas » de l'image."""
    if len(textes) != len(att):
        return None
    autres = {c for _, v in att for n in v for c in (n.get('paroles') or {})} - {k}
    moi = _ecarts(att, k, textes)
    for c in autres:
        if sum(syllabe_de(v, c) is not None for _, v in att) >= 2 and _ecarts(att, c, textes) <= moi:
            return f'couplet {c} plus proche'
    return None


def demandes_paroles(M, png, xml_base, lexique, max_par_systeme=4):
    """Questions de paroles pour une page : [(image du système, texte, {(système, portée, couplet): attaques})]."""
    from PIL import Image
    gris = redresse(Image.open(png).convert('L'))
    if isinstance(xml_base, (list, tuple)):  # systèmes déjà connus : [[n, ...], ...]
        systemes = [list(x) for x in xml_base]
    else:
        debuts = systemes_xml(xml_base)
        ns = sorted(m['n'] for m in M['mesures'] if m.get('passage', 1) == 1)
        debuts = [d for d in debuts if d <= len(ns)]
        fins = debuts[1:] + [len(ns) + 1]
        systemes = [[ns[i - 1] for i in range(d, f)] for d, f in zip(debuts, fins)]
    debuts = systemes
    douteuses = lignes_douteuses(M, systemes, lexique)
    if not douteuses:
        return [], douteuses
    bandes = systemes_image(gris, len(debuts))
    noms = noms_portees(M)
    out = []
    for s in sorted({d[0] for d in douteuses}):
        lignes_s = [d for d in douteuses if d[0] == s][:max_par_systeme]
        if bandes is not None:
            im = gris.crop((0, bandes[s - 1][0], gris.size[0], bandes[s - 1][1]))
            entete = 'Image : un système de la partition.'
        else:
            im = gris
            entete = f"Image : la page entière ({len(debuts)} systèmes) ; il s'agit du système {s} (de haut en bas)."
        cote = 1568
        if max(im.size) > cote:
            r = cote / max(im.size)
            im = im.resize((max(1, int(im.size[0] * r)), max(1, int(im.size[1] * r))), Image.LANCZOS)
        texte = [entete, 'Portées de la lecture, de haut en bas : '
                 + ', '.join(f'{j} = {nm}' for j, nm in enumerate(noms)) + '.',
                 'Lignes douteuses (numéro.note syllabe lue ; « · » = rien lu) :']
        cibles = {}
        for _, j, k, att, raisons in lignes_s:
            notes = []
            for i, (t, v) in enumerate(att, 1):
                x = syllabe_de(v, k)
                lu = (x['texte'] + ('-' if x.get('syl') in ('begin', 'middle') else '')) if x else '·'
                notes.append(f'{i}.{nom_hauteur(v[0]["pitch"])} {lu}')
            texte.append(f'- système {s}, portée {j}, couplet {k} ({len(att)} notes) : ' + ' | '.join(notes))
            cibles[(s, j, k)] = att
        out.append((im, '\n'.join(texte), cibles))
    return out, douteuses


def applique_paroles(M, reponse, cibles):
    journal = {'acceptees': [], 'refusees': [], 'inchangees': 0, 'incertaines': 0}
    for c in (reponse or {}).get('lignes', []):
        cle = (c.get('systeme'), c.get('portee'), c.get('couplet'))
        if cle not in cibles:
            # numéro de système mal recopié : une seule ligne demandée pour cette portée et ce couplet
            autres = [x for x in cibles if x[1:] == cle[1:]]
            if len(autres) != 1:
                journal['refusees'].append({'ligne': cle, 'raison': 'non demandée'})
                continue
            cle = autres[0]
        if not c.get('sur', True):
            journal['incertaines'] += 1
            continue
        att = cibles[cle]
        _, j, k = cle
        textes = c.get('syllabes', [])
        raison = verifie_ligne(att, k, textes) or autre_couplet(att, k, textes)
        if raison:
            journal['refusees'].append({'ligne': cle, 'raison': raison})
            continue
        avant = [syllabe_de(v, k) for _, v in att]
        if [_forme(a['texte']) if a else '' for a in avant] == [_forme(t) for t in textes] and \
                [a.get('syl') if a else None for a in avant] == [x[1] if x else None for x in _syllabique(textes)]:
            journal['inchangees'] += 1
            continue
        M = remplace_ligne(M, j, k, att, textes)
        journal['acceptees'].append({'ligne': cle})
    return M, journal


def relit_paroles(M, png, xml_base, lexique, modele=None, cache=None, suivi=None):
    """Relecture des paroles d'une page : (M corrigé, journal). suivi : {'de_suite': échecs de suite}, partagé
    entre les pages ; après ECHECS_MAX échecs de suite (quota épuisé, réseau, délai), plus aucun appel : les
    paroles restent celles lues."""
    suivi = {'de_suite': 0} if suivi is None else suivi
    demandes, douteuses = demandes_paroles(M, png, xml_base, lexique)
    journal = {'doutes': len(douteuses), 'appels': 0, 'en_cache': 0, 'secondes': 0.0, 'entree': 0, 'sortie': 0,
               'acceptees': [], 'refusees': [], 'inchangees': 0, 'incertaines': 0, 'echecs': 0, 'abandon': False}
    for im, texte, cibles in demandes:
        if suivi['de_suite'] >= ECHECS_MAX:
            journal['abandon'] = True
            break
        rep, compte = appelle(texte, [im], schema=SCHEMA_PAROLES, consigne=CONSIGNE_PAROLES, modele=modele,
                              cache=cache)
        suivi['de_suite'] = suivi['de_suite'] + 1 if rep is None else 0
        if compte.get('erreur') and rep is None:
            journal.setdefault('erreurs', []).append(str(compte['erreur'])[:200])
        if compte.get('cache'):
            journal['en_cache'] += 1
        else:
            journal['appels'] += 1
            journal['secondes'] += compte.get('secondes', 0)
        journal['entree'] += compte.get('entree', 0) or 0
        journal['sortie'] += compte.get('sortie', 0) or 0
        if rep is None:
            journal['echecs'] += 1
            continue
        M, j = applique_paroles(M, rep, cibles)
        for k in ('acceptees', 'refusees'):
            journal[k] += j[k]
        journal['inchangees'] += j['inchangees']
        journal['incertaines'] += j['incertaines']
    return M, journal


# --- découpe à la mesure ------------------------------------------------------------------------------------------

def barres_image(bande):
    """Abscisses des barres de mesure d'une bande de système redressée : colonnes noires sur toute la hauteur de
    chacune des portées repérées (une hampe ne traverse pas toutes les portées à la même colonne)."""
    ps = portees_image(bande)
    if not ps:
        return []
    a = np.asarray(bande, dtype=np.uint8) < 150
    ok = np.ones(a.shape[1], bool)
    for haut, bas, _ in ps:
        ok &= a[int(haut):int(bas) + 1].mean(axis=0) > 0.8
    xs = np.flatnonzero(ok)
    out = []
    for x in xs:
        if out and x - out[-1][-1] <= 2:
            out[-1].append(x)
        else:
            out.append([x])
    inter = ps[0][2]
    # barres doubles ou épaisses (reprise, fin) : traits à moins d'un interligne regroupés
    res = []
    for g in out:
        c = (g[0] + g[-1]) / 2
        if res and c - res[-1] < inter:
            res[-1] = c
        else:
            res.append(c)
    return res


def bornes_mesures(bande, nb):
    """(x0, x1) de chacune des nb mesures du système, ou None si les barres repérées ne collent pas. La première
    barre (début du système) peut manquer : la mesure 1 commence alors après les clés, qu'on ne sait pas situer,
    et on la fait commencer au bord gauche."""
    xs = barres_image(bande)
    if len(xs) == nb + 1:
        return [(xs[i], xs[i + 1]) for i in range(nb)]
    if len(xs) == nb:
        return [(0, xs[0])] + [(xs[i], xs[i + 1]) for i in range(nb - 1)]
    return None


def image_mesure(bande, x0, x1, tete=None):
    """Image d'une mesure (toute la hauteur du système), précédée du début du système (clés, armure, chiffrage)
    quand la mesure n'est pas la première."""
    from PIL import Image
    w, h = bande.size
    marge = 6
    mes = bande.crop((max(0, int(x0) - marge), 0, min(w, int(x1) + marge), h))
    if tete is None:
        return mes
    t = bande.crop((0, 0, int(tete), h))
    out = Image.new('L', (t.size[0] + 24 + mes.size[0], h), 255)
    out.paste(t, (0, 0))
    out.paste(Image.new('L', (4, h), 0), (t.size[0] + 10, 0))  # trait de séparation
    out.paste(mes, (t.size[0] + 24, 0))
    return out


def demandes_mesures(M, png, xml_base, autres=(), max_par_page=12):
    """Une question par mesure douteuse (toutes ses portées douteuses ensemble), image de la seule mesure.
    Systèmes ou barres non repérés : la mesure est laissée (pas de repli sur la page)."""
    from PIL import Image
    dts = doutes(M, autres)
    if not dts:
        return [], dts
    gris = redresse(Image.open(png).convert('L'))
    debuts = systemes_xml(xml_base)
    ns = sorted(m['n'] for m in M['mesures'] if m.get('passage', 1) == 1)
    debuts = [d for d in debuts if d <= len(ns)]
    bandes = systemes_image(gris, len(debuts))
    if bandes is None:
        return [], dts
    fins = debuts[1:] + [len(ns) + 1]
    noms = noms_portees(M)
    mes = {m['n']: m for m in M['mesures']}
    # d'abord les mesures au total faux, puis les désaccords
    mesures_d = sorted({n for _, n in dts}, key=lambda n: (not any('duree' in dts[c] for c in dts if c[1] == n), n))
    mesures_d = set(mesures_d[:max_par_page])
    out = []
    for b, d, f in zip(bandes, debuts, fins):
        ns_sys = [ns[i - 1] for i in range(d, f)]
        if not mesures_d & set(ns_sys):
            continue
        bande = gris.crop((0, b[0], gris.size[0], b[1]))
        bm = bornes_mesures(bande, len(ns_sys))
        if bm is None:
            continue
        # clés, armure et chiffrage : début de la mesure 1, après la barre de début du système s'il y en a une
        x0, x1 = bm[0]
        tete = x0 + min((x1 - x0) * 0.4, 12 * portees_image(bande)[0][2])
        for r, n in enumerate(ns_sys):
            if n not in mesures_d:
                continue
            x0, x1 = bm[r]
            im = image_mesure(bande, x0, x1, tete if r else None)
            cibles = sorted((j, n2) for (j, n2) in dts if n2 == n)
            ts = mes[n].get('ts') or [4, 4]
            lignes = [('Image : à gauche, le début du système (clés, armure, chiffrage) ; à droite du trait noir, '
                       'la mesure à relire.') if r else 'Image : la première mesure du système.',
                      'Portées de la lecture, de haut en bas : '
                      + ', '.join(f'{j} = {nm}' for j, nm in enumerate(noms)) + '.', FORMAT,
                      f'Mesure {n} ({ts[0]}/{ts[1]}), portées douteuses (lecture actuelle) :']
            for j, _ in cibles:
                v = compacte(M['portees'][j], n) or ['(rien lu)']
                lignes.append(f'- portée {j}, mesure {n} : ' + ' / '.join(f'voix {k}: {x}' for k, x in enumerate(v, 1)))
            out.append((im, '\n'.join(lignes), set(cibles)))
    return out, dts


# --- dans l'appli : paroles du MusicXML d'Audiveris -------------------------------------------------------------

def active():
    """Option de l'appli, désactivée par défaut : CHORUS_RELECTURE_IA=1 et Claude Code installé (usage personnel
    avec l'abonnement de l'utilisateur ; jamais dans une appli publique)."""
    return os.environ.get('CHORUS_RELECTURE_IA', '') == '1' and disponible()


def _midi(el):
    p = el.find('pitch')
    return 12 * (int(p.findtext('octave')) + 1) + DEMI[p.findtext('step')] + int(float(p.findtext('alter') or 0))


def _portees_xml(root):
    """(part, numéro de portée) dans l'ordre des portées du modèle (music21 : une PartStaff par portée)."""
    out = []
    for part in root.findall('part'):
        n = max([int(s.text) for s in part.iter('staves')] or [1])
        out += [(part, str(k)) for k in range(1, n + 1)]
    return out


def _notes_mesure(m, st, div):
    """Notes (début dans la mesure en noires, élément) de la portée st, et divisions à jour."""
    pos, last, out = F(0), F(0), []
    for el in m:
        if el.tag == 'attributes' and el.find('divisions') is not None:
            div = int(el.findtext('divisions'))
        elif el.tag == 'note':
            if el.find('grace') is not None:
                continue
            d = F(int(el.findtext('duration') or 0), div)
            if el.find('chord') is not None:
                pos = last
            if el.find('pitch') is not None and (el.findtext('staff') or '1') == st:
                out.append((pos, el))
            last = pos
            pos += d
        elif el.tag == 'backup':
            pos -= F(int(el.findtext('duration')), div)
        elif el.tag == 'forward':
            pos += F(int(el.findtext('duration')), div)
    return out, div


def _pose_paroles(el, paroles):
    """Syllabes d'une note réécrites (même forme que edition.op_paroles)."""
    for ly in el.findall('lyric'):
        el.remove(ly)
    for k, v in sorted(paroles.items(), key=lambda kv: str(kv[0])):
        ly = ET.Element('lyric', number=str(k))
        ET.SubElement(ly, 'syllabic').text = v.get('syl', 'single')
        ET.SubElement(ly, 'text').text = v['texte']
        # après les éléments qui précèdent <lyric> dans le schéma (notations...), avant <play> et suivants
        apres = [i for i, x in enumerate(el) if x.tag in ('play', 'listen')]
        el.insert(apres[0] if apres else len(el), ly)


def paroles_fichier(xml, dossier_pages, pages=None, modele=None, progres=None):
    """Relecture IA des paroles du MusicXML d'Audiveris (avant la seconde lecture, qui les reporte) : page par page,
    lignes douteuses relues sur l'image d'origine (dossier_pages/pageNNN.png). Le fichier est réécrit s'il change.
    Renvoie le journal."""
    from . import lecture, ocr_paroles
    xml = Path(xml)
    total = {'pages': 0, 'appels': 0, 'en_cache': 0, 'secondes': 0.0, 'entree': 0, 'sortie': 0, 'acceptees': 0,
             'refusees': 0, 'syllabes': 0, 'echecs': 0, 'abandon': False}
    if not ocr_paroles.LEXIQUE.exists():
        return total
    lex = ocr_paroles.Lexique.charge()
    root = ET.parse(xml).getroot()
    A = lecture.lire_musicxml(xml, 'omr', reprises=False)
    ms0 = root.find('part').findall('measure')
    d_pages = [i for i, m in enumerate(ms0) if i == 0 or m.find('print[@new-page="yes"]') is not None]
    d_sys = [i for i, m in enumerate(ms0) if i == 0 or m.find('print[@new-page="yes"]') is not None
             or m.find('print[@new-system="yes"]') is not None]
    pages = pages or list(range(1, len(d_pages) + 1))
    xp = _portees_xml(root)
    if len(pages) != len(d_pages) or len(xp) != len(A['portees']) or len(A['mesures']) != len(ms0):
        return dict(total, erreur='pages ou portées non reconnues')
    n_de = {m['orig']: m['n'] for m in A['mesures']}
    debut = {m['n']: F(m['debut']) for m in A['mesures']}
    changements, suivi = [], {'de_suite': 0}
    for k, (pg, s, e) in enumerate(zip(pages, d_pages, d_pages[1:] + [len(ms0)])):
        png = Path(dossier_pages) / f'page{pg:03d}.png'
        if not png.exists():
            continue
        if progres:
            progres(f'Relecture IA des paroles : page {k + 1} sur {len(pages)}')
        Ap = lecture._extrait(A, s, e)
        sd = [i for i in d_sys if s <= i < e]
        systemes = [[n_de[i] for i in range(a, b)] for a, b in zip(sd, sd[1:] + [e])]
        M2, j = relit_paroles(Ap, png, systemes, lex, modele=modele, suivi=suivi)
        total['pages'] += 1
        total['echecs'] += j['echecs']
        if j['abandon']:
            total['abandon'] = True
        for c in ('appels', 'en_cache', 'secondes', 'entree', 'sortie'):
            total[c] += j[c]
        total['acceptees'] += len(j['acceptees'])
        total['refusees'] += len(j['refusees'])
        for jp, (p1, p2) in enumerate(zip(Ap['portees'], M2['portees'])):
            if p1 is p2:
                continue
            for a, b in zip(p1['notes'], p2['notes']):
                if a.get('paroles') != b.get('paroles'):
                    changements.append((jp, b['mesure'], F(b['t']) - debut[b['mesure']], b['pitch'], b['paroles']))
    if not changements:
        return total
    for jp, n, t, pitch, paroles in changements:
        part, st = xp[jp]
        ms = part.findall('measure')
        div = 1
        for m in ms[:n - 1]:  # divisions en vigueur au début de la mesure
            for a in m.findall('attributes/divisions'):
                div = int(a.text)
        notes, _ = _notes_mesure(ms[n - 1], st, div)
        el, tete = None, None
        for pos, x in notes:  # la tête de l'accord qui contient la note (les paroles vont sur la tête)
            if pos == t and x.find('chord') is None:
                tete = x
            if pos == t and _midi(x) == pitch:
                el = x if x.find('chord') is None else tete
                break
        if el is not None:
            _pose_paroles(el, paroles)
            total['syllabes'] += 1
    ET.ElementTree(root).write(xml, encoding='utf-8', xml_declaration=True)
    return total
