"""Lecture d'une page de partition entière par Claude (prototype, chantier S).

On envoie l'image de la page (ou ses bandes de systèmes, pour garder de la résolution) à Claude par `claude -p`,
avec l'abonnement de l'utilisateur (comme `relecture.py`). Claude renvoie une transcription compacte : par
système, par portée, par mesure, une chaîne par voix (« C4:1[Glo-|Ky-]  R:0.5 ... »). Elle est convertie en
MusicXML, que `lecture.lire_musicxml` relit comme la sortie d'un lecteur d'images.

**Usage personnel et local seulement** : l'abonnement ne peut pas servir à une appli publique. Désactivé par
défaut. Les réponses sont mises en cache par empreinte (image, consigne, modèle) : on ne paie jamais deux fois.
"""
import os
import re
import unicodedata
import xml.etree.ElementTree as ET
from fractions import Fraction as F
from pathlib import Path

from . import relecture

MODELE = os.environ.get('CHORUS_LECTURE_IA_MODELE', 'opus')
CACHE = Path(os.environ.get('CHORUS_LECTURE_IA_CACHE', Path(__file__).resolve().parents[2] / 'livraisons' / 'S' / 'cache'))

CONSIGNE = (
    "Tu es un copiste expert qui transcrit une page de partition de chorale scannée, note par note, sans rien "
    "omettre. Tu recopies ce qui est écrit, tu n'inventes rien et tu ne corriges pas la musique. Réponds seulement "
    "par le JSON demandé.")

FORMAT = """Transcris la page entière, système par système (de haut en bas), portée par portée (de haut en bas),
mesure par mesure. Les images sont la page découpée en bandes, de haut en bas ; une bande peut couper un système.

Pour chaque portée d'un système : « nom » (étiquette écrite au début de la portée, comme « Soprano », « S. A. »,
« Ténor », « Basse », « Piano » ; si rien n'est écrit, reprends le nom de la même portée au système précédent,
sinon déduis-le : « Soprano », « Alto », « Ténor », « Basse », « S A », « T B », « Piano main droite »...),
« cle » (G, G8 = clé de sol avec un 8 dessous, F, C3, C4), et la liste des mesures. Toutes les portées d'un système
ont le même nombre de mesures. Pour chaque mesure : « chiffrage » (« 3/4 », « C » = 4/4, « C| » = 2/2) seulement
s'il est écrit au début de cette mesure, sinon chaîne vide ; « armure » = nombre de dièses (positif) ou de bémols
(négatif) en vigueur ; « voix » = une chaîne par voix de la portée (une seule s'il n'y a qu'une voix ou des
accords ; deux si les hampes haut et bas portent des rythmes différents, voix des hampes vers le haut d'abord).

Chaîne d'une voix : des éléments séparés par des espaces, dans l'ordre du temps.
- Note : hauteur anglaise + octave telle qu'on la lit dans la clé (C4 = do du milieu ; pour la clé G8, lis
  comme une clé de sol ordinaire), armure et altérations accidentelles appliquées (Bb3, F#4, Eb5), puis « : » et
  la durée en noires : 4 ronde, 2 blanche, 1 noire, 0.5 croche, 0.25 double croche, 3 blanche pointée, 1.5 noire
  pointée, 0.75 croche pointée, 1/3 croche de triolet, 2/3 noire de triolet.
- Accord (plusieurs têtes sur une même hampe) : hauteurs jointes par « + » : C4+E4:1.
- Silence : R:durée ; pause d'une mesure entière : R:durée de la mesure.
- Liaison de prolongation vers la note suivante : « ~ » après la durée : G4:2~ G4:1.
- Paroles : entre crochets juste après la note, un élément par ligne de paroles imprimée sous la portée,
  numérotées de haut en bas (1re ligne, 2e ligne...), qu'il s'agisse de couplets ou de la ligne propre à une autre
  voix, séparés par « | » ; une syllabe par note telle qu'imprimée, avec « - » à la fin si le mot continue sur la
  note suivante : C4:1[Glo-]  D4:1[ri-]  E4:2[a]  ou, avec deux lignes, C4:1[Glo-|Ky-]. Ligne vide : [|Ky-].
  Chaque syllabe va sur la note de la voix qu'elle accompagne : si la 2e ligne suit le rythme de la voix du bas de
  la portée, elle va sur cette voix (D4:1[|Ho-]) ; si une ligne vaut pour les deux voix, sur la voix du haut
  seulement. Pas de crochets sur une note sans syllabe (mélisme, note liée). Écris les paroles seulement sur la
  portée sous laquelle elles sont imprimées. Une espace dans une syllabe s'écrit « _ ».
Chaque voix remplit exactement la mesure (sauf levée ou dernière mesure incomplète). Ne saute aucune mesure.

Donne aussi « titre », « tempo » (indication écrite au début : mot et/ou métronome, ex. « Andante ♩ = 72 », vide
si rien) et « indications » (autres mots de jeu ou de tempo écrits sur la page : rit., a tempo, f, p, cresc.,
Solo, Tutti...)."""

