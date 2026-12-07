"""Paroles des scans : remise en ordre de ce qu'Audiveris a lu (couplets, lignes parasites).

Audiveris numérote les lignes de paroles d'une portée de façon instable : un texte isolé entre la portée et les
paroles (nuance, doigté, bout de mot) prend le numéro 1 et décale les couplets, et un numéro reste parfois d'un
système à l'autre. On renumérote donc, système par système et portée par portée, les lignes d'après leur hauteur
(default-y des syllabes) : la plus proche de la portée est le couplet 1.
"""
from collections import defaultdict
from statistics import median


def _systemes(part):
    """Mesures d'une partie groupées par système (nouveau système ou nouvelle page)."""
    out = []
    for m in part.findall('measure'):
        if not out or m.find('print[@new-system="yes"]') is not None or m.find('print[@new-page="yes"]') is not None:
            out.append([])
        out[-1].append(m)
    return out


def _lignes(mesures):
    """(portée, numéro) -> liste des éléments <lyric> de ce système."""
    lignes = defaultdict(list)
    for m in mesures:
        for n in m.findall('note'):
            st = n.findtext('staff') or '1'
            for ly in n.findall('lyric'):
                lignes[(st, ly.get('number') or '1')].append(ly)
    return lignes


def _y(ly):
    try:
        return float(ly.get('default-y'))
    except (TypeError, ValueError):
        return None


MAX_PARASITE = 4  # syllabes au plus d'une ligne parasite
PART_PARASITE = 0.25  # et moins que cette part de la ligne la plus fournie du système


def parasite(syllabes, plus_longue):
    """Ligne de quelques « syllabes » seulement, bien moins fournie que la ligne principale du système : texte
    isolé pris pour des paroles (nuance, chiffre, bout de mot)."""
    return len(syllabes) <= MAX_PARASITE and len(syllabes) < PART_PARASITE * plus_longue


def renumerote_couplets(root, retire_parasites=True):
    """Couplets renumérotés de haut en bas, système par système et portée par portée. Renvoie le nombre de
    syllabes changées (renumérotées ou retirées)."""
    changes = 0
    for part in root.findall('part'):
        for mesures in _systemes(part):
            lignes = _lignes(mesures)
            par_portee = defaultdict(list)
            for (st, num), lys in lignes.items():
                ys = [y for y in map(_y, lys) if y is not None]
                par_portee[st].append((median(ys) if ys else None, int(num) if num.isdigit() else 1, lys))
            for st, ls in par_portee.items():
                plus_longue = max(len(lys) for _, _, lys in ls)
                garde = []
                for y, num, lys in ls:
                    if retire_parasites and len(ls) > 1 and parasite(lys, plus_longue):
                        for ly in lys:
                            _retire(mesures, ly)
                        changes += len(lys)
                    else:
                        garde.append((y, num, lys))
                # sans hauteur connue (paroles posées par paroles_depuis_textes), on garde l'ordre des numéros
                garde.sort(key=lambda x: (-x[0] if x[0] is not None else float('inf'), x[1]))
                for rang, (_, num, lys) in enumerate(garde, 1):
                    if rang != num:
                        for ly in lys:
                            ly.set('number', str(rang))
                        changes += len(lys)
    return changes


def _retire(mesures, ly):
    for m in mesures:
        for n in m.findall('note'):
            if ly in list(n):
                n.remove(ly)
                return
