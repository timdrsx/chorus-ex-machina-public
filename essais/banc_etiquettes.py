"""Banc rapide du rangement des portées par pupitre (chantier J) sur les faux scans, sans relancer Audiveris ni homr.

Pour chaque page du banc de faux scans (banc_scans.py), la lecture brute d'Audiveris gardée en cache
(audiveris/omr/essai*/partition.mxl et son livre .omr) est regroupée deux fois par lecture.regroupe_parties : sans le
livre (rangement par position, comme avant le chantier J) et avec (étiquettes des portées). Chaque lecture est
comparée à la vérité (lecture vectorielle du PDF) comme dans banc_scans.compare_page, seule puis passée à l'arbitre
avec homr (comme eval_arbitre.py) :
- notes utiles = notes justes − notes en trop (la mesure des bancs de scans) ;
- noms justes : portées lues associées à une portée de la vérité dont le pupitre (etiquettes.pupitre) est celui de
  la vérité, parmi les portées de la vérité qui ont un nom de pupitre ;
- ampleur : pages dont le nombre de portées change d'un système à l'autre (livre d'Audiveris), pages rangées par
  les étiquettes.

Rien n'est écrit dans les dossiers du banc : les lectures regroupées vont dans un dossier temporaire.

Usage : python -X utf8 essais/banc_etiquettes.py [controle] [-j=N] [--sortie=fichier.json]
"""
import json
import os
import sys
import tempfile
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
os.environ.setdefault('CHORUS_ORT_FILS', '1')

import banc_scans as B  # noqa: E402
from moteur import arbitre, etiquettes, lecture, vectoriel  # noqa: E402


def utile(portees):
    return sum(max(0, x['hauteur'] - x['en_trop']) for x in portees)


def noms_justes(ref, lu, portees):
    """(portées de la vérité nommées d'un pupitre, dont la portée lue associée porte ce pupitre)."""
    n = ok = 0
    for x in portees:
        attendu = etiquettes.pupitre(ref['portees'][x['portee']]['nom'])
        if attendu is None:
            continue
        n += 1
        if x['lue'] is not None:
            nom = lu['portees'][x['lue']]['nom'].split(' (')[0]
            ok += (etiquettes.pupitre(nom) or nom) == attendu
    return n, ok


def une_page(args):
    f, p, homr_xml = args
    omr = Path(p['lecteurs']['audiveris']['xml']).parent
    if not omr.is_absolute():
        omr = ICI.parent / omr
    # chemins enregistrés sur une autre machine ou dans un autre worktree : le dossier du banc d'ici
    if not omr.exists():
        parties = omr.parts
        k = max(i for i, x in enumerate(parties) if x.startswith('banc_scans'))
        omr = ICI.joinpath(*parties[k:])
    mxl = sorted(omr.glob('essai*/*.mxl'))
    livres = sorted(omr.glob('essai*/*.omr'))
    if len(mxl) != 1 or len(livres) != 1:
        return None
    ref = vectoriel.lire_modele(f)
    mesures = set(p['mesures'])
    out = {'f': f, 'page': p['page'], 'notes': p['notes']}
    try:
        geo = etiquettes.geometrie(livres[0])
        formes = {len([1 for pa in sy['parties'] for _ in pa['portees']]) for pg in geo for sy in pg['systemes']}
        out['varie'] = len(formes) > 1
    except Exception:  # noqa: BLE001
        out['varie'] = None
    homr = None
    if homr_xml:
        hx = Path(homr_xml)
        if not hx.exists():
            parties = hx.parts
            k = max(i for i, x in enumerate(parties) if x.startswith('banc_scans'))
            hx = ICI.joinpath(*parties[k:])
        try:
            homr = lecture.lire_musicxml(hx, 'omr', reprises=False)
        except Exception:  # noqa: BLE001
            homr = None
    with tempfile.TemporaryDirectory() as tmp:
        for cas, livre in (('avant', None), ('apres', livres[0])):
            try:
                xml = lecture.regroupe_parties(mxl[0], Path(tmp) / f'{cas}.musicxml', livre)
                lu = lecture.lire_musicxml(xml, 'omr', reprises=False)
            except Exception as e:  # noqa: BLE001
                out[cas] = {'erreur': f'{type(e).__name__}: {e}'}
                continue
            po = B.compare_page(ref, mesures, lu)
            n, ok = noms_justes(ref, lu, po)
            r = {'utile': utile(po), 'hauteur': sum(x['hauteur'] for x in po), 'noms': n, 'noms_justes': ok,
                 'portees': len(lu['portees']),
                 'rangee': cas == 'apres' and _par_etiquettes(xml)}
            if homr is not None:
                try:
                    m, _ = arbitre.fusionne({'audiveris': lu, 'homr': homr}, arbitre.POIDS)
                    r['arbitre'] = utile(B.compare_page(ref, mesures, m)) if m else 0
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
                    r['arbitre'] = 0
            out[cas] = r
    return out


def _par_etiquettes(xml):
    """Lecture rangée par les étiquettes : la première partie porte un nom de pupitre (etiquettes.regroupe), pas
    « Voice », « Piano » ni « Portée k »."""
    root = lecture.ET.parse(xml).getroot()
    sp = root.find('part-list/score-part')
    return sp is not None and (sp.findtext('part-name') or '') not in ('Voice', 'Piano', '') and \
        not (sp.findtext('part-name') or '').startswith('Portée')


if __name__ == '__main__':
    controle = 'controle' in sys.argv[1:]
    j = next((int(a[3:]) for a in sys.argv[1:] if a.startswith('-j=')), 4)
    sortie = next((Path(a[9:]) for a in sys.argv[1:] if a.startswith('--sortie=')),
                  ICI / f"banc_etiquettes{'_controle' if controle else ''}.json")
    R = json.load(open(ICI / ('banc_scans_controle.json' if controle else 'banc_scans.json'), encoding='utf-8'))
    taches = [(r['f'], p, p['lecteurs'].get('homr', {}).get('xml')) for r in R for p in r['pages']
              if 'xml' in p['lecteurs'].get('audiveris', {})]
    res = []
    with ProcessPoolExecutor(j) as ex:
        for k, x in enumerate(ex.map(une_page, taches)):
            if x is not None:
                res.append(x)
            if (k + 1) % 20 == 0:
                print(f'{k + 1}/{len(taches)}', flush=True)
    json.dump(res, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    ok = [x for x in res if 'utile' in x.get('avant', {}) and 'utile' in x.get('apres', {})]
    notes = sum(x['notes'] for x in ok)
    print(f"{'contrôle' if controle else 'réglage'} : {len(res)} pages, {notes} notes")
    print(f"  pages dont le nombre de portées varie entre systèmes : {sum(1 for x in res if x.get('varie'))}"
          f" ; rangées par les étiquettes : {sum(1 for x in ok if x['apres']['rangee'])}")
    for cas in ('avant', 'apres'):
        u = sum(x[cas]['utile'] for x in ok)
        a = sum(x[cas].get('arbitre', 0) for x in ok)
        n, nj = sum(x[cas]['noms'] for x in ok), sum(x[cas]['noms_justes'] for x in ok)
        print(f"  {cas:5s} : Audiveris {u / max(1, notes):.2%} | arbitre {a / max(1, notes):.2%} | "
              f"noms justes {nj}/{n} ({nj / max(1, n):.1%})")
    print('  erreurs :', sum(1 for x in res if 'erreur' in x.get('avant', {}) or 'erreur' in x.get('apres', {})))
