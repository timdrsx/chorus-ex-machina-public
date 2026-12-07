"""Banc de la relecture IA (chantier F) sur les faux scans à vérité connue : la page retenue par l'arbitre
(Audiveris + homr) est relue par Claude sur ses seuls passages douteux, puis comparée à la vérité comme
eval_arbitre.py (notes justes moins notes en trop).

Usage : python -X utf8 essais/banc_relecture.py [reglage|controle] [debut:fin] [--blanc] [--modele=sonnet] [--mesure]
  --mesure : une question par mesure douteuse (image de la mesure seule) au lieu d'une par système.
  --blanc : ne fait aucun appel ; compte les passages douteux, les questions et ce qu'on peut gagner au plus
  (notes de la vérité manquées dans les mesures douteuses).
  Résultats : livraisons/F/banc_<jeu>_<modele>.json (par page : avant, après, journal).
"""
import json
import sys
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
from eval_arbitre import utile  # noqa: E402
from moteur import arbitre, lecture, relecture, vectoriel  # noqa: E402

LECTEURS = ('audiveris', 'homr')


def page(r, p, ref, modele, blanc, decoupe='systeme'):
    lus = {k: lecture.lire_musicxml(Path(p['lecteurs'][k]['xml']), 'omr', reprises=False)
           for k in LECTEURS if 'xml' in p['lecteurs'].get(k, {})}
    M, j = arbitre.fusionne(lus, arbitre.POIDS)
    if not M:
        return None
    mesures = set(p['mesures'])
    avant = B.compare_page(ref, mesures, M)
    base = j['base']
    autres = [lus[k] for k in lus if k != base]
    png = Path(p['lecteurs'][base]['xml']).parents[1 if base == 'homr' else 2] / 'scan.png'
    if not png.exists():
        png = Path(p['lecteurs']['homr']['xml']).parent.parent / 'scan.png'
    xml = Path(p['lecteurs'][base]['xml'])
    out = {'f': r['f'], 'page': p['page'], 'dpi': p['dpi'], 'notes': p['notes'], 'avant': utile(avant)}
    if blanc:
        demandes, dts = (relecture.demandes_mesures if decoupe == 'mesure' else relecture.demandes_page)(M, png, xml, autres)
        out.update(doutes=len(dts), questions=len(demandes),
                   par_raison={k: sum(1 for v in dts.values() if k in v) for k in ('duree', 'desaccord')},
                   systemes=sum(1 for d in demandes if not d[1].startswith('Page entière')),
                   pixels=sum(d[0].size[0] * d[0].size[1] for d in demandes))
        return out
    M2, jr = relecture.relit_page(M, png, xml, autres, modele=modele, decoupe=decoupe)
    apres = B.compare_page(ref, mesures, M2)
    out.update(apres=utile(apres), journal=jr)
    return out


if __name__ == '__main__':
    jeu = 'controle' if 'controle' in sys.argv[1:] else 'reglage'
    blanc = '--blanc' in sys.argv
    modele = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--modele=')), relecture.MODELE)
    decoupe = 'mesure' if '--mesure' in sys.argv else 'systeme'
    plage = next((a for a in sys.argv[1:] if ':' in a and not a.startswith('--')), '0:9999')
    a, b = (int(x) for x in plage.split(':'))
    R = json.load(open(ICI / ('banc_scans_controle.json' if jeu == 'controle' else 'banc_scans.json'),
                       encoding='utf-8'))[a:b]
    sortie = ICI.parent / 'livraisons' / 'F' / f"banc_{jeu}_{'blanc' if blanc else modele}{'_mesure' if decoupe == 'mesure' else ''}_{a}-{b}.json"
    sortie.parent.mkdir(parents=True, exist_ok=True)
    res, t0 = [], time.time()
    for i, r in enumerate(R):
        ref = None
        for p in r['pages']:
            try:
                ref = ref or vectoriel.lire_modele(r['f'])
                x = page(r, p, ref, modele, blanc, decoupe)
            except Exception as e:  # noqa: BLE001
                print('  erreur', r['f'], p['page'], repr(e)[:200])
                continue
            if x:
                res.append(x)
                if blanc:
                    print(f"{a + i:3d} p{p['page']} {p['dpi']}dpi notes {p['notes']} justes {x['avant']} "
                          f"doutes {x['doutes']} questions {x['questions']}", flush=True)
                else:
                    jr = x['journal']
                    print(f"{a + i:3d} p{p['page']} {p['dpi']}dpi justes {x['avant']} -> {x['apres']} "
                          f"(appels {jr['appels']}, acceptées {len(jr['acceptees'])}, refusées {len(jr['refusees'])}, "
                          f"{jr['secondes']:.0f} s, {jr['entree']}+{jr['sortie']} jetons)", flush=True)
        sortie.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    n = sum(x['notes'] for x in res)
    print(f"{jeu} {a}:{b} : {len(res)} pages, {n} notes, {time.time() - t0:.0f} s")
    print(f"avant {sum(x['avant'] for x in res) / n:.2%}")
    if blanc:
        print('doutes', sum(x['doutes'] for x in res), 'questions', sum(x['questions'] for x in res),
              'dont par système', sum(x['systemes'] for x in res),
              'raisons', {k: sum(x['par_raison'][k] for x in res) for k in ('duree', 'desaccord')},
              'mégapixels', round(sum(x['pixels'] for x in res) / 1e6, 1))
    else:
        J = [x['journal'] for x in res]
        print(f"après {sum(x['apres'] for x in res) / n:.2%}")
        print('appels', sum(j['appels'] for j in J), 'en cache', sum(j['en_cache'] for j in J),
              'échecs', sum(j['echecs'] for j in J), 'acceptées', sum(len(j['acceptees']) for j in J),
              'refusées', sum(len(j['refusees']) for j in J), 'inchangées', sum(j['inchangees'] for j in J),
              'incertaines', sum(j['incertaines'] for j in J))
        print(f"durée des appels {sum(j['secondes'] for j in J) / 60:.1f} min, jetons entrée "
              f"{sum(j['entree'] for j in J)}, sortie {sum(j['sortie'] for j in J)}")
        from collections import Counter
        print('refus', Counter(r['raison'].split(' ')[0] for j in J for r in j['refusees']))
