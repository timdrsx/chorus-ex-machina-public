"""Vérité d'une portée écrite au format des jetons de homr (fichiers .tokens de son entraînement).

Une ligne par instant ; les symboles simultanés (accord, deux voix) sont séparés par « & ». Chaque symbole a six
champs : rythme, hauteur, altération, articulation, liaison, position. Conventions reprises de homr (dépôt
liebharc/homr, modèle 465, `training/omr_datasets/convert_lieder.py` et `training/transformer/training_vocabulary.py`) :
- début de portée : clé, armure (même sans altération), chiffrage seulement s'il est imprimé ;
- hauteur écrite, sauf sous une clé octaviée (sol avec un 8, des ténors) : homr n'a pas ce jeton et lit alors
  toute la portée une octave trop haut ; on lui apprend la hauteur réelle (le 8 est sur l'image), la clé restant
  écrite clef_G2 ;
  (JETONS_HAUTEUR=ecrite : hauteur écrite partout, la convention de homr, que l'arbitre corrige ensuite) ;
- altération = altération réelle de la note (dièse ou bémol de l'armure compris), jamais de bécarre ;
- position « upper » pour la voix principale (hampes en haut), « upper2 » pour la seconde voix ; deux portées lues
  ensemble (accolade) : « lower » / « lower2 » pour celle du bas ;
- durées à la manière de Humdrum : 4 = noire, 8 = croche, « 4. » = noire pointée, 12 = croche de triolet ;
- silence d'une mesure entière : durée de la mesure (rest_2. en 3/4) ;
- barre de mesure à la fin de chaque mesure.
Les liaisons ne sont pas connues de la lecture vectorielle : champ vide (« _ »), à ne pas apprendre (voir
entrainement/affine.py, qui masque cette branche pour nos données).
"""
import itertools
import os
from fractions import Fraction as F

HAUTEUR_REELLE = os.environ.get('JETONS_HAUTEUR', 'reelle') != 'ecrite'

NONOTE, VIDE = '.', '_'
NOMS = 'CDEFGAB'
MESURE_ENTIERE = [(F(4), 'rest_1'), (F(3), 'rest_2.'), (F(2), 'rest_2'), (F(3, 2), 'rest_4.'), (F(1), 'rest_4'),
                  (F(3, 4), 'rest_8.'), (F(1, 2), 'rest_8')]
DENOMINATEURS = (1, 2, 3, 4, 6, 8, 12, 16, 32, 48)
CLES = {('G', 2): 'clef_G2', ('G', 1): 'clef_G1', ('F', 4): 'clef_F4', ('F', 3): 'clef_F3', ('F', 5): 'clef_F5',
        ('C', 1): 'clef_C1', ('C', 2): 'clef_C2', ('C', 3): 'clef_C3', ('C', 4): 'clef_C4', ('C', 5): 'clef_C5'}
# ancre de chaque clé (note de la ligne du milieu), pour compter les lignes supplémentaires comme homr
ANCRES = {'clef_G1': 'D5', 'clef_G2': 'B4', 'clef_F3': 'F3', 'clef_F4': 'D3', 'clef_F5': 'B2', 'clef_C1': 'G4',
          'clef_C2': 'E4', 'clef_C3': 'C4', 'clef_C4': 'A3', 'clef_C5': 'F3'}
MAX_LIGNES_SUPP = 5
MAX_JETONS = 606


def _rythmes():
    r = ['PAD', 'BOS', 'EOS', 'chord', 'barline', 'doublebarline', 'bolddoublebarline', 'repeatStart', 'repeatEnd',
         'repeatEndStart', 'voltaStart', 'voltaStop', 'voltaDiscontinue']
    r += [f'clef_F{c}' for c in range(3, 6)] + [f'clef_C{c}' for c in range(1, 6)] + [f'clef_G{c}' for c in range(1, 3)]
    r += ['clef_TAB5'] + [f'keySignature_{c}' for c in range(-7, 8)] + [f'timeSignature/{c}' for c in DENOMINATEURS]
    r += [f'rest_{c}m' for c in range(2, 11)]
    kern = [f'{d}{g}{p}' for d, g, p in itertools.product([0, 1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 32, 64, 128],
                                                          ['', 'G'], ['', '.', '..'])]
    irr = [7, 11, 13, 18, 20, 21, 22, 24, 26, 28, 30, 34, 36, 40, 48, 56, 96]
    r += [f'note_{d}' for d in kern] + [f'note_{d}' for d in irr] + [f'rest_{d}' for d in kern] + [f'rest_{d}' for d in irr]
    return {t: i for i, t in enumerate(r)}


