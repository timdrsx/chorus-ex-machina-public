"""Banc de la relecture IA des paroles (chantier F) sur les faux scans : la lecture retenue par l'appli (comme
eval_paroles.py, avec les variantes de référence) est relue par Claude sur ses seules lignes douteuses (mot
inconnu du lexique, mot coupé), puis comparée à la vérité syllabe par syllabe (eval_paroles.compare_paroles).

Usage : python -X utf8 essais/banc_relecture_paroles.py [reglage|controle] [debut:fin] [--blanc] [--modele=sonnet]
  Lexique : celui du réglage sans les chants du banc pour le banc du réglage, celui de l'appli pour le contrôle
  (comme eval_paroles « auto »).
"""
import json
import sys
import time
from collections import Counter
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import eval_paroles as E  # noqa: E402
from moteur import arbitre, lecture, relecture, vectoriel  # noqa: E402

VARIANTES = ('couplets+parasites', 'rattache', 'place-ctc-bandes', 'connu-latin')


def page(r, p, ref, modele, blanc, lexique):
    lus = {k: lecture.lire_musicxml(E.xml_variante(p, VARIANTES) if k == 'audiveris' else Path(p['lecteurs'][k]['xml']),
                                    'omr', reprises=False)
           for k in ('audiveris', 'homr') if 'xml' in p['lecteurs'].get(k, {})}
    m = E.retenu(lus) if lus else None
    if not m or 'audiveris' not in lus:
        return None
    mesures = set(p['mesures'])
    avant = E.compare_paroles(ref, mesures, m)
    if not avant['verite']:
        return None
    # grille de la lecture retenue : celle d'Audiveris, sauf si la page a pris les mesures de homr
    base = 'audiveris' if len(m['mesures']) == len(lus['audiveris']['mesures']) else 'homr'
    xml = Path(p['lecteurs'][base]['xml'])
    png = Path(p['lecteurs']['homr']['xml']).parent.parent / 'scan.png'
    out = {'f': r['f'], 'page': p['page'], 'dpi': p['dpi'], 'verite': avant['verite'], 'avant': avant['juste'],
           'traits_avant': avant.get('syll_justes', 0)}
    if blanc:
        demandes, dts = relecture.demandes_paroles(m, png, xml, lexique)
        out.update(doutes=len(dts), questions=len(demandes),
                   raisons=dict(Counter(x for d in dts for x in d[4])))
        return out
    m2, jr = relecture.relit_paroles(m, png, xml, lexique, modele=modele)
    apres = E.compare_paroles(ref, mesures, m2)
    out.update(apres=apres['juste'], en_trop_avant=avant['en_trop'], en_trop_apres=apres['en_trop'], journal=jr)
    return out


if __name__ == '__main__':
    jeu = 'controle' if 'controle' in sys.argv[1:] else 'reglage'
    E.JEU[0] = jeu
    blanc = '--blanc' in sys.argv
    modele = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--modele=')), relecture.MODELE)
    plage = next((a for a in sys.argv[1:] if ':' in a and not a.startswith('--')), '0:9999')
    a, b = (int(x) for x in plage.split(':'))
    R = json.load(open(E.BANCS[jeu], encoding='utf-8'))[a:b]
    lexique = E.lexique('auto')
    sortie = ICI.parent / 'livraisons' / 'F' / f"paroles_{jeu}_{'blanc' if blanc else modele}_{a}-{b}.json"
    sortie.parent.mkdir(parents=True, exist_ok=True)
    res, t0 = [], time.time()
    for i, r in enumerate(R):
        ref = None
        for p in r['pages']:
            try:
                ref = ref or vectoriel.lire_modele(r['f'])
                x = page(r, p, ref, modele, blanc, lexique)
            except Exception as e:  # noqa: BLE001
                print('  erreur', a + i, p['page'], repr(e)[:200])
                continue
            if x:
                res.append(x)
                if blanc:
                    print(f"{a + i:3d} p{p['page']} {p['dpi']}dpi syllabes {x['verite']} justes {x['avant']} "
                          f"lignes douteuses {x['doutes']} questions {x['questions']} {x['raisons']}", flush=True)
                else:
                    jr = x['journal']
                    print(f"{a + i:3d} p{p['page']} {p['dpi']}dpi justes {x['avant']} -> {x['apres']} / {x['verite']} "
                          f"(appels {jr['appels']}, acceptées {len(jr['acceptees'])}, refusées {len(jr['refusees'])}, "
                          f"{jr['secondes']:.0f} s, {jr['entree']}+{jr['sortie']} jetons)", flush=True)
        sortie.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    n = sum(x['verite'] for x in res)
    print(f"{jeu} {a}:{b} : {len(res)} pages, {n} syllabes, {time.time() - t0:.0f} s")
    print(f"avant {sum(x['avant'] for x in res) / n:.2%}")
    if blanc:
        print('lignes douteuses', sum(x['doutes'] for x in res), 'questions', sum(x['questions'] for x in res),
              'raisons', sum((Counter(x['raisons']) for x in res), Counter()))
    else:
        J = [x['journal'] for x in res]
        print(f"après {sum(x['apres'] for x in res) / n:.2%} ; syllabes en trop "
              f"{sum(x['en_trop_avant'] for x in res)} -> {sum(x['en_trop_apres'] for x in res)}")
        print('appels', sum(j['appels'] for j in J), 'en cache', sum(j['en_cache'] for j in J),
              'échecs', sum(j['echecs'] for j in J), 'acceptées', sum(len(j['acceptees']) for j in J),
              'refusées', sum(len(j['refusees']) for j in J), 'inchangées', sum(j['inchangees'] for j in J),
              'incertaines', sum(j['incertaines'] for j in J))
        print(f"durée des appels {sum(j['secondes'] for j in J) / 60:.1f} min, jetons entrée "
              f"{sum(j['entree'] for j in J)}, sortie {sum(j['sortie'] for j in J)}")
        print('refus', Counter(r['raison'].split(' ')[-1] for j in J for r in j['refusees']))
