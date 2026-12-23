"""Porte B du chantier 08 : mesures certifiées des vrais scans du réglage, contre leur partition connue.

La vérité (PDF numérique jumeau, ou projet corrigé à la main) n'a pas la mise en page du scan : les mesures des deux
partitions sont d'abord alignées par leur contenu (attaques et hauteurs, toutes portées confondues). La vérité a
souvent une portée par voix quand le scan en serre deux ou trois : une portée du scan est comparée à la réunion de voix
voisines qui lui ressemble le plus sur tout le système (jamais mesure par mesure). Les paroles se comparent par mesure
du système, toutes portées réunies : le scan ne les imprime souvent qu'une fois, la vérité les porte à chaque voix.

Usage : python -X utf8 essais/banc_verite_vrais.py [--seul=lucis,soleil] [--ecarts]   (cache seulement, aucun appel)
"""
import json
import os
import sys
from collections import Counter

import verite_scans as V
from banc_verite_methode import texte

os.chdir(V.DONNEES)
import banc_vrais_scans as B  # noqa: E402
from moteur import lecture, vectoriel  # noqa: E402

NOMS = ('lucis', 'soleil', 'nowell', 'montagne', 'jesus-croyons', 'boniface', 'anima')


# Systèmes du scan dont la vérité n'existe pas : le Sanctus et l'Anamnèse n'ont jamais été corrigés à la main (projets
# -p4 et -p5 sans corrige.musicxml). Vu dans les fichiers de vérité, pas d'après la lecture.
SANS_VERITE = {'boniface': {15, 16, 17, 18, 19}}


def local(f):
    """Chemin d'un fichier de données dans le dossier principal (B le cherche à côté de son propre code)."""
    f = V.Path(f)
    return V.DONNEES / f.relative_to(B.RACINE) if f.is_relative_to(B.RACINE) else f


def modeles_vrais(verite):
    """Partitions vraies d'un scan (plusieurs pour une messe découpée en parties)."""
    genre, x = verite
    if genre == 'pdf':
        return [vectoriel.lire_modele(str(local(x)))]
    if genre == 'projet':
        d = local(B.PROJETS / x)
        fs = [e / 'corrige.musicxml' for e in sorted(d.parent.glob(d.name + '-p*'), key=lambda e: int(e.name.rsplit('-p', 1)[1]))]
        return [lecture.lire_musicxml(f, 'corrigé', reprises=False) for f in fs + [d / 'corrige.musicxml'] if f.exists()]
    return []


def colonnes_vraies(modeles):
    """[{portée: mesure}] : une entrée par mesure, toutes les partitions vraies bout à bout."""
    out = []
    for i, m in enumerate(modeles):
        durees = {x['n']: V.F(x['duree']) for x in m['mesures']}
        pages = V.verite_page(m, [x['n'] for x in m['mesures'] if x.get('passage', 1) == 1]) \
            if all('sys' in x for x in m['mesures']) else V.verite_page(
                dict(m, mesures=[dict(x, sys=0) for x in m['mesures']]), [x['n'] for x in m['mesures']])
        for s in pages:
            for j in range(max(len(v) for v in s.values())):
                out.append({k: dict(v[j], n=f"{i + 1}.{v[j]['n']}", duree=durees[v[j]['n']]) for k, v in s.items()})
    return out


def recoupe(vraies, lues):
    """La même vérité, coupée aux barres du scan (Lucis : le PDF jumeau a d'autres barres, pour la même durée totale).
    Sans effet si les durées totales diffèrent."""
    bornes = [V.F(0)]
    for c in (c for s in lues for c in s):
        bornes.append(bornes[-1] + max((t for x in c for t in x['totaux']), default=V.F(0)))
    debuts = [V.F(0)]
    for c in vraies:
        debuts.append(debuts[-1] + c[min(c)]['duree'])
    if bornes[-1] != debuts[-1]:
        return vraies
    out = [{k: {'notes': set(), 'syl': set(), 'n': f'r{j + 1}', 'duree': b - a} for k in vraies[0]}
           for j, (a, b) in enumerate(zip(bornes, bornes[1:]))]
    for d0, c in zip(debuts, vraies):
        for k, m in c.items():
            for quoi in ('notes', 'syl'):
                for t, *reste in m[quoi]:
                    j = max(i for i, b in enumerate(bornes[:-1]) if b <= d0 + t)
                    out[j][k][quoi].add((d0 + t - bornes[j], *reste))
    return out