SCHEMA = {
    'type': 'object',
    'properties': {
        'titre': {'type': 'string'}, 'tempo': {'type': 'string'},
        'indications': {'type': 'array', 'items': {'type': 'string'}},
        'systemes': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {'portees': {'type': 'array', 'items': {
                'type': 'object',
                'properties': {
                    'nom': {'type': 'string'}, 'cle': {'type': 'string'},
                    'mesures': {'type': 'array', 'items': {
                        'type': 'object',
                        'properties': {'chiffrage': {'type': 'string'}, 'armure': {'type': 'integer'},
                                       'voix': {'type': 'array', 'items': {'type': 'string'}}},
                        'required': ['chiffrage', 'armure', 'voix'], 'additionalProperties': False}}},
                'required': ['nom', 'cle', 'mesures'], 'additionalProperties': False}}},
            'required': ['portees'], 'additionalProperties': False}}},
    'required': ['titre', 'tempo', 'indications', 'systemes'], 'additionalProperties': False}


# --- image ------------------------------------------------------------------------------------------------------

def bandes(png, max_portees=None):
    """Images de la page redressée, coupées entre les portées aux plus grands blancs (fins de système d'abord),
    au plus « max_portees » portées par bande : 4 si la page tient dans la largeur que Claude voit sans réduire
    (~1 600 pixels, soit 150 dpi), 2 au-delà, pour que Claude ne réduise pas trop l'image. Sans portées repérées :
    la page entière."""
    from PIL import Image
    im = relecture.redresse(Image.open(png).convert('L'))
    if max_portees is None:
        max_portees = 4 if im.size[0] <= 1600 else 2
    ps = relecture.portees_image(im)
    if len(ps) <= max_portees:
        return [im]
    # écarts entre portées voisines ; on coupe aux plus grands jusqu'à ce que chaque bande tienne
    groupes = [list(range(len(ps)))]
    while any(len(g) > max_portees for g in groupes):
        g = max(groupes, key=len)
        # coupe au plus grand blanc, en préférant les coupes qui équilibrent un peu
        k = max(range(1, len(g)), key=lambda i: (ps[g[i]][0] - ps[g[i - 1]][1]) * (1 + 0.15 * min(i, len(g) - i)))
        j = groupes.index(g)
        groupes[j:j + 1] = [g[:k], g[k:]]
    h = im.size[1]
    out = []
    for j, g in enumerate(groupes):
        haut = 0 if j == 0 else (ps[groupes[j - 1][-1]][1] + ps[g[0]][0]) / 2
        bas = h if j + 1 == len(groupes) else (ps[g[-1]][1] + ps[groupes[j + 1][0]][0]) / 2
        out.append(im.crop((0, int(haut), im.size[0], int(bas))))
    return out


CORRIGE = """

Une lecture automatique de cette page est donnée ci-dessous, au même format (JSON ; clés et armures non données).
Elle contient des erreurs : notes fausses, manquantes ou en trop, rythmes faux, paroles mal lues ou mal placées,
portées ou mesures mal découpées. Pars de cette lecture et rends la transcription complète et juste de la page
entière d'après l'image : garde ce qui est juste, corrige le reste. Exception à la règle des hauteurs : comme dans
cette lecture, écris les hauteurs réelles, c'est-à-dire une octave plus bas que la lecture en clé de sol pour une
portée en clé G8 (la note du 3e interligne d'une clé G8, C5 en clé de sol, s'écrit C4 ici).

"""


def _jeton(hs, d, paroles=None):
    t = ('+'.join(relecture.nom_hauteur(h) for h in hs) if hs else 'R') + ':' + relecture.nom_duree(d)
    if paroles:
        k = max(paroles)
        t += '[' + '|'.join((paroles.get(c) or '').replace(' ', '_') for c in range(1, k + 1)) + ']'
    return t


def compacte_page(M, tirets=True):
    """Lecture M (lecture.lire_musicxml) au format du SCHEMA, pour la donner à corriger. Hauteurs réelles (une
    portée de ténor en clé de sol octaviée est donc écrite une octave plus bas que ce qu'on lit). tirets=False :
    syllabes sans le tiret des mots coupés (forme donnée à Claude pendant les mesures des faux scans du chantier S,
    pour en retrouver les réponses en cache)."""
    mes = [m for m in M['mesures'] if m.get('passage', 1) == 1]
    systemes, cour = [], None
    for m in mes:
        cle = (m.get('page'), m.get('sys'))
        if cour is None or cle != cour[0]:
            cour = (cle, [])
            systemes.append(cour)
        cour[1].append(m)
    out, ts_prec = [], None
    for _, ms in systemes:
        portees = []
        for p in M['portees']:
            notes = [n for n in p['notes'] if n.get('passage', 1) == 1]
            mesures, ts_p = [], ts_prec
            for m in ms:
                ev = {}
                for n in notes:
                    if n['mesure'] == m['n']:
                        e = ev.setdefault(n['voix'], {}).setdefault(F(n['t']), [F(n['dur']), [], {}])
                        e[1].append(n['pitch'])
                        for c, v in (n.get('paroles') or {}).items():
                            if str(c).isdigit() and v.get('texte'):
                                syl = v['texte'] + ('-' if tirets and v.get('syl') in ('begin', 'middle') else '')
                                e[2].setdefault(int(c), syl)
                for s_ in p.get('silences', []):
                    if s_.get('passage', 1) == 1 and s_['mesure'] == m['n']:
                        ev.setdefault(s_['voix'], {}).setdefault(F(s_['t']), [F(s_['dur']), [], {}])
                voix = ['  '.join(_jeton(sorted(h), d, pa) for _, (d, h, pa) in sorted(e.items()))
                        for _, e in sorted(ev.items())]
                ts = tuple(m.get('ts') or (4, 4))
                mesures.append({'chiffrage': f'{ts[0]}/{ts[1]}' if ts != ts_p else '', 'voix': voix})
                ts_p = ts
            portees.append({'nom': p.get('nom') or '', 'mesures': mesures})
        ts_prec = ts_p
        out.append({'portees': portees})
    return {'systemes': out}