RYTHMES = _rythmes()
HAUTEURS = {t: i for i, t in enumerate([NONOTE, VIDE] + list(reversed(
    [f'{n}{o}' for o, n in itertools.product(range(10), NOMS)])))}


class Inexprimable(ValueError):
    """Portée que le vocabulaire de homr ne sait pas écrire (durée, clé) : on ne s'en sert pas."""


def kern(dur):
    """Durée en noires -> durée de Humdrum (« 4 », « 8. », « 12 »...)."""
    dur = F(dur)
    for points, facteur in ((0, F(1)), (1, F(3, 2)), (2, F(7, 4))):
        base = dur / facteur
        if base == 8:
            k = '0'
        elif base > 0 and (F(4) / base).denominator == 1:
            k = str(F(4) / base)
        else:
            continue
        txt = k + '.' * points
        if f'note_{txt}' in RYTHMES:
            return txt
    raise Inexprimable(f'durée {dur}')


def symbole(rythme, hauteur=NONOTE, alt=NONOTE, artic=NONOTE, liaison=NONOTE, position=NONOTE):
    return (rythme, hauteur, alt, artic, liaison, position)


def _ordre(s):
    bas = 10000000 if s[5].startswith('lower') else 0
    if 'note' in s[0]:
        return HAUTEURS[s[1]] * len(RYTHMES) + RYTHMES[s[0]] + bas
    if 'rest' in s[0]:
        return 100000 + RYTHMES[s[0]] + bas
    return 1000000 + bas


def _accord(syms):
    """Une ligne : symboles triés comme homr, articulations regroupées sur le premier."""
    syms = sorted(syms, key=lambda s: (_ordre(s), s[5].endswith('2')))  # voix principale d'abord, comme homr
    for bas in (False, True):  # portée du haut, puis celle du bas d'une accolade (homr : _chord_to_str)
        rangs = [i for i, s in enumerate(syms) if s[5].startswith('lower') == bas]
        artics = sorted({a for i in rangs if syms[i][3] not in (NONOTE, VIDE) for a in syms[i][3].split('_')})
        if artics:
            for i in rangs:
                s = syms[i]
                syms[i] = (s[0], s[1], s[2], '_'.join(artics) if i == rangs[0] else VIDE if s[3] != NONOTE else s[3],
                           s[4], s[5])
    return '&'.join(' '.join(s) for s in syms)


def _nom(dia):
    o, s = divmod(dia, 7)
    return f'{NOMS[s]}{o}'


def _alteration(dia, midi):
    o, s = divmod(dia, 7)
    alt = midi - (12 * (o + 1) + [0, 2, 4, 5, 7, 9, 11][s])
    return {0: VIDE, 1: '#', 2: '##', -1: 'b', -2: 'bb'}[alt]