def _sac(mesures):
    return Counter((t, h % 12) for m in mesures for t, _, h in m['notes'])


def place_systemes(systemes, vraies, seuil=0.5):
    """Pour chaque système (liste de colonnes lues), le rang de sa première mesure dans la vérité, ou None.

    Le système est placé d'un bloc, puis toutes ses mesures sont jugées : une mesure mal lue compte comme fausse, elle
    ne peut pas être écartée parce qu'elle ressemble peu à la vérité. À ressemblance égale (refrain répété), le bloc
    retenu est le premier qui suit le système précédent."""
    b, out, suite = [_sac(c.values()) for c in vraies], [], 0
    for cols in systemes:
        a, notes = [_sac(c) for c in cols], []
        for r in range(len(b) - len(a) + 1):
            paires = list(zip(a, b[r:r + len(a)]))
            communes = sum(sum((x & y).values()) for x, y in paires)
            total = sum(sum(x.values()) + sum(y.values()) for x, y in paires)
            notes.append((2 * communes / max(1, total), r >= suite, -r))
        g, _, r = max(notes, key=lambda x: (round(x[0], 2), x[1], x[2]), default=(0, False, 0))
        out.append(-r if g >= seuil else None)
        if out[-1] is not None:
            suite = -r + len(a)
    return out


def reunions(vrai):
    """{(i, j): mesures}: chaque suite de voix voisines (i à j) d'un système vrai, réunies sur une portée."""
    ks, out = sorted(vrai), {}
    for a in range(len(ks)):
        for b in range(a, min(len(ks), a + 4)):
            vs = [vrai[k] for k in ks[a:b + 1]]
            out[ks[a], ks[b]] = [{'notes': set().union(*(v[j]['notes'] for v in vs)), 'n': vs[0][j]['n'],
                                  'duree': vs[0][j]['duree']}
                                 for j in range(len(vs[0]))]
    return out


def associe(lues, vrai):
    """{rang lu: ((i, j), octave)} : chaque portée lue et sa suite de voix, de haut en bas, sans voix partagée."""
    R, n = reunions(vrai), len(lues)
    ks = sorted(vrai)

    def score(a, b):
        o = V.octave_commune(b, a)
        x = [(V.decale(p['notes'], o), q['notes']) for p, q in zip(a, b)]
        return sum(2 * len(p & q) - len(p ^ q) for p, q in x), o
    S = [{c: score(a, b) for c, b in R.items()} for a in lues]
    vide = (0, {})
    T = [[vide] * (len(ks) + 1) for _ in range(n + 1)]
    for r in range(1, n + 1):
        for e in range(len(ks) + 1):
            choix = [T[r - 1][e]] + ([T[r][e - 1]] if e else [])
            for (i, j), (g, o) in S[r - 1].items():
                if e and j == ks[e - 1]:
                    g0, d = T[r - 1][ks.index(i)]
                    choix.append((g0 + g, {**d, r - 1: ((i, j), o)}))
            T[r][e] = max(choix, key=lambda c: c[0])
    return T[n][len(ks)][1]


def fond_liaisons(notes, liees):
    """Notes d'une mesure où une note liée à la suivante de même hauteur n'en fait qu'une."""
    out = set()
    for t, d, h in sorted(notes):
        avant = next((n for n in out if n[2] == h and n[0] + n[1] == t and (n[3], h) in liees), None)
        if avant:
            out.discard(avant)
            out.add((avant[0], avant[1] + d, h, t))
        else:
            out.add((t, d, h, t))
    return {n[:3] for n in out}