def lit_page(png, modele=None, decoupe='bandes', cache=None, effort=None, lecture=None, tirets=True):
    """Réponse de Claude pour une page (dict du SCHEMA ou None) et compte rendu de l'appel. « lecture » : une
    lecture du moteur (modèle de lire_musicxml) que Claude corrige au lieu de partir de rien."""
    import json
    from PIL import Image
    images = bandes(png) if decoupe == 'bandes' else [relecture.redresse(Image.open(png).convert('L'))]
    texte = FORMAT + f"\n\nLa page est en {len(images)} image(s)."
    if lecture is not None:
        texte += CORRIGE + json.dumps(compacte_page(lecture, tirets), ensure_ascii=False)
    return relecture.appelle(texte, images, schema=SCHEMA, modele=modele or MODELE, consigne=CONSIGNE,
                             cache=cache or CACHE, effort=effort)


# --- lecture de la forme compacte -------------------------------------------------------------------------------

JETON = re.compile(r'^(?P<h>[^:\[\]]+):(?P<d>[0-9./]+)(?P<lie>~?)(?:\[(?P<p>[^\]]*)\])?(?P<lie2>~?)$')


def lit_jeton(tok):
    """« C4+E4:1~[Glo-|Ky-] » -> (durée, [hauteurs], liée, [syllabes par couplet ou None])."""
    m = JETON.match(tok)
    if not m:
        raise ValueError(tok)
    h = m.group('h')
    hs = [] if h.upper() in ('R', 'REST') else sorted(relecture.hauteur(x) for x in h.split('+'))
    d = relecture.duree(m.group('d'))
    if d <= 0:
        raise ValueError(tok)
    syl = None
    if m.group('p') is not None:
        syl = [s.strip().replace('_', ' ') or None for s in m.group('p').split('|')]
    return d, hs, bool(m.group('lie') or m.group('lie2')), syl


def lit_voix(txt):
    out, erreurs = [], 0
    for tok in txt.split():
        try:
            out.append(lit_jeton(tok))
        except (ValueError, ZeroDivisionError):
            erreurs += 1
    return out, erreurs


# --- MusicXML ---------------------------------------------------------------------------------------------------

DIV = 48
TYPES = {F(4): ('whole', 0), F(6): ('whole', 1), F(2): ('half', 0), F(3): ('half', 1), F(1): ('quarter', 0),
         F(3, 2): ('quarter', 1), F(1, 2): ('eighth', 0), F(3, 4): ('eighth', 1), F(1, 4): ('16th', 0),
         F(3, 8): ('16th', 1), F(1, 8): ('32nd', 0)}
TRIOLETS = {F(2, 3): 'quarter', F(1, 3): 'eighth', F(1, 6): '16th', F(4, 3): 'half'}
CLES = {'G': ('G', 2, 0), 'G8': ('G', 2, -1), 'F': ('F', 4, 0), 'C3': ('C', 3, 0), 'C4': ('C', 4, 0),
        'C1': ('C', 1, 0), 'F8': ('F', 4, -1)}
PAS = ['C', 'C', 'D', 'D', 'E', 'F', 'F', 'G', 'G', 'A', 'A', 'B']
ALT = [0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0]
PAS_B = ['C', 'D', 'D', 'E', 'E', 'F', 'G', 'G', 'A', 'A', 'B', 'B']
ALT_B = [0, -1, 0, -1, 0, 0, -1, 0, -1, 0, -1, 0]


def _chiffrage(txt):
    t = (txt or '').strip().replace(' ', '')
    if not t:
        return None
    if t in ('C', 'c'):
        return (4, 4)
    if t in ('C|', '¢', 'c|'):
        return (2, 2)
    m = re.fullmatch(r'(\d+)/(\d+)', t)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _sub(el, tag, text=None, **att):
    e = ET.SubElement(el, tag, {k.replace('_', '-'): str(v) for k, v in att.items()})
    if text is not None:
        e.text = str(text)
    return e


