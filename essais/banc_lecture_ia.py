"""Banc de la lecture de page entière par Claude (chantier S) sur les faux scans à vérité connue.

Pour chaque page de l'échantillon : (a) la lecture de Claude seule, (b) le moteur actuel (arbitre Audiveris +
homr, paroles d'Audiveris avec les variantes de référence d'eval_paroles), (c) des combinaisons (Claude comme
lecteur de plus dans l'arbitre ; paroles de Claude reportées sur les notes de l'arbitre). Notes comptées comme
eval_arbitre.py (justes en hauteur, en hauteur et durée, moins les notes en trop), paroles comme eval_paroles.py
(syllabe juste sur la bonne note), structure : nombre de mesures, chiffrages, noms de pupitres.

Usage : python -X utf8 essais/banc_lecture_ia.py [reglage|controle] [--pages=12] [--modele=opus] [--decoupe=bandes]
         [--effort=high] [--seulement=0,6] [--corrige] [--mixte] [--cache-seul]
  --corrige : Claude reçoit aussi la lecture du moteur et la corrige (variante c).
  --mixte : avec --corrige, ajoute la lecture mixte du chantier U (notes du moteur hors des mesures douteuses,
    paroles et structure de Claude), pour chaque critère de doute ; la lecture du moteur est donnée à Claude sans
    les tirets des mots coupés, comme pendant les mesures de S (réponses en cache).
  --cache-seul : aucun appel neuf à Claude (pages sans réponse en cache sautées).
  L'échantillon est fixe : la première page d'un chant sur `pas` (chants 0, pas, 2 pas... du banc).
  --seulement : indices de chants de l'échantillon à faire (les autres sont sautés).
  Résultats : livraisons/S/banc_<jeu>_<modele>_<decoupe>.json
"""
import json
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
import eval_paroles as E  # noqa: E402
from eval_arbitre import complet, rythme, utile  # noqa: E402
from moteur import arbitre, lecture, lecture_ia, vectoriel  # noqa: E402

VARIANTES = ('couplets+parasites', 'rattache', 'place-ctc-bandes', 'connu-latin')
SORTIE = ICI.parent / 'livraisons' / 'S'