def memes_notes(x, y, o):
    """La mesure lue x dit-elle la même chose que la vraie y ? La vérité fond parfois les notes liées ; elle complète
    aussi une levée par du silence avant : le même décalage pour toutes les notes est alors admis."""
    vues = [V.decale(x['notes'], o), V.decale(fond_liaisons(x['notes'], x['liees']), o)]
    if y['notes'] in vues:
        return True
    total = max(x['totaux'], default=0)
    if y['notes'] and x['notes'] and total < y['duree']:
        k = min(t for t, _, _ in y['notes']) - min(t for t, _, _ in x['notes'])
        return any({(t + k, d, h) for t, d, h in v} == y['notes'] for v in vues)
    return False


def juge_vrai(lues, vrai):
    """(compteur, écarts) d'un système : lues [[mesure certifiée ou non]], vrai {voix: [mesure]}, mêmes mesures."""
    c, ecarts = Counter(), []
    lien, R = associe([[x['A'] for x in ms] for ms in lues], vrai), reunions(vrai)
    for r, ms in enumerate(lues):
        if r not in lien:
            c['portees_sans_verite'] += 1
            continue
        voix, o = lien[r]
        for x, y in zip(ms, R[voix]):
            c['mesures'] += 1
            if x['notes']:
                notes = V.decale(x['A']['notes'], o)
                c['notes_certifiees'] += 1
                juste = memes_notes(x['A'], y, o)
                c['notes_justes'] += juste
                if not juste:
                    ecarts.append((r, y['n'], 'notes', sorted(notes - y['notes']), sorted(y['notes'] - notes)))
    for j in range(max(map(len, lues))):
        xs = [ms[j] for ms in lues if j < len(ms)]
        lu = set().union(*(x['A']['syl'] for x in xs))
        vraies = set().union(*(v[j]['syl'] for v in vrai.values()))
        c['mesures_paroles'] += bool(vraies)
        if (lu or vraies) and len(xs) == len(lues) and all(x['paroles'] for x in xs):
            c['paroles_certifiees'] += 1
            c['paroles_justes'] += lu == vraies
            if lu != vraies:
                ecarts.append(('*', vrai[min(vrai)][j]['n'], 'paroles', sorted(lu - vraies), sorted(vraies - lu)))
    return c, ecarts


def un_scan(scan, verite, sans=()):
    """(compteur, écarts, infos) d'un scan : chaque système est jugé contre les mesures vraies alignées."""
    systemes, infos = [], {'pages': 0, 'sans_lecture': 0, 'sans_accord_portees': 0}
    for png in V.pages_scan(scan):
        ra, _ = V.lecture_a(png, True)
        rb, _ = V.lecture_b(png, True)
        infos['pages'] += 1
        if ra is None or rb is None:
            infos['sans_lecture'] += 1
            continue
        c = V.certifie(ra, rb)
        infos['sans_accord_portees'] += not c
        for si in sorted({x[0] for x in c}):
            systemes.append([(k, ms) for s, k, ms in c if s == si])
    lues = [[[ms[j]['A'] for _, ms in s if j < len(ms)] for j in range(max(len(ms) for _, ms in s))] for s in systemes]
    vraies = colonnes_vraies(modeles_vrais(verite))
    if vraies and len(vraies) < sum(map(len, lues)):
        vraies = recoupe(vraies, lues)
    places = place_systemes(lues, vraies)
    infos.update(systemes=len(systemes), sans_verite=[i for i, r in enumerate(places) if r is None])
    total, ecarts = Counter(), []
    for i, (s, r) in enumerate(zip(systemes, places)):
        total['portees_mesures_lues'] += sum(len(ms) for _, ms in s)
        total['portees_mesures_certifiees'] += sum(x['notes'] for _, ms in s for x in ms)
        if r is None or i in sans:
            continue
        for _, ms in s:
            for x in ms:
                total += compte_paroles(x)
        cols = vraies[r:r + len(lues[i])]
        cles = set.intersection(*map(set, cols))
        c, e = juge_vrai([ms for _, ms in s], {k: [x[k] for x in cols] for k in cles})
        total += c
        ecarts += [(f'{i}/{x[0]}', *x[1:]) for x in e]
    return total, ecarts, infos