def _hauteur_xml(note, midi, bemols):
    k = midi % 12
    pas, alt = (PAS_B[k], ALT_B[k]) if bemols else (PAS[k], ALT[k])
    p = _sub(note, 'pitch')
    _sub(p, 'step', pas)
    if alt:
        _sub(p, 'alter', alt)
    _sub(p, 'octave', midi // 12 - 1)


def _cle_nom(nom):
    return ''.join(c for c in unicodedata.normalize('NFD', nom or '').lower() if c.isalpha())


def parties(systemes):
    """Parties de la partition et, par système, la partie de chaque portée. Un système qui a autant de portées que
    le précédent les garde dans l'ordre (noms abrégés : « Soprano » puis « S. ») ; sinon chaque portée rejoint la
    partie de même nom (ou de même initiale), ou en ouvre une nouvelle (contre-chant, solo, piano ajoutés)."""
    noms, places, prec = [], [], None
    for s in systemes:
        ps = s.get('portees') or []
        if prec is not None and len(ps) == len(prec):
            places.append(list(prec))
            continue
        pris, place = set(), []
        for k, p in enumerate(ps):
            c = _cle_nom(p.get('nom'))
            j = next((j for j, nm in enumerate(noms) if j not in pris and c and _cle_nom(nm) == c), None)
            if j is None:
                j = next((j for j, nm in enumerate(noms) if j not in pris and c and _cle_nom(nm)[:1] == c[:1]
                          and (len(c) <= 2 or len(_cle_nom(nm)) <= 2)), None)
            if j is None and not noms[len(ps):] and len(ps) <= len(noms) and k not in pris and not c:
                j = k
            if j is None:
                noms.append(p.get('nom') or f'Portée {len(noms) + 1}')
                j = len(noms) - 1
            pris.add(j)
            place.append(j)
        places.append(place)
        prec = place
    return noms, places


def vers_musicxml(rep, reelles=False):
    """MusicXML (texte) d'une réponse du SCHEMA, et un compte rendu (jetons illisibles, portées). « reelles » : les
    hauteurs sont déjà les hauteurs réelles (pas de transposition des clés octaviées)."""
    systemes = rep.get('systemes') or []
    noms, places = parties(systemes)
    nb = len(noms)
    root = ET.Element('score-partwise', version='3.1')
    if rep.get('titre'):
        _sub(_sub(root, 'work'), 'work-title', rep['titre'])
    pl = _sub(root, 'part-list')
    for k, nom in enumerate(noms):
        sp = _sub(pl, 'score-part', id=f'P{k + 1}')
        _sub(sp, 'part-name', nom)
    erreurs, ts = 0, (4, 4)
    # chiffrage commun du système, mesure par mesure (la première portée qui en écrit un fait foi)
    parts = [_sub(root, 'part', id=f'P{k + 1}') for k in range(nb)]
    n = 0
    etats = {}
    cles_cour = [None] * nb
    armure_cour = [None] * nb
    for si, s in enumerate(systemes):
        ps = s.get('portees') or []
        nm = max((len(p.get('mesures') or []) for p in ps), default=0)
        for mi in range(nm):
            n += 1
            for p in ps:
                ms = p.get('mesures') or []
                if mi < len(ms):
                    c = _chiffrage(ms[mi].get('chiffrage'))
                    if c:
                        ts = c
                        break
            longueur = F(4 * ts[0], ts[1])
            # barres de reprise et fins alternatives reprises de la lecture du moteur (lecture mixte), dans toutes
            # les parties (les reprises se lisent sur la première)
            barres = next((ms[mi]['barres'] for ms in (p.get('mesures') or [] for p in ps)
                           if mi < len(ms) and ms[mi].get('barres')), [])
            for k in range(nb):
                me = _sub(parts[k], 'measure', number=n)
                if mi == 0:
                    _sub(me, 'print', **({'new_page': 'yes'} if s.get('nouvelle_page') and n > 1 else {'new_system': 'yes'}))
                p = ps[places[si].index(k)] if k in places[si] else None
                m = (p.get('mesures') or [])[mi] if p and mi < len(p.get('mesures') or []) else None
                cle = CLES.get((p or {}).get('cle', '').strip().upper().replace('_', ''), CLES['G']) if p else (cles_cour[k] or CLES['G'])
                armure = int(m.get('armure', 0)) if m else (armure_cour[k] or 0)
                att = None
                if n == 1 or cle != cles_cour[k] or armure != armure_cour[k] or (m and _chiffrage(m.get('chiffrage'))):
                    att = _sub(me, 'attributes')
                    if n == 1:
                        _sub(att, 'divisions', DIV)
                    if n == 1 or armure != armure_cour[k]:
                        _sub(_sub(att, 'key'), 'fifths', armure)
                    if n == 1 or (m and _chiffrage(m.get('chiffrage'))):
                        t = _sub(att, 'time')
                        _sub(t, 'beats', ts[0])
                        _sub(t, 'beat-type', ts[1])
                    if n == 1 or cle != cles_cour[k]:
                        c = _sub(att, 'clef')
                        _sub(c, 'sign', cle[0])
                        _sub(c, 'line', cle[1])
                        if cle[2]:
                            _sub(c, 'clef-octave-change', cle[2])
                cles_cour[k], armure_cour[k] = cle, armure
                lues = [lit_voix(v) for v in (m.get('voix') if m else [])]
                erreurs += sum(e for _, e in lues)
                voix = [v for v, _ in lues if v]
                if not voix:
                    voix = [[(longueur, [], False, None)]]
                for vi, v in enumerate(voix, 1):
                    if vi > 1:
                        _sub(_sub(me, 'backup'), 'duration', int(sum((d for d, *_ in voix[vi - 2]), F(0)) * DIV))
                    _ecrit_voix(me, v, vi, 0 if reelles else cle[2], armure < 0, longueur if len(v) == 1 and not v[0][1] else None,
                                etats.setdefault((k, vi), {}))
                for b in barres:
                    el = ET.fromstring(b)
                    if el.get('location') == 'left':
                        me.insert(sum(1 for x in me if x.tag in ('print', 'attributes')), el)
                    else:
                        me.append(el)
    xml = ET.tostring(root, encoding='unicode')
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + xml, {'jetons_illisibles': erreurs, 'portees': nb, 'mesures': n}


def _ecrit_voix(me, v, vi, octave, bemols, pause, etat):
    """etat : {'suite': {couplet: le mot continue}, 'lies': hauteurs liées depuis la note précédente}, gardé d'une
    mesure à l'autre pour une même voix d'une même portée."""
    suite = etat.setdefault('suite', {})
    for d, hs, lie, syl in v:
        lies, etat['lies'] = etat.get('lies', set()), set(hs) if lie else set()
        dd = int(round(d * DIV))
        if dd <= 0:
            continue
        for j, h in enumerate(hs or [None]):
            no = _sub(me, 'note')
            if j:
                _sub(no, 'chord')
            if h is None:
                r = _sub(no, 'rest')
                if pause:
                    r.set('measure', 'yes')
            else:
                _hauteur_xml(no, h + 12 * octave, bemols)
            _sub(no, 'duration', dd)
            if h is not None and h in lies:
                _sub(no, 'tie', type='stop')
            if lie and h is not None:
                _sub(no, 'tie', type='start')
            _sub(no, 'voice', vi)
            if d in TYPES and not (h is None and pause):
                t, pts = TYPES[d]
                _sub(no, 'type', t)
                for _ in range(pts):
                    _sub(no, 'dot')
            elif d in TRIOLETS:
                _sub(no, 'type', TRIOLETS[d])
                tm = _sub(no, 'time-modification')
                _sub(tm, 'actual-notes', 3)
                _sub(tm, 'normal-notes', 2)
            if h is not None and (h in lies or lie):
                nt = _sub(no, 'notations')
                if h in lies:
                    _sub(nt, 'tied', type='stop')
                if lie:
                    _sub(nt, 'tied', type='start')
            if j == 0 and syl and h is not None:
                for c, s in enumerate(syl, 1):
                    if not s:
                        continue
                    continue_apres = s.endswith('-')
                    texte = s.rstrip('-').lstrip('-') or s
                    avant = suite.get(c, False)
                    syllabique = ('middle' if continue_apres else 'end') if avant else ('begin' if continue_apres else 'single')
                    suite[c] = continue_apres
                    ly = _sub(no, 'lyric', number=c)
                    _sub(ly, 'syllabic', syllabique)
                    _sub(ly, 'text', texte)


def ecrit_musicxml(rep, dst, reelles=False):
    xml, compte = vers_musicxml(rep, reelles)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    Path(dst).write_text(xml, encoding='utf-8')
    return compte



# --- lecture mixte (chantier U) ---------------------------------------------------------------------------------
# Les notes viennent du moteur, les paroles et la structure (mesures, chiffrages, noms des portées, titre, tempo) de
# la page corrigée par Claude ; Claude ne garde ses notes que dans les mesures douteuses : Audiveris et homr y lisent
# autre chose (le signal « désaccord » de doute.py), ou les notes du moteur ne vont pas avec la mesure de Claude
# (autre durée, syllabe sans note du moteur à la même attaque).

def _mesures(M):
    return [m for m in M['mesures'] if m.get('passage', 1) == 1]


def _dans(M, i, m):
    """Notes (hauteur, place dans la mesure, durée) de la portée i dans la mesure m d'une lecture."""
    d = F(m.get('debut') or 0)
    return [{'pitch': n['pitch'], 't': F(n['t']) - d, 'dur': F(n['dur'])} for n in M['portees'][i]['notes']
            if n.get('passage', 1) == 1 and n['mesure'] == m['n'] and n['pitch'] is not None]


DOUTE = 'inclus'  # critère des mesures douteuses (voir douteuses), choisi sur les faux scans du réglage


def _absentes(a, b):
    """Part des notes de b (autre lecteur) qui ne sont pas dans a (même hauteur, même place, même durée)."""
    if not b:
        return 0.0
    reste = [(n['pitch'], n['t'], n['dur']) for n in a]
    manque = 0
    for n in b:
        x = (n['pitch'], n['t'], n['dur'])
        if x in reste:
            reste.remove(x)
        else:
            manque += 1
    return manque / len(b)


def avis(M, autres):
    """{(portée, rang de la mesure dans la page): [notes de chaque autre lecteur]} : ce que les autres lecteurs
    (lectures de la même page) lisent dans chaque mesure de chaque portée de M, portées et mesures appariées comme
    dans doute.py ; avec, pour chaque lecteur, si ses mesures vont une à une avec celles de M."""
    from . import arbitre, doute
    ms = _mesures(M)
    out = {}
    for R in autres:
        mr = _mesures(R) if R else []
        if not ms or not mr:
            continue
        vers = doute._correspond(len(ms), len(mr), [F(m.get('duree') or 0) for m in ms],
                                 [F(m.get('duree') or 0) for m in mr])
        for i, j in arbitre.apparie(M, R):
            if i is None or j is None:
                continue
            for mi in range(len(ms)):
                rs = [r for r, x in enumerate(vers) if x == mi]
                out.setdefault((i, mi), []).append(([n for r in rs for n in _dans(R, j, mr[r])], len(rs) == 1))
    return out


def douteuses(M, autres, critere=None):
    """{(portée, rang de la mesure dans la page)} de la lecture retenue M (une page) où un autre lecteur (Audiveris,
    homr : lectures de la même page) lit autre chose (portées et mesures appariées comme dans doute.py). critere :
    « desaccord » : autres hauteurs ou autres durées (le signal « désaccord » de doute.py) ; « inclus » : l'autre
    lecteur lit une note que M n'a pas (homr ne lit qu'une voix sur deux par portée : lire moins de notes n'est pas
    un désaccord)."""
    critere = critere or DOUTE
    from . import doute
    ms = _mesures(M)
    out = set()
    for (i, mi), lus in avis(M, autres).items():
        a = _dans(M, i, ms[mi])
        for b, seule in lus:
            if critere == 'inclus':
                ecart = _absentes(a, b) if seule else (1.0 if len(b) > len(a) else 0.0)
            else:
                ecart = doute._ecart(a, b, seule)[1]
            if ecart > 0:
                out.add((i, mi))
    return out


def voix_moteur(M, i, m):
    """Voix de la portée i dans la mesure m d'une lecture, au format de lit_voix : [(durée, hauteurs, liée vers la
    suivante, None)]. Une note qui déborde de la mesure (notes liées fondues par lire_musicxml) y est coupée et liée ;
    sa suite est rendue par la mesure suivante. Les trous d'une voix deviennent des silences. Renvoie (voix, rangs
    des voix qui commencent par la suite d'une note liée)."""
    debut, long = F(m.get('debut') or 0), F(m.get('duree') or 0)
    fin = debut + long
    ev = {}
    p = M['portees'][i]
    for n in p['notes']:
        if n.get('passage', 1) != 1 or n['pitch'] is None:
            continue
        t, d = F(n['t']), F(n['dur'])
        if t + d <= debut or t >= fin:
            continue
        a, b = max(t, debut), min(t + d, fin)
        e = ev.setdefault(n['voix'], {}).setdefault(a - debut, [b - a, set(), t + d > fin, t < debut])
        e[1].add(n['pitch'])
    for s in p.get('silences', []):
        if s.get('passage', 1) == 1 and s['mesure'] == m['n']:
            ev.setdefault(s['voix'], {}).setdefault(F(s['t']) - debut, [F(s['dur']), set(), False, False])
    out, suites = [], set()
    for _, e in sorted(ev.items()):
        v, t = [], F(0)
        if e.get(F(0), [0, 0, 0, False])[3]:
            suites.add(len(out))
        for a, (d, hs, lie, _) in sorted(e.items()):
            if a < t:
                continue  # chevauchement dans une voix : la première note gagne
            if a > t:
                v.append((a - t, [], False, None))
            d = min(d, long - a) if long else d
            if d > 0:
                v.append((d, sorted(hs), lie, None))
                t = a + d
        if long and t < long:
            v.append((long - t, [], False, None))
        out.append(v)
    return out, suites


def _attaques(v, suite_liee=False):
    """[(place, rang du jeton)] des attaques d'une voix (pas les suites de notes liées)."""
    out, t, lies = [], F(0), set()
    for k, (d, hs, lie, _) in enumerate(v):
        if hs and not (set(hs) <= lies or (k == 0 and suite_liee)):
            out.append((t, k))
        lies = set(hs) if lie else set()
        t += d
    return out


def _jeton_voix(v):
    return '  '.join(('+'.join(relecture.nom_hauteur(h) for h in hs) if hs else 'R') + ':' + relecture.nom_duree(d)
                     + ('~' if lie and hs else '')
                     + ('[' + '|'.join((s or '').replace(' ', '_') for s in syl) + ']' if syl and any(syl) else '')
                     for d, hs, lie, syl in v)


def mesure_mixte(claude, moteur, suites=()):
    """Voix du moteur portant les syllabes de la mesure de Claude, ou None si elles ne vont pas ensemble (autre
    durée de mesure, syllabe de Claude sans attaque du moteur à la même place). claude, moteur : listes de voix
    (lit_voix, voix_moteur) ; suites : rangs des voix du moteur qui commencent par la suite d'une note liée."""
    long_c = max((sum((d for d, *_ in v), F(0)) for v in claude), default=F(0))
    long_m = max((sum((d for d, *_ in v), F(0)) for v in moteur), default=F(0))
    if claude and long_c != long_m:
        return None
    att = [{t: k for t, k in _attaques(v, vi in suites)} for vi, v in enumerate(moteur)]
    out = [[list(x) for x in v] for v in moteur]
    pris = set()
    for vc, v in enumerate(claude):
        for t, k in _attaques(v):
            syl = v[k][3]
            if not syl or not any(syl):
                continue
            # même voix d'abord, puis n'importe quelle voix qui attaque au même endroit
            cands = ([vc] if vc < len(att) else []) + [x for x in range(len(att)) if x != vc]
            vm = next((x for x in cands if t in att[x] and (x, t) not in pris), None)
            if vm is None:
                return None
            pris.add((vm, t))
            out[vm][att[vm][t]][3] = syl
    return [[tuple(x) for x in v] for v in out]


def _proches(a, b):
    """Ressemblance (0..1) de deux contenus de mesure (Counter des hauteurs de toutes les portées)."""
    if not a and not b:
        return 1.0
    return sum((a & b).values()) / max(1, sum((a | b).values()))


def aligne_mesures(cc, cm, seuil=0.5):
    """Mesure du moteur (rang ou None) de chaque mesure de Claude : dans l'ordre si elles sont en même nombre,
    sinon par l'alignement de leurs contenus (cc, cm : Counter des hauteurs), en ne gardant que les mesures assez
    ressemblantes (une mesure coupée en deux ou deux mesures fondues en une par l'un des lecteurs)."""
    if len(cc) == len(cm):
        return list(range(len(cc)))
    n, m = len(cc), len(cm)
    S = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            S[i][j] = max(S[i - 1][j - 1] + _proches(cc[i - 1], cm[j - 1]), S[i - 1][j], S[i][j - 1])
    out, i, j = [None] * n, n, m
    while i and j:
        s = _proches(cc[i - 1], cm[j - 1])
        if S[i][j] == S[i - 1][j - 1] + s:
            out[i - 1] = j - 1 if s >= seuil else None
            i, j = i - 1, j - 1
        elif S[i][j] == S[i - 1][j]:
            i -= 1
        else:
            j -= 1
    return out


def melange(rep, M, autres=(), journal=None, barres=None):
    """Page mixte au format du SCHEMA : la réponse de Claude « rep » (hauteurs réelles) dont chaque mesure non
    douteuse reçoit les notes de la lecture du moteur M (même page). Mesures appariées par leur contenu
    (aligne_mesures) ; dans chaque système, les portées de Claude vont dans l'ordre avec les portées du moteur qui y
    chantent (le moteur garde toutes ses portées sur toute la partition, vides là où un système en a moins). Un
    système dont les portées ne vont pas ensemble (autre nombre, hauteurs trop loin) reste à Claude. barres : par
    mesure de M, les barres de reprise et fins alternatives du moteur (MusicXML), que le format de Claude n'a pas
    (sans elles, le second couplet d'une reprise n'est jamais chanté)."""
    import statistics
    from collections import Counter
    journal = journal if journal is not None else {}
    ms = _mesures(M)
    nb = len(M['portees'])
    systemes = rep.get('systemes') or []
    if not systemes or any(len({len(p.get('mesures') or []) for p in s.get('portees') or []}) > 1 for s in systemes):
        journal['forme'] = 'mesures'
        return rep
    ref = [(si, j) for si, s in enumerate(systemes) for j in range(len((s.get('portees') or [{}])[0].get('mesures') or []))]

    def notes_c(si, j, k):
        return [h for vx in systemes[si]['portees'][k]['mesures'][j].get('voix') or []
                for _, hs, _, _ in lit_voix(vx)[0] for h in hs]

    cc = [Counter(h for k in range(len(systemes[si]['portees'])) for h in notes_c(si, j, k)) for si, j in ref]
    cm = [Counter(n['pitch'] for k in range(nb) for n in _dans(M, k, m)) for m in ms]
    vers = aligne_mesures(cc, cm)
    if len(ref) != len(ms):
        journal['alignees'] = [len(ref), len(ms), sum(x is not None for x in vers)]
    dout = douteuses(M, [a for a in autres if a])
    compte = {'moteur': 0, 'douteuses': 0, 'autre_rythme': 0, 'sans_partenaire': 0}
    formes = Counter()
    nouv = [[[dict(me) for me in p.get('mesures') or []] for p in s.get('portees') or []] for s in systemes]
    for si, s in enumerate(systemes):
        cis = [ci for ci, (a, _) in enumerate(ref) if a == si]
        nc = len(s.get('portees') or [])
        for ci in cis:
            mi = vers[ci]
            if mi is not None and barres and mi < len(barres) and barres[mi]:
                for kc in range(nc):
                    nouv[si][kc][ref[ci][1]]['barres'] = barres[mi]
        mis = [vers[ci] for ci in cis if vers[ci] is not None]
        if not mis or not nc:
            compte['sans_partenaire'] += len(cis) * nc
            continue
        pleines = [k for k in range(nb) if any(_dans(M, k, ms[mi]) for mi in mis)]
        if len(pleines) != nc:
            if nb != nc:
                formes['portées'] += 1
                continue
            pleines = list(range(nb))
        ecarts = []
        for kc, km in enumerate(pleines):
            hc = [h for ci in cis for h in notes_c(si, ref[ci][1], kc)]
            hm = [n['pitch'] for mi in mis for n in _dans(M, km, ms[mi])]
            if hc and hm:
                ecarts.append(abs(statistics.median(hc) - statistics.median(hm)))
        if any(x > 7 for x in ecarts):
            formes['ordre des portées'] += 1
            continue
        for kc, km in enumerate(pleines):
            for ci in cis:
                mi, j = vers[ci], ref[ci][1]
                if mi is None:
                    compte['sans_partenaire'] += 1
                    continue
                if (km, mi) in dout:
                    compte['douteuses'] += 1
                    continue
                vm, liees = voix_moteur(M, km, ms[mi])
                claude = [v for v, _ in (lit_voix(x) for x in nouv[si][kc][j].get('voix') or [])]
                x = mesure_mixte(claude, vm, liees)
                if x is None:
                    compte['autre_rythme'] += 1
                    continue
                nouv[si][kc][j]['voix'] = [_jeton_voix(v) for v in x]
                compte['moteur'] += 1
    if formes:
        journal['forme'] = dict(formes)
    journal['mesures'] = compte
    return dict(rep, systemes=[dict(s, portees=[dict(p, mesures=nouv[si][k]) for k, p in enumerate(s.get('portees') or [])])
                               for si, s in enumerate(systemes)])


# --- dans l'appli -----------------------------------------------------------------------------------------------

PERTE_MAX = 0.4  # une page corrigée qui perd plus de 40 % des notes de la lecture du moteur est refusée


def mode():
    """« corrige » (CHORUS_LECTURE_IA=1 : la page corrigée par Claude remplace la lecture du moteur), « mixte »
    (CHORUS_LECTURE_IA=mixte : notes du moteur, paroles et structure de Claude, voir melange) ou None."""
    v = os.environ.get('CHORUS_LECTURE_IA', '').strip().lower()
    return {'1': 'corrige', 'corrige': 'corrige', 'mixte': 'mixte'}.get(v)


def active():
    """Option de l'appli, désactivée par défaut : CHORUS_LECTURE_IA=1 (ou mixte) et Claude Code installé (usage
    personnel avec l'abonnement de l'utilisateur ; jamais dans une appli publique)."""
    return mode() is not None and relecture.disponible()


def _nb_notes(M):
    return sum(1 for p in M['portees'] for n in p['notes'] if n.get('passage', 1) == 1)


def _pages_lecteur(xml, n):
    """Pages (lectures extraites) d'un MusicXML lu par un autre lecteur, ou None s'il n'a pas n pages."""
    from . import lecture
    try:
        part0 = lecture._xml_brut(xml).find('part')
        debuts = [i for i, m in enumerate(part0.findall('measure'))
                  if i == 0 or m.find('print[@new-page="yes"]') is not None]
        if len(debuts) != n:
            return None
        L = lecture.lire_musicxml(xml, 'omr', reprises=False)
        return [lecture._extrait(L, s, e) for s, e in zip(debuts, debuts[1:] + [len(L['mesures'])])]
    except Exception:  # noqa: BLE001 - sans cet avis, aucune mesure n'est douteuse par désaccord
        return None


def relit_fichier(lu, dossier_pages, pages, sortie, modele=None, progres=None, appel=None, mixte=None):
    """Claude relit chaque page entière et corrige la lecture retenue du moteur (MusicXML « lu »). Renvoie
    (MusicXML corrigé ou None, journal). Tout ou rien : si une page échoue (pas de réponse, quota, réponse qui perd
    trop de notes), la lecture du moteur est gardée telle quelle. « appel » remplace lit_page (tests). « mixte »
    (par défaut : CHORUS_LECTURE_IA=mixte) : les mesures non douteuses gardent les notes du moteur (melange) ;
    l'avis des autres lecteurs vient de lu.musicxml (Audiveris) à côté de « lu » et de dossier_pages/pageNNN.musicxml
    (homr)."""
    from . import lecture
    appel = appel or lit_page
    mixte = mode() == 'mixte' if mixte is None else mixte
    part0 = lecture._xml_brut(lu).find('part')
    mesures_xml = part0.findall('measure')
    debuts = [i for i, m in enumerate(mesures_xml) if i == 0 or m.find('print[@new-page="yes"]') is not None]
    journal = {'pages': [], 'retenue': False}
    if len(debuts) != len(pages):
        journal['raison'] = 'pages et sauts de page ne correspondent pas'
        return None, journal
    A = lecture.lire_musicxml(lu, 'omr', reprises=False)
    bornes = list(zip(debuts, debuts[1:] + [len(A['mesures'])]))
    sortie = Path(sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    reponses = []
    journal['mode'] = 'mixte' if mixte else 'corrige'
    aud = None
    if mixte and (Path(lu).parent / 'lu.musicxml').exists() and Path(lu).name != 'lu.musicxml':
        aud = _pages_lecteur(Path(lu).parent / 'lu.musicxml', len(pages))
    for k, (pg, (s, e)) in enumerate(zip(pages, bornes)):
        if progres:
            progres(f'Lecture par Claude : page {k + 1} sur {len(pages)}')
        Ap = lecture._extrait(A, s, e)
        rep, compte = appel(Path(dossier_pages) / f'page{pg:03d}.png', modele=modele, lecture=Ap)
        j = {'page': pg, **{c: compte.get(c) for c in ('secondes', 'entree', 'sortie', 'cache', 'erreur')}}
        journal['pages'].append(j)
        if rep is None:
            journal['raison'] = f'page {pg} : pas de réponse'
            return None, journal
        if mixte:
            autres = [aud[k] if aud else None]
            h = Path(dossier_pages) / f'page{pg:03d}.musicxml'
            if h.exists():
                try:
                    autres.append(lecture.lire_musicxml(h, 'omr', reprises=False))
                except Exception:  # noqa: BLE001
                    pass
            j['mixte'] = {}
            # reprises du moteur, si ses mesures écrites sont bien celles de sa lecture (même nombre)
            barres = [[ET.tostring(b, encoding='unicode') for b in mesures_xml[i].findall('barline')
                       if b.find('repeat') is not None or b.find('ending') is not None] for i in range(s, e)]                 if len(mesures_xml) == len(A['mesures']) else None
            rep = melange(rep, Ap, autres, j['mixte'], barres)
        f = sortie / f'page{pg:03d}.musicxml'
        j['conversion'] = ecrit_musicxml(rep, f, reelles=True)
        avant, apres = _nb_notes(Ap), _nb_notes(lecture.lire_musicxml(f, 'omr', reprises=False))
        j['notes'] = [avant, apres]
        if avant and apres < (1 - PERTE_MAX) * avant:
            journal['raison'] = f'page {pg} : {apres} notes au lieu de {avant}'
            return None, journal
        reponses.append(rep)
    # toutes les pages converties ensemble : une portée ajoutée sur une page (soliste, contre-chant) rejoint sa
    # partie par son nom au lieu de décaler les autres (assemblage page par page, au rang)
    tout = dict(reponses[0], systemes=[dict(sy, nouvelle_page=(i == 0))
                                       for r in reponses for i, sy in enumerate(r.get('systemes') or [])])
    xml = sortie / 'lecture_ia.musicxml'
    journal['conversion'] = ecrit_musicxml(tout, xml, reelles=True)
    journal['retenue'] = True
    return xml, journal