def echantillon(R, n):
    pas = max(1, len(R) // n)
    return [(i, R[i], R[i]['pages'][0]) for i in range(0, len(R), pas) if R[i]['pages']][:n]


def pupitre(nom):
    """Pupitre d'un nom de portée : S, A, T, B, leurs mélanges (« SA »), P (piano/orgue) ou ? ."""
    t = ''.join(c for c in unicodedata.normalize('NFD', nom or '').lower() if c.isalpha() or c == ' ')
    if any(x in t for x in ('piano', 'orgue', 'organ', 'acc', 'clav', 'harm', 'main')):
        return 'P'
    out = ''
    for lettre, mots in (('S', ('sop', 'sup', 'dessus', 'cant')), ('A', ('alt', 'cont', 'mezzo')),
                         ('T', ('ten', 'tén')), ('B', ('bas', 'bar', 'bass'))):
        if any(m in t for m in mots):
            out += lettre
    if not out:  # sigles : « S A », « T. B. »
        mots = t.split()
        out = ''.join(m.upper() for m in mots if m in ('s', 'a', 't', 'b'))
    return out or '?'


def structure(ref, mesures, M, cp):
    """Mesures lues (contre la vérité), chiffrages justes, pupitres justes des portées associées."""
    vrai = [m for m in ref['mesures'] if m['n'] in mesures and m.get('passage', 1) == 1]
    lu = [m for m in M['mesures'] if m.get('passage', 1) == 1]
    ts_ok = sum(1 for a, b in zip(vrai, lu) if list(a.get('ts') or [4, 4]) == list(b.get('ts') or [4, 4]))
    noms = [(pupitre(ref['portees'][x['portee']]['nom']),
             pupitre(M['portees'][x['lue']]['nom']) if x['lue'] is not None else None) for x in cp]
    return {'mesures_vraies': len(vrai), 'mesures_lues': len(lu), 'chiffrages_justes': ts_ok,
            'portees': len(noms), 'pupitres_justes': sum(1 for a, b in noms if a == b and a != '?'),
            'pupitres_connus': sum(1 for a, _ in noms if a != '?'), 'noms': noms}


def notes(cp):
    return {'hauteur': utile(cp), 'rythme': rythme(cp), 'complet': complet(cp)}


def report_paroles(M, ia):
    """Paroles de la lecture de Claude reportées sur les notes de M (portée associée par les hauteurs, notes
    appariées par l'alignement des hauteurs) ; les paroles d'origine de M sont effacées sur ces portées."""
    import copy
    M = copy.deepcopy(M)
    lues = [E._triees(p) for p in M['portees']]
    sources = [E._triees(p) for p in ia['portees']]
    couples = []
    for j, a in enumerate(lues):
        for k, b in enumerate(sources):
            if a and b and any(n.get('paroles') for n in b):
                al = arbitre.aligne([n['pitch'] for n in a], [n['pitch'] for n in b])
                couples.append((sum(x is not None for x in al), j, k, al))
    pris_j, pris_k = set(), set()
    for ok, j, k, al in sorted(couples, key=lambda c: -c[0]):
        if j in pris_j or k in pris_k or ok < 0.5 * len(lues[j]):
            continue
        pris_j.add(j)
        pris_k.add(k)
        for n, x in zip(lues[j], al):
            n['paroles'] = dict(sources[k][x]['paroles']) if x is not None and sources[k][x].get('paroles') else {}
    return M


def page(i, r, p, ref, modele, decoupe, effort, corrige=False, mixte=False):
    mesures = set(p['mesures'])
    png = Path(p['lecteurs']['homr']['xml']).parent.parent / 'scan.png'
    lus = {k: lecture.lire_musicxml(Path(p['lecteurs'][k]['xml']), 'omr', reprises=False)
           for k in ('audiveris', 'homr') if 'xml' in p['lecteurs'].get(k, {})}
    out = {'i': i, 'f': r['f'], 'page': p['page'], 'dpi': p['dpi'], 'notes': p['notes']}
    # lecture du moteur telle que l'appli la garde (arbitre, paroles d'Audiveris avec les variantes de référence)
    lusv = dict(lus)
    lusv['audiveris'] = lecture.lire_musicxml(E.xml_variante(p, VARIANTES), 'omr', reprises=False)
    mv = E.retenu(lusv)
    rep, compte = lecture_ia.lit_page(png, modele=modele, decoupe=decoupe, effort=effort,
                                      lecture=mv if corrige else None, tirets=not mixte)
    out['compte'] = compte
    if rep is None:
        out['echec'] = True
        return out
    xml = SORTIE / 'xml' / f"{i:03d}_p{p['page']}_{modele}_{decoupe}{'_corrige' if corrige else ''}.musicxml"
    out['conversion'] = lecture_ia.ecrit_musicxml(rep, xml, reelles=corrige)
    ia = lecture.lire_musicxml(xml, 'omr', reprises=False)
    variantes = {}
    if mixte:
        tous = dict(lus, ia=ia)
        m3, _ = arbitre.fusionne({k: tous[k] for k in ('ia', 'audiveris', 'homr') if k in tous}, arbitre.POIDS_3)
        # le contrôle ne mesure que la variante retenue sur le réglage
        for critere in ('inclus',) if E.JEU[0] == 'controle' else ('inclus', 'desaccord', 'inclus/ia+arbitre'):
            j = {}
            lecture_ia.DOUTE = critere.split('/')[0]
            base = m3 if critere.endswith('/ia+arbitre') and m3 else mv
            rx = lecture_ia.melange(rep, base, [lus.get('audiveris'), lus.get('homr')], j)
            fx = xml.with_name(xml.stem + f"_mixte_{critere.replace('/', '_sur_')}.musicxml")
            lecture_ia.ecrit_musicxml(rx, fx, reelles=True)
            variantes[f'mixte_{critere}'] = lecture.lire_musicxml(fx, 'omr', reprises=False)
            out[f'mixte_{critere}'] = j
        lecture_ia.DOUTE = 'inclus'
    out['tempo'] = rep.get('tempo')
    out['indications'] = rep.get('indications')
    # notes
    res = {}
    for nom, M in (('audiveris', lus.get('audiveris')), ('homr', lus.get('homr')), ('ia', ia), *variantes.items()):
        if M:
            cp = B.compare_page(ref, mesures, M)
            res[nom] = dict(notes(cp), structure=structure(ref, mesures, M, cp))
    m2, _ = arbitre.fusionne(lus, arbitre.POIDS)
    res['arbitre'] = notes(B.compare_page(ref, mesures, m2))
    fusions = {}
    for nom, ordre in (('arbitre+ia', ('audiveris', 'homr', 'ia')), ('ia+arbitre', ('ia', 'audiveris', 'homr'))):
        tous = dict(lus, ia=ia)
        m3, j3 = arbitre.fusionne({k: tous[k] for k in ordre if k in tous}, arbitre.POIDS_3)
        fusions[nom] = m3
        res[nom] = dict(notes(B.compare_page(ref, mesures, m3)) if m3 else {}, base=j3.get('base'))
    out['res'] = res
    # paroles
    par = {}
    for nom, M in (('moteur', mv), ('ia', ia), ('moteur+paroles_ia', report_paroles(mv, ia)),
                   ('ia+arbitre', fusions['ia+arbitre'] or ia), *variantes.items()):
        c = E.compare_paroles(ref, mesures, M)
        par[nom] = {'juste': c['juste'], 'verite': c['verite'], 'en_trop': c['en_trop']}
    out['paroles'] = par
    return out


def bilan(res):
    ok = [x for x in res if 'res' in x]
    n = sum(x['notes'] for x in ok)
    print(f"{len(ok)} pages lues sur {len(res)}, {n} notes")
    for nom in ('audiveris', 'homr', 'arbitre', 'ia', 'arbitre+ia', 'ia+arbitre', 'mixte_inclus', 'mixte_desaccord', 'mixte_inclus/ia+arbitre'):
        if not any(nom in x['res'] for x in ok):
            continue
        h = sum(x['res'].get(nom, {}).get('hauteur', 0) for x in ok)
        ry = sum(x['res'].get(nom, {}).get('rythme', 0) for x in ok)
        c = sum(x['res'].get(nom, {}).get('complet', 0) for x in ok)
        print(f"  notes {nom:11s} justes−trop {h / n:6.1%}  hauteur+durée {ry / n:6.1%}  h+d−trop {c / n:6.1%}")
    for nom in ('moteur', 'ia', 'moteur+paroles_ia', 'ia+arbitre', 'mixte_inclus', 'mixte_desaccord', 'mixte_inclus/ia+arbitre'):
        if not any(nom in x['paroles'] for x in ok):
            continue
        j = sum(x['paroles'].get(nom, {}).get('juste', 0) for x in ok)
        v = sum(x['paroles'][nom]['verite'] for x in ok if nom in x['paroles'])
        t = sum(x['paroles'].get(nom, {}).get('en_trop', 0) for x in ok)
        print(f"  paroles {nom:18s} {j}/{v} = {j / max(1, v):6.1%}  en trop {t}")
    for nom in ('audiveris', 'homr', 'ia', 'mixte_inclus', 'mixte_desaccord', 'mixte_inclus/ia+arbitre'):
        S = [x['res'][nom]['structure'] for x in ok if nom in x['res']]
        if not S:
            continue
        print(f"  structure {nom:9s} mesures justes en nombre {sum(s['mesures_lues'] == s['mesures_vraies'] for s in S)}/{len(S)} pages ; "
              f"chiffrages {sum(s['chiffrages_justes'] for s in S)}/{sum(s['mesures_vraies'] for s in S)} ; "
              f"pupitres {sum(s['pupitres_justes'] for s in S)}/{sum(s['pupitres_connus'] for s in S)}")
    C = [x['compte'] for x in res if x.get('compte')]
    neufs = [c for c in C if not c.get('cache')]
    print(f"  appels {len(C)} (dont {len(neufs)} nouveaux), {sum(c.get('secondes', 0) for c in C) / 60:.1f} min, "
          f"jetons entrée {sum(c.get('entree', 0) or 0 for c in C)}, sortie {sum(c.get('sortie', 0) or 0 for c in C)}, "
          f"tarif API équivalent {sum(c.get('cout_usd') or 0 for c in C):.2f} $")


if __name__ == '__main__':
    jeu = 'controle' if 'controle' in sys.argv[1:] else 'reglage'
    opt = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    n = int(opt.get('pages', 12))
    modele = opt.get('modele', lecture_ia.MODELE)
    decoupe = opt.get('decoupe', 'bandes')
    effort = opt.get('effort')
    corrige = '--corrige' in sys.argv
    mixte = corrige and '--mixte' in sys.argv
    if '--cache-seul' in sys.argv:
        def _refus(*a, **k):
            raise OSError('cache seul : aucun appel neuf')
        lecture_ia.relecture.subprocess.run = _refus
    seulement = [int(x) for x in opt['seulement'].split(',')] if 'seulement' in opt else None
    if mixte:
        SORTIE = ICI.parent / 'livraisons' / 'U'
    E.JEU[0] = jeu
    R = json.load(open(E.BANCS[jeu], encoding='utf-8'))
    SORTIE.mkdir(parents=True, exist_ok=True)
    sortie = SORTIE / f"banc_{jeu}_{modele}_{decoupe}{'_' + effort if effort else ''}{'_corrige' if corrige else ''}{'_mixte' if mixte else ''}.json"
    res, t0 = [], time.time()
    for i, r, p in echantillon(R, n):
        if seulement is not None and i not in seulement:
            continue
        try:
            ref = vectoriel.lire_modele(r['f'])
            x = page(i, r, p, ref, modele, decoupe, effort, corrige, mixte)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            print('  erreur', i, repr(e)[:200])
            continue
        res.append(x)
        if 'res' in x:
            rr, pa = x['res'], x['paroles']
            print(f"{i:3d} p{p['page']} {p['dpi']}dpi notes {p['notes']} | arbitre {rr['arbitre']['hauteur']} ia {rr['ia']['hauteur']} "
                  f"arb+ia {rr['arbitre+ia'].get('hauteur')} | paroles {pa['moteur']['juste']} / ia {pa['ia']['juste']} / "
                  f"{pa['moteur']['verite']} | {x['compte'].get('secondes')} s {x['compte'].get('entree')}+{x['compte'].get('sortie')} "
                  f"jetons {'(cache)' if x['compte'].get('cache') else ''} {x.get('conversion')}", flush=True)
        else:
            print(f"{i:3d} échec {x.get('compte')}", flush=True)
        sortie.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    bilan(res)
    print(f"{time.time() - t0:.0f} s")