def compte_paroles(x):
    """Part certifiée par portée : une mesure compte si l'une des deux lectures y voit des paroles."""
    vues = bool(x['A']['syl'] or (x['B'] and x['B']['syl']))
    return Counter(portees_paroles=vues, portees_paroles_certifiees=vues and x['paroles'])


def anima(scan, verite):
    """Paroles d'un scan du réglage (vérité écrite à la main) : par voix et par mesure, la suite des syllabes et le rang de
    leur attaque, contre la lecture certifiée. L'attaque liée à la mesure d'avant ne compte pas (comme la vérité)."""
    d = json.loads(local(verite).read_text(encoding='utf-8'))
    total, ecarts = Counter(), []
    for np, png in enumerate(V.pages_scan(scan), 1):
        c = V.certifie(V.lecture_a(png, True)[0], V.lecture_b(png, True)[0])
        for si in sorted({x[0] for x in c}):
            premiere, derniere = d['systemes'][f'p{np}s{si + 1}']
            portees = [ms for s, _, ms in c if s == si]
            chantees = [ms for ms in portees if any(x['A']['syl'] for x in ms)]
            voix = [v for v in d['voix'] if any(str(n) in d['voix'][v] for n in range(premiere, derniere + 1))]
            if len(chantees) != len(voix):
                ecarts.append((si, premiere, 'portées', len(chantees), len(voix)))
            for v, ms in zip(voix, chantees):
                ms = ms[-(derniere - premiere + 1):]  # la mesure 1, silencieuse, n'est pas dans la vérité
                tenues = set()
                for n, x in zip(range(premiere, derniere + 1), ms):
                    a = x['A']
                    fin = max(a['totaux'], default=0)
                    attaques = sorted({t for t, _, h in a['notes'] if not (t == 0 and h in tenues)
                                       and not any(t1 + d1 == t and h1 == h and (t1, h) in a['liees']
                                                   for t1, d1, h1 in a['notes'])})
                    tenues = {h for t, d1, h in a['notes'] if t + d1 == fin and (t, h) in a['liees']}
                    vrai = {(i, V.norme(m)) for c in d['voix'][v].get(str(n), []) for i, m in enumerate(c.split())
                            if m != '_'}
                    lu = {(attaques.index(t) if t in attaques else -1, s) for t, s in a['syl']}
                    total['mesures_paroles'] += bool(vrai)
                    total += compte_paroles(x)
                    if x['paroles'] and (lu or vrai):
                        total['paroles_certifiees'] += 1
                        total['paroles_justes'] += lu == vrai
                        if lu != vrai:
                            ecarts.append((v, n, 'paroles', sorted(lu - vrai), sorted(vrai - lu)))
    return total, ecarts


def resume(c):
    def part(a, b):
        return f'{c[a]}/{c[b]}' + (f' = {100 * c[a] / c[b]:.1f} %' if c[b] else '')
    return (f"notes : certifiées {part('notes_certifiees', 'mesures')}, justes {part('notes_justes', 'notes_certifiees')}"
            f" | paroles : certifiées par portée {part('portees_paroles_certifiees', 'portees_paroles')}, "
            f"mesures de système jugées {c['paroles_certifiees']}, justes {part('paroles_justes', 'paroles_certifiees')}")


if __name__ == '__main__':
    opt = dict(a.lstrip('-').split('=', 1) for a in sys.argv[1:] if '=' in a)
    noms = opt['seul'].split(',') if 'seul' in opt else NOMS
    somme = Counter()
    for nom, scan, verite, jeu in B.tous_scans():
        if nom not in noms:
            continue
        assert jeu == 'reglage', 'porte B : réglage seulement'
        if verite[0] == 'notes':  # anima : vérité des paroles seulement
            (c, ecarts), infos = anima(local(scan), verite[1]), {}
        else:
            c, ecarts, infos = un_scan(local(scan), verite, SANS_VERITE.get(nom, ()))
        somme += c
        print(f'{nom:14s} {json.dumps(infos)}\n              ', resume(c), flush=True)
        if '--ecarts' in sys.argv:
            for e in ecarts:
                print('      ', texte(e)[:230])
    print('TOTAL', resume(somme))
