"""Paroles d'un scan du réglage note par note, contre une vérité écrite à la main (chantier M).

Sépare ce qui revient à la lecture et au placement des paroles de ce qui revient aux pupitres (chantier J) et aux
mesures qui débordent (chantier K) :
- les pupitres sont « corrigés à la main » : dans chaque système, chaque voix de la vérité est appariée à la partie
  du MusicXML dont les paroles lui ressemblent le plus (une partie par voix) ;
- les mesures qui débordent ne comptent pas : une syllabe est repérée par sa mesure et son rang d'attaque dans la
  mesure, pas par son instant.

Chaque syllabe de la vérité (tous couplets) tombe dans une catégorie :
- juste : même texte, même mesure, même attaque, même couplet ;
- mal posée (iii) : texte juste, autre attaque, alors que la mesure a autant d'attaques lues que de vraies ;
- notes : texte juste, autre attaque, dans une mesure dont les notes sont mal lues (autre nombre d'attaques) ;
- recollée (ii) : lue collée à sa voisine (« teris » pour « te-ris ») ;
- texte faux (ii) : lue avec d'autres lettres (« ho » pour « bo ») ;
- non lue (i) : rien en face.

Usage : python -X utf8 essais/banc_notes_paroles.py fichier.musicxml [vérité.json] [--detail]
        (lu.musicxml = après la relecture des paroles, fusion.musicxml = après l'arbitre)
"""
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import eval_paroles as E  # noqa: E402

VERITE = ICI.parent / 'livraisons' / 'M' / 'verite' / 'notes.json'
CATS = ['juste', 'mal posée', 'notes', 'recollée', 'texte faux', 'non lue']


def attaques(root):
    """{partie: {mesure: [ {couplet: texte} par attaque ]}}."""
    out = {}
    for part in root.findall('part'):
        ms = {}
        for m in part.findall('measure'):
            att = []
            for n in m.findall('note'):
                if n.find('rest') is not None or n.find('chord') is not None or n.find('grace') is not None:
                    continue
                ties = {t.get('type') for t in n.findall('tie')}
                if 'stop' in ties and 'start' not in ties:
                    continue
                att.append({int(ly.get('number') or 1): E.norme(ly.findtext('text'))
                            for ly in n.findall('lyric') if E.norme(ly.findtext('text'))})
            ms[int(m.get('number'))] = att
        out[part.get('id')] = ms
    return out


def suite(lu, part, mesures, v):
    """Syllabes lues du couplet v d'une partie sur des mesures : [(mesure, rang, texte)]."""
    return [(m, k, s[v]) for m in mesures for k, s in enumerate(lu[part].get(m, [])) if v in s]


def vraie(ms, mesures, v):
    return [(m, k, E.norme(t)) for m in mesures if str(m) in ms and v - 1 < len(ms[str(m)])
            for k, t in enumerate(ms[str(m)][v - 1].split()) if t != '_']


def compte(vrai, lus, n_vrai, n_lu):
    """Catégories des syllabes vraies ; n_vrai, n_lu : {mesure: nombre d'attaques}."""
    _, paires = E.aligne_suites([t for _, _, t in vrai], [t for _, _, t in lus])
    cat = [None] * len(vrai)
    for i, j in paires:
        (m, k, _), (m2, k2, _) = vrai[i], lus[j]
        cat[i] = ('juste' if (m, k) == (m2, k2) else 'mal posée' if m == m2 and n_vrai.get(m) == n_lu.get(m)
                  else 'notes')
    # trous entre deux paires : syllabes vraies sans partenaire face aux syllabes lues sans partenaire
    bornes = [(-1, -1)] + paires + [(len(vrai), len(lus))]
    for (i0, j0), (i1, j1) in zip(bornes, bornes[1:]):
        T = list(range(i0 + 1, i1))
        R = [lus[j][2] for j in range(j0 + 1, j1)]
        for r in R:
            for a in range(len(T) - 1):
                if cat[T[a]] is None and cat[T[a + 1]] is None and vrai[T[a]][2] + vrai[T[a + 1]][2] == r:
                    cat[T[a]] = cat[T[a + 1]] = 'recollée'
                    break
        reste = [i for i in T if cat[i] is None]
        n_faux = max(0, len(R) - sum(1 for i in T if cat[i] == 'recollée') // 2)
        for i in reste:
            cat[i] = 'texte faux' if n_faux > 0 else 'non lue'
            n_faux -= 1
    return cat


def mesure(fichier, verite=VERITE, detail=False):
    V = json.loads(Path(verite).read_text(encoding='utf-8'))
    lu = attaques(ET.parse(fichier).getroot())
    tot = {c: 0 for c in CATS}
    par_voix = {}
    lignes = []
    for nom_sys, (a, b) in V['systemes'].items():
        mesures = list(range(a, b + 1))
        voix = [x for x, ms in V['voix'].items() if any(str(m) in ms for m in mesures)]
        # appariement voix -> partie (pupitres corrigés à la main), meilleures paires d'abord
        scores = []
        for x in voix:
            ms = V['voix'][x]
            nc = max(len(ms[str(m)]) for m in mesures if str(m) in ms)
            for p in lu:
                s = sum(len(E.aligne_suites([t for *_, t in vraie(ms, mesures, v)],
                                            [t for *_, t in suite(lu, p, mesures, v)])[1]) for v in range(1, nc + 1))
                scores.append((s, x, p))
        pris_x, pris_p, choix = set(), set(), {}
        for s, x, p in sorted(scores, key=lambda t: -t[0]):
            if x not in pris_x and p not in pris_p and s > 0:
                choix[x] = p
                pris_x.add(x)
                pris_p.add(p)
        for x in voix:
            ms = V['voix'][x]
            p = choix.get(x)
            nc = max(len(ms[str(m)]) for m in mesures if str(m) in ms)
            n_vrai = {m: len(ms[str(m)][0].split()) for m in mesures if str(m) in ms}
            n_lu = {m: len(lu[p].get(m, [])) for m in mesures} if p else {}
            for v in range(1, nc + 1):
                vr = vraie(ms, mesures, v)
                ls = suite(lu, p, mesures, v) if p else []
                cat = compte(vr, ls, n_vrai, n_lu)
                for c in cat:
                    tot[c] += 1
                    par_voix.setdefault(x, {k: 0 for k in CATS})[c] += 1
                lignes.append((nom_sys, x, p, v, vr, ls, cat, n_vrai, n_lu))
    n = sum(tot.values())
    print(f'{fichier}')
    print(f"  {tot['juste']} / {n} = {tot['juste'] / max(1, n):.1%} syllabes justes (bonne note, bon couplet)")
    print('  ' + ', '.join(f'{c} {tot[c]}' for c in CATS[1:]))
    for x, d in par_voix.items():
        print(f'  {x:4s}: ' + ', '.join(f'{c} {d[c]}' for c in CATS if d[c]))
    if detail:
        for nom_sys, x, p, v, vr, ls, cat, n_vrai, n_lu in lignes:
            att = ' '.join(f'{m}:{n_vrai.get(m)}/{n_lu.get(m, 0)}' for m in sorted(n_vrai))
            print(f'\n{nom_sys} {x} -> {p} couplet {v}   attaques vraies/lues {att}')
            print('  vrai : ' + ' '.join(f'{t}{"" if c == "juste" else "[" + c[:4] + "]"}' for (_, _, t), c in zip(vr, cat)))
            print('  lu   : ' + ' '.join(f'{m}.{k}:{t}' for m, k, t in ls))
    return tot


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    mesure(args[0], args[1] if len(args) > 1 else VERITE, '--detail' in sys.argv)
