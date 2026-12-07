"""Changements de tempo progressifs écrits en toutes lettres : « rit. », « rall. », « allarg. », « accel. »,
« a tempo ». Le fichier ne les joue pas (aucun <sound tempo>) : on en fait des rampes de la carte des temps
(`chant.CarteTemps`, tempo {t, qpm, progressif, qpm_fin}). Les tempos ajoutés ici portent « deduit » : ils ne
sont pas écrits en chiffres dans la partition.

Où s'arrête la rampe ? À la fin de son trait (« rit. - - - »), sinon au premier de : tempo écrit suivant, indication
suivante (« a tempo » ; une indication de même sens, « più rall. », repart d'où la rampe arrive), point d'orgue, double barre ou barre finale, fin de la 4e mesure (la sienne comprise ; un
« rit. » sans trait couvre la cadence, une à quatre mesures), fin de la pièce. Après une rampe qui s'arrête avant le
tempo écrit suivant, on reprend le tempo d'avant (le « a tempo » implicite après une cadence ou un point d'orgue).

Ampleur : la pulsation finit à 85 % (« rit. », « rall. », « allarg. ») ou 115 % (« accel. ») de celle du départ ;
« poco » la moitié (92 / 108 %), « molto » plus (75 / 125 %). La rampe étant linéaire, la durée de la cadence
s'allonge de ~8 % en moyenne : un ralenti net mais que le chœur suit, et en deçà des ralentis notés à la main dans
les réglages (« Ding dong merrily on high » : 81 % au milieu, 75 % à la fin), qu'on garde corrigeables dans
l'étape 3. Un ralenti déjà joué par paliers dans le fichier (tempos entre le texte et la fin de la rampe) est gardé
tel quel.
"""
import re
import unicodedata
from fractions import Fraction as F

RALENTIR = re.compile(r'\b(rit\.|ritard|rall\.|rallent|allarg|slentando)', re.I)
ACCELERER = re.compile(r'\b(accel|string\.|stringendo|affrett)', re.I)
A_TEMPO = re.compile(r'\ba\s+tempo\b|\btempo\s+(i|1|primo|1o|i°|1°)\b|\btempo\s+giusto\b', re.I)
POCO = re.compile(r'\bpoco\b', re.I)
POCO_A_POCO = re.compile(r'\bpoco\s+a\s+poco\b', re.I)  # « peu à peu » : pas « un peu »
MOLTO = re.compile(r'\b(molto|assai)\b', re.I)

FACTEUR = {'rit': 0.85, 'accel': 1.15}
POCO_F = 0.5     # « poco rit. » : la moitié de l'écart
MOLTO_F = 5 / 3  # « molto rit. » : 75 %
MESURES_MAX = 4
TEMPO_DEFAUT = 90.0


def classe(texte):
    """('rit'|'accel'|'a_tempo'|None, facteur de la pulsation à la fin de la rampe)."""
    t = unicodedata.normalize('NFKC', texte or '').strip()
    if not t:
        return None, 1.0
    rit, acc = RALENTIR.search(t), ACCELERER.search(t)
    if rit or acc:
        genre = 'rit' if rit and (not acc or rit.start() < acc.start()) else 'accel'
        ecart = FACTEUR[genre] - 1
        if MOLTO.search(t):
            ecart *= MOLTO_F
        elif POCO.search(POCO_A_POCO.sub('', t)):
            ecart *= POCO_F
        return genre, 1 + ecart
    if A_TEMPO.search(t):
        return 'a_tempo', 1.0
    return None, 1.0


def points_orgue(part):
    """Intervalles [début, fin) des points d'orgue (notes et silences), fusionnés."""
    iv = sorted({(n['t'], n['t'] + n['dur']) for p in part['portees'] for n in p['notes'] if n.get('po')}
                | {(s['t'], s['t'] + s['dur']) for p in part['portees'] for s in p['silences'] if s.get('po')})
    out = []
    for a, b in iv:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def applique(part):
    """Ajoute à part['tempos'] les rampes des indications part['indications'] ({t, texte} ; {t, tirets: 'stop'} ;
    {t, barre: True} pour une double barre ou une barre finale)."""
    ind = part.get('indications')
    if ind and part.get('mesures'):
        mes = part['mesures']
        fin = mes[-1]['debut'] + mes[-1]['duree']
        part['tempos'] = rampes(part['tempos'], ind, mes, points_orgue(part), fin)
    return part


