"""Clés et portées vues sur l'image d'un scan lu par homr seul (site public, sans Audiveris ; chantier 07q).

homr lit la clé de sol octaviée des ténors (un petit « 8 » sous la clé) comme une clé de sol simple : toute la
portée sort une octave trop haut. Avec Audiveris, l'arbitre le corrigeait en comparant les deux lecteurs
(arbitre.accorde_octaves) ; sans lui, arbitre.descend_octaves ne voit que les portées plus hautes que celle du
dessus, et rate les ténors en haut d'un système (TTBB, ténors seuls au-dessus de l'orgue...).

Ici on regarde l'image elle-même :
- portees(encre) : les portées de la page (cinq longs traits horizontaux à égale distance), de haut en bas ;
- huit(encre, portee) : un « 8 » sous la clé, petite tache compacte centrée sous la queue de la clé de sol (une
  simple mesure de la descente de l'encre se laissait tromper par les paroles et les signes sous la portée) ;
- octavie(modele, encre) : les portées de homr en clé de sol dont le « 8 » est vu sur la plupart des systèmes de la
  page sont descendues d'une octave (clé G8b).

Portées de homr et portées de l'image sont associées par leur rang : la page a ns systèmes (sauts de système du
MusicXML de homr) et np portées lues ; on ne décide que si l'image a exactement ns × np portées.
"""
import numpy as np

TRAIT = 12  # un morceau de ligne de portée fait au moins 1/12 de la largeur de la page
COLONNE = (0.3, 3.0)  # colonne de la clé, en interlignes depuis le début des lignes de la portée
VOTE = 0.5  # part des systèmes de la page où le « 8 » doit être vu


def _traits(encre):
    """Image des seuls longs traits horizontaux (lignes de portée)."""
    import cv2
    larg = max(3, encre.shape[1] // TRAIT // 4)
    return cv2.morphologyEx(encre.astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, larg), np.uint8)) > 0


def portees(encre):
    """Portées de la page, de haut en bas : [{'lignes': [y × 5], 'interligne', 'gauche', 'droite'}]."""
    traits = _traits(encre)
    prof = traits.sum(1)
    seuil = encre.shape[1] / TRAIT
    rangs = np.flatnonzero(prof >= seuil)
    if not len(rangs):
        return []
    # lignes : suites de rangées voisines, centre pondéré
    lignes, debut = [], rangs[0]
    for a, b in zip(rangs, list(rangs[1:]) + [None]):
        if b is None or b > a + 1:
            ys = np.arange(debut, a + 1)
            lignes.append(float((ys * prof[ys]).sum() / prof[ys].sum()))
            debut = b
    out, i = [], 0
    while i + 4 < len(lignes):
        g = lignes[i:i + 5]
        ecarts = np.diff(g)
        il = float(np.median(ecarts))
        if il >= 3 and np.all(np.abs(ecarts - il) <= 0.25 * il):
            bande = traits[int(g[0]) - 1:int(g[-1]) + 2]
            cols = np.flatnonzero(bande.any(0))
            out.append({'lignes': g, 'interligne': il, 'gauche': int(cols[0]), 'droite': int(cols[-1])})
            i += 5
        else:
            i += 1
    return out


def huit(encre, p):
    """Vrai si un « 8 » est vu sous la clé de la portée p : sous la ligne du bas, dans la colonne de la clé, une
    tache compacte (hauteur HUIT_H, largeur HUIT_L, en interlignes) dont le haut est à HUIT_HAUT de la ligne du bas,
    centrée sous la queue de la clé ; ou bien la queue elle-même qui descend jusque-là quand le « 8 » la touche."""
    import cv2
    il = p['interligne']
    yb = p['lignes'][-1]
    x0, x1 = int(p['gauche'] + COLONNE[0] * il), int(p['gauche'] + COLONNE[1] * il)
    y0, y1 = int(round(yb + 0.3 * il)), min(encre.shape[0], int(yb + 3.2 * il))
    if x1 <= x0 or y1 <= y0:
        return False
    zone = encre[y0:y1, x0:x1].astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(zone, connectivity=8)
    taches = [dict(x=st[k, 0] / il, y=(y0 + st[k, 1] - yb) / il, l=st[k, 2] / il, h=st[k, 3] / il, a=st[k, 4])
              for k in range(1, n) if st[k, 4] >= 0.05 * il * il]
    # queue de la clé : tache qui touche le haut de la zone
    queues = [t for t in taches if t['y'] <= 0.3 + 0.05 + 1 / il]
    if not queues:
        return False
    q = max(queues, key=lambda t: t['a'])
    cq = q['x'] + q['l'] / 2
    if q['y'] + q['h'] >= HUIT_BAS[0] and q['y'] + q['h'] <= HUIT_BAS[1] and q['l'] <= HUIT_L[1] + 0.6:
        return True  # « 8 » soudé à la queue
    for t in taches:
        if t is q:
            continue
        if (HUIT_HAUT[0] <= t['y'] <= HUIT_HAUT[1] and HUIT_H[0] <= t['h'] <= HUIT_H[1]
                and HUIT_L[0] <= t['l'] <= HUIT_L[1] and abs(t['x'] + t['l'] / 2 - cq) <= HUIT_CENTRE):
            return True
    return False


HUIT_HAUT = (0.8, 2.0)  # haut du « 8 » sous la ligne du bas, en interlignes
HUIT_H = (0.5, 1.6)
HUIT_L = (0.3, 1.3)
HUIT_BAS = (2.1, 3.0)  # bas d'une queue soudée au « 8 »
HUIT_CENTRE = 0.8


def _notes(p):
    return [n for n in p['notes'] if n.get('passage', 1) == 1]


def octavie(modele, encre, mesures=None):
    """Modèle (une page de homr) où les portées en clé de sol dont le « 8 » est vu sur l'image sont descendues d'une
    octave. mesures : numéros des mesures de la page (toutes par défaut). Renvoie (modèle, [indices descendus])."""
    mes = [m for m in modele['mesures'] if mesures is None or m['n'] in mesures]
    systemes = sorted({m.get('sys') for m in mes if m.get('sys') is not None})
    ns = max(1, len(systemes))
    lues = [j for j, p in enumerate(modele['portees'])
            if any(n['mesure'] in {m['n'] for m in mes} for n in p['notes'] + p.get('silences', []))]
    pi = portees(encre)
    if not lues or len(pi) != ns * len(lues):
        return modele, []
    np_ = len(lues)
    descendues = []
    nouvelles = list(modele['portees'])
    for k, j in enumerate(lues):
        p = modele['portees'][j]
        if p['cle'] != 'G' or not _notes(p):
            continue
        vus = [huit(encre, pi[s * np_ + k]) for s in range(ns)]
        if sum(vus) > VOTE * ns:
            nouvelles[j] = dict(p, cle='G8b', notes=[dict(n, pitch=n['pitch'] - 12) for n in p['notes']])
            descendues.append(j)
    return (dict(modele, portees=nouvelles) if descendues else modele), descendues