def _lignes_supp(nom_cle, dia):
    ancre = ANCRES[nom_cle]
    a = int(ancre[1]) * 7 + NOMS.index(ancre[0])
    return max(0, (abs(dia - a) - 4 + 1) // 2)


def _deux_voix(m):
    """Deux voix qui chantent en même temps ; une seule voix dont les hampes changent de sens (la lecture
    vectorielle la numérote alors 1 ou 2 selon la hampe) n'en fait qu'une."""
    iv = {}
    for e in m['notes'] + m['silences']:
        iv.setdefault(e['voix'], set()).add((e['on'], e['on'] + e['dur']))
    if len(iv) < 2:
        return False
    a, b = list(iv.values())[:2]
    return any(s1 < e2 and s2 < e1 for s1, e1 in a for s2, e2 in b)


def _cle(cle, armure):
    signe, ligne, octave = cle
    nom_cle = CLES.get((signe, ligne))
    if nom_cle is None:
        raise Inexprimable(f'clé {signe}{ligne}')
    if not -7 <= armure <= 7:
        raise Inexprimable(f'armure {armure}')
    return nom_cle, octave


def _instants(m, nom_cle, octave, positions):
    """Symboles d'une mesure d'une portée par instant ; positions = (voix principale, seconde voix)."""
    voix = {n['voix'] for n in m['notes']} | {s['voix'] for s in m['silences']}
    principale = None
    if _deux_voix(m):
        # voix principale : hampes en haut (homr, _find_main_voices)
        score = {v: sum(1 if n['_up'] else -1 for n in m['notes'] if n['voix'] == v and n['_up'] is not None)
                 for v in voix}
        principale = max(sorted(voix), key=lambda v: score[v])
    instants = {}
    for n in m['notes']:
        dia = n['_dia'] - 7 * octave  # hauteur écrite
        if _lignes_supp(nom_cle, dia) > MAX_LIGNES_SUPP:
            raise Inexprimable('trop de lignes supplémentaires')
        if HAUTEUR_REELLE:
            dia = n['_dia']  # hauteur réelle (diffère de l'écrite sous une clé octaviée)
        pos = positions[0] if principale is None or n['voix'] == principale else positions[1]
        instants.setdefault(n['on'], []).append(symbole(
            f"note_{kern(n['dur'])}", _nom(dia), _alteration(n['_dia'], n['pitch']),
            'fermata' if n.get('po') else VIDE, VIDE, pos))
    for s in m['silences']:
        pos = positions[0] if principale is None or s['voix'] == principale else positions[1]
        if s.get('_pause'):
            ry = next((r for d, r in MESURE_ENTIERE if d == m['duree']), 'rest_1')
        else:
            ry = f"rest_{kern(s['dur'])}"
        instants.setdefault(s['on'], []).append(symbole(ry, VIDE, VIDE, 'fermata' if s.get('po') else VIDE,
                                                        VIDE, pos))
    return instants


def _chiffrage(m):
    den = m['chiffrage'][1]
    if den not in DENOMINATEURS:
        raise Inexprimable(f'chiffrage {m["chiffrage"]}')
    return symbole(f'timeSignature/{den}')


def _ecrit(debut, portees, armure):
    """Lignes de jetons : clés, armure, puis mesure par mesure (chiffrage imprimé, instants, barre).
    portees : [(nom_cle, octave, mesures, positions)] ; une portée simple, ou les deux d'une accolade."""
    lignes = [_accord(debut), _accord([symbole(f'keySignature_{armure}')])]
    nb = len(debut) + 1
    for mes in zip(*(p[2] for p in portees)):
        if mes[0]['chiffrage']:
            lignes.append(_accord([_chiffrage(mes[0])]))
            nb += 1
        instants = {}
        for (nom_cle, octave, _m, positions), m in zip(portees, mes):
            for t, syms in _instants(m, nom_cle, octave, positions).items():
                instants.setdefault(t, []).extend(syms)
        for t in sorted(instants):
            lignes.append(_accord(instants[t]))
            nb += len(instants[t])
        lignes.append(_accord([symbole('barline')]))
        nb += 1
    if nb > MAX_JETONS:
        raise Inexprimable('trop de jetons')
    return lignes


def portee(cle, armure, mesures):
    """Lignes de jetons d'une portée d'un système.

    cle : (signe, ligne, octave) ; armure : nombre de dièses (négatif : bémols) ; mesures : liste de
    {'duree', 'chiffrage': (num, den) imprimé au début de la mesure ou None, 'notes': [...], 'silences': [...]},
    notes {on, dur, pitch, _dia, voix, _up, po}, silences {on, dur, voix, _pause, po} (temps depuis le début de la
    mesure, en noires). Lève Inexprimable si la portée sort du vocabulaire."""
    nom_cle, octave = _cle(cle, armure)
    return _ecrit([symbole(nom_cle, VIDE, VIDE, VIDE, VIDE, 'upper')], [(nom_cle, octave, mesures, ('upper', 'upper2'))],
                  armure)


def accolade(cles, armures, mesures):
    """Lignes de jetons de deux portées lues ensemble, comme homr lit une accolade (grand staff) : portée du haut
    en « upper »/« upper2 », celle du bas en « lower »/« lower2 », symboles du même instant dans la même ligne,
    une seule armure et un seul chiffrage (training/omr_datasets/staff_merging.py de homr)."""
    if armures[0] != armures[1]:
        raise Inexprimable('armures différentes')
    (h, oh), (b, ob) = _cle(cles[0], armures[0]), _cle(cles[1], armures[1])
    debut = [symbole(h, VIDE, VIDE, VIDE, VIDE, 'upper'), symbole(b, VIDE, VIDE, VIDE, VIDE, 'lower')]
    return _ecrit(debut, [(h, oh, mesures[0], ('upper', 'upper2')), (b, ob, mesures[1], ('lower', 'lower2'))],
                  armures[0])


def relit(lignes):
    """Lignes de jetons -> [(rythme, hauteur, altération, position)] des notes et silences, pour vérifier."""
    out = []
    for li in lignes:
        for e in li.split('&'):
            r, h, a, _ar, _l, p = e.split()
            if r.startswith(('note', 'rest')):
                out.append((r, h, a, p))
    return out
