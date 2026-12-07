"""Lecture d'un scan dans l'appli, de bout en bout, avec la seconde lecture (homr) et l'arbitre.

Les faux scans du banc (banc_scans_travail) d'un chant sont remis en un PDF, lu par lecture.omr comme dans l'appli ;
on compare à la vérité (lecture vectorielle) la lecture d'Audiveris seul (omr/lu.musicxml) et la lecture retenue
(omr/fusion.musicxml s'il y en a une), sur tout le chant : notes justes moins notes en trop, notes avec paroles, et
justesse des paroles note par note (eval_paroles.compare_paroles : juste, couplet, note, fausse, manquante).

Usage : python -X utf8 essais/eval_omr_fusion.py debut fin [controle] [--sortie=fichier.json]
  rangs des chants dans banc_scans.json (ou banc_scans_controle.json avec « controle » : totaux seulement ; sorties
  eval_omr_fusion_controle.json et eval_omr_fusion_controle_travail)
"""
import json
import os
import sys
import time
import traceback
from pathlib import Path

# délai d'Audiveris par étape et par page bien plus long que dans l'appli : sur une machine chargée, une page qui
# dépasse le délai est abandonnée et le chiffre dépendrait de la charge (pages abandonnées comptées dans le journal)
os.environ.setdefault('CHORUS_DELAI_AUDIVERIS', '1800')

import pymupdf
from PIL import Image

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
import eval_paroles as EP  # noqa: E402
from moteur import lecture, vectoriel  # noqa: E402

TRAVAIL = ICI / 'eval_omr_fusion_travail'
SORTIE = ICI / 'eval_omr_fusion.json'


def utile(portees):
    return sum(max(0, x['hauteur'] - x['en_trop']) for x in portees)


def paroles(m):
    return sum(1 for p in m['portees'] for n in p['notes'] if n.get('paroles'))


def un_chant(i, r):
    dossier = TRAVAIL / f'{i:03d}'
    dossier.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    mesures = set()
    for p in r['pages']:
        # l'image du faux scan est dans le dossier de la page, au-dessus des lectures du banc
        xmls = [Path(v['xml']) for v in p['lecteurs'].values() if 'xml' in v]
        png = next((d / 'scan.png' for x in xmls for d in x.parents if d.name == f"p{p['page']}"),
                   B.TRAVAIL / f'{i:03d}' / f"p{p['page']}" / 'scan.png')
        im = Image.open(png)
        dpi = im.info.get('dpi', (B.DPI_DEFAUT,))[0]
        pg = doc.new_page(width=im.width * 72 / dpi, height=im.height * 72 / dpi)
        pg.insert_image(pg.rect, filename=str(png))
        mesures |= set(p['mesures'])
    doc.save(str(dossier / 'scan.pdf'))
    t = time.time()
    retenu, ecartees = lecture.omr(dossier / 'scan.pdf', dossier)
    ref = vectoriel.lire_modele(r['f'])
    res = {'f': r['f'], 's': round(time.time() - t), 'notes': sum(len(B.notes_portee(p, mesures)) for p in ref['portees']),
           'paroles_verite': paroles(ref), 'pages': len(r['pages']), 'pages_ecartees': len(ecartees)}
    for nom, x in (('audiveris', dossier / 'omr' / 'lu.musicxml'), ('retenu', retenu)):
        m = lecture.lire_musicxml(Path(x), 'omr', reprises=False)
        res[nom] = utile(B.compare_page(ref, mesures, m))
        res['paroles_' + nom] = paroles(m)
        res['justesse_paroles_' + nom] = dict(EP.compare_paroles(ref, mesures, m))
    arb = dossier / 'omr' / 'arbitre.json'
    res['arbitre'] = json.loads(arb.read_text(encoding='utf-8')) if arb.exists() else None
    return res


if __name__ == '__main__':
    debut, fin = int(sys.argv[1]), int(sys.argv[2])
    controle = 'controle' in sys.argv[3:]
    R = json.load(open(ICI / ('banc_scans_controle.json' if controle else 'banc_scans.json'), encoding='utf-8'))
    if controle:
        TRAVAIL, SORTIE = ICI / 'eval_omr_fusion_controle_travail', ICI / 'eval_omr_fusion_controle.json'
    # --sortie=fichier.json : plusieurs processus en parallèle (une plage de chants chacun), fichiers fusionnés ensuite
    SORTIE = next((Path(a.split('=', 1)[1]) for a in sys.argv[3:] if a.startswith('--sortie=')), SORTIE)
    tous = json.load(open(SORTIE, encoding='utf-8')) if SORTIE.exists() else []
    faits = {x['f'] for x in tous}
    for i in range(debut, min(fin, len(R))):
        r = R[i]
        if r['f'] in faits or not r['pages']:
            continue
        try:
            x = un_chant(i, r)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            x = {'f': r['f'], 'erreur': f'{type(e).__name__}: {e}'}
        x['rang'] = i
        tous.append(x)
        json.dump(tous, open(SORTIE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
        if controle:
            print(f'[{i}] fait', flush=True)
        elif 'erreur' in x:
            print(f"[{i}] {Path(r['f']).stem[:40]} ERREUR {x['erreur']}", flush=True)
        else:
            n = max(1, x['notes'])
            print(f"[{i}] {Path(r['f']).stem[:40]:40s} {x['s']:4d}s audiveris {x['audiveris'] / n:.1%} retenu "
                  f"{x['retenu'] / n:.1%} | paroles {x['paroles_audiveris']} -> {x['paroles_retenu']}", flush=True)
    ok = [x for x in tous if 'erreur' not in x]
    n = sum(x['notes'] for x in ok)
    if n:
        print(f"total {len(ok)} chants, {n} notes : audiveris {sum(x['audiveris'] for x in ok) / n:.1%}, "
              f"retenu {sum(x['retenu'] for x in ok) / n:.1%}, paroles {sum(x['paroles_audiveris'] for x in ok)} -> "
              f"{sum(x['paroles_retenu'] for x in ok)}")
        print(f"pages abandonnées par Audiveris : {sum(x.get('pages_ecartees', 0) for x in ok)} sur "
              f"{sum(x.get('pages', 0) for x in ok)}")
        for nom in ('audiveris', 'retenu'):
            c = sum((EP.Counter(x.get('justesse_paroles_' + nom, {})) for x in ok), EP.Counter())
            print(EP.tableau({nom: c}))