def _en_vigueur(out, t):
    av = [x for x in out if x['t'] <= t]
    return av[-1] if av else None


def rampes(tempos, indications, mesures, orgues, fin):
    out = sorted((dict(x) for x in tempos), key=lambda x: x['t'])
    ind = sorted(indications, key=lambda x: x['t'])
    textes = [(x['t'], *classe(x.get('texte'))) for x in ind if x.get('texte')]
    textes = [x for x in textes if x[1]]
    stops = [x['t'] for x in ind if x.get('tirets') == 'stop']
    barres = [x['t'] for x in ind if x.get('barre')]
    debuts = [m['debut'] for m in mesures]
    reference = None  # tempo d'avant la dernière rampe : celui que rend « a tempo »
    en_chaine = False  # la rampe précédente s'arrête sur celle-ci (« poco rall. … più rall. »)
    for k, (t0, genre, facteur) in enumerate(textes):
        if t0 >= fin:
            continue
        cur = _en_vigueur(out, t0)
        if genre == 'a_tempo':
            if reference is not None and (cur is None or cur['qpm'] != reference or cur.get('progressif')):
                out = [x for x in out if x['t'] != t0] + [{'t': t0, 'qpm': reference, 'deduit': True}]
                out.sort(key=lambda x: x['t'])
            continue
        if cur is None:  # aucun tempo écrit avant : celui que l'appli prend au départ (metronome.depart)
            cur = {'t': F(0), 'qpm': next((x['qpm'] for x in out if not x.get('deduit')), TEMPO_DEFAUT)}
        if cur.get('progressif'):
            suiv = [x['t'] for x in out if x['t'] > cur['t']]
            if t0 < (suiv[0] if suiv else fin):
                continue  # déjà dans une rampe
        q0 = float(cur['qpm'])
        suivants = [x for x in out if x['t'] > t0]
        t_suiv = suivants[0]['t'] if suivants else None
        prochain, genre_suiv = next(((t, g) for t, g, _ in textes[k + 1:] if t > t0), (None, None))
        retour = None
        stop = next((s for s in stops if s > t0), None)
        if stop is not None and (prochain is None or stop <= prochain):
            fin_r = stop
        else:
            j = max(i for i, d in enumerate(debuts) if d <= t0)
            m4 = mesures[min(j + MESURES_MAX - 1, len(mesures) - 1)]
            cands = [fin, m4['debut'] + m4['duree'], prochain]
            cands += [b for b in barres if b > t0][:1]
            orgue = next(((a, b) for a, b in orgues if b > t0), None)
            fin_r = min(c for c in cands if c is not None and c > t0)
            if orgue is not None and orgue[0] > t0 and orgue[0] <= fin_r:
                # ralentir jusqu'au point d'orgue, le tenir lent, reprendre après lui
                fin_r, retour = orgue[0], orgue[1]
        if sum(1 for x in out if t0 < x['t'] <= fin_r) >= 2:
            continue  # ralenti déjà joué par paliers
        if t_suiv is not None and t_suiv <= fin_r:
            fin_r, retour = t_suiv, None
        enchaine = fin_r == prochain and genre_suiv == genre
        cible = round(q0 * facteur, 2)
        rampe = {'t': t0, 'qpm': q0, 'progressif': True, 'qpm_fin': cible, 'deduit': True}
        if t_suiv == fin_r and (suivants[0]['qpm'] - q0) * (facteur - 1) > 0:
            del rampe['qpm_fin']  # va jusqu'au tempo écrit qui suit (« rit. » vers un Adagio)
        nouveaux = [rampe]
        limite = t_suiv if t_suiv is not None else fin
        if fin_r < limite:  # la rampe va jusqu'au tempo suivant : en poser un à sa fin
            if enchaine:  # la suivante repart d'où celle-ci arrive
                nouveaux.append({'t': fin_r, 'qpm': cible, 'deduit': True})
            elif retour is None:
                nouveaux.append({'t': fin_r, 'qpm': q0, 'deduit': True})
            else:
                nouveaux.append({'t': fin_r, 'qpm': cible, 'deduit': True})
                if retour < limite:
                    nouveaux.append({'t': retour, 'qpm': q0, 'deduit': True})
        ts = {x['t'] for x in nouveaux}
        out = sorted([x for x in out if x['t'] not in ts] + nouveaux, key=lambda x: x['t'])
        if not en_chaine:
            reference = q0
        en_chaine = enchaine
    return out
