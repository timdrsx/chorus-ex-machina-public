"""Justesse réelle d'une lecture : comparaison de deux modèles indépendante du remplissage des mesures et de la façon
d'écrire une tenue (une note longue ou plusieurs notes liées). On compare ce qui sonne à chaque instant."""
from fractions import Fraction as F

GRILLE = 12  # cases par noire : couvre triolets et doubles croches


def sons(m):
    """Ensemble des (case de temps, hauteur) qui sonnent, premier passage des reprises."""
    out = set()
    for p in m['portees']:
        for n in p['notes']:
            if n.get('passage', 1) != 1:
                continue
            a, b = F(n['t']) * GRILLE, (F(n['t']) + F(n['dur'])) * GRILLE
            out.update((c, n['pitch']) for c in range(round(a), round(b)))
    return out


def attaques(m):
    return {(F(n['t']), n['pitch']) for p in m['portees'] for n in p['notes'] if n.get('passage', 1) == 1}


def compare(ref, lu):
    """(part du son commun, part des attaques de la référence retrouvées, attaques réf., attaques lues). Une attaque
    en plus n'est pas comptée : une note liée écrite en deux en donne une."""
    sa, sb = sons(ref), sons(lu)
    aa, ab = attaques(ref), attaques(lu)
    return len(sa & sb) / max(1, len(sa | sb)), len(aa & ab) / max(1, len(aa)), len(aa), len(ab)
