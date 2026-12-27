"""La greffe de l'arbitre telle que l'appli la fait, page par page, sur le banc de faux scans, sans relancer les
lecteurs : la lecture d'Audiveris de la page (banc_scans_travail/…/audiveris/omr/lu.musicxml) et celle de homr sont
remises dans un dossier omr, lecture._seconde_lecture écrit fusion.musicxml (portées de homr greffées sur la trame
d'Audiveris, paroles reportées), qui est relu comme dans l'appli et comparé à la vérité. Version rapide de
eval_omr_fusion.py (qui relance Audiveris sur des chants entiers : des heures sur le portable), pour un changement
de la greffe ou de la lecture des MusicXML de scans.

Compte : notes justes moins notes en trop, justesse des paroles (eval_paroles.compare_paroles), mesures du modèle
plus longues que leur chiffrage (debordements.py).

Usage : python -X utf8 essais/rejoue_fusion.py [banc.json] [-j=N] [--sortie=f.json]
  défaut banc_scans.json (réglage) ; banc_scans_controle.json = vrai contrôle (totaux seulement).
"""
import json
import shutil
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
import debordements as D  # noqa: E402
import eval_paroles as EP  # noqa: E402
import verite_pdf  # noqa: E402
from moteur import lecture  # noqa: E402


def utile(portees):
    return sum(max(0, x['hauteur'] - x['en_trop']) for x in portees)


def un_chant(r):
    lecture.HOMR2 = []
    lecture._homr = lambda png, programme=None: png.with_suffix('.musicxml') if png.with_suffix('.musicxml').exists() else None
    c = Counter()
    ref = None
    for p in r['pages']:
        lec = p['lecteurs']
        xh = B.xml_homr(lec)  # lecture du homr de l'appli (0.7.0 ou 617)
        if 'xml' not in lec.get('audiveris', {}) or not xh:
            continue
        ref = ref or verite_pdf.lire(r['f'])
        mesures = set(p['mesures'])
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / 'omr'
            (out / 'homr').mkdir(parents=True)
            shutil.copy(lec['audiveris']['xml'], out / 'lu.musicxml')
            shutil.copy(xh, out / 'homr' / 'page001.musicxml')
            try:
                x = lecture._seconde_lecture(out / 'lu.musicxml', [1], out, None)
                m = lecture.lire_musicxml(Path(x), 'Scan (reconnaissance optique)', reprises=False)
            except Exception as e:  # noqa: BLE001
                c['erreurs'] += 1
                print(r['f'], p['page'], e, flush=True)
                continue
        c['notes'] += p['notes']
        c['pages'] += 1
        c['greffees'] += x.name == 'fusion.musicxml'
        c['utile'] += utile(B.compare_page(ref, mesures, m))
        n, temps, nm = D.debordent(m)
        c['debordent'] += n
        c['mesures'] += nm
        for k, v in EP.compare_paroles(ref, mesures, m).items():
            if isinstance(v, (int, float)):
                c['p_' + k] += v
    return c


if __name__ == '__main__':
    banc = next((a for a in sys.argv[1:] if not a.startswith('-')), ICI / 'banc_scans.json')
    j = int(next((a[3:] for a in sys.argv[1:] if a.startswith('-j=')), 4))
    R = json.load(open(banc, encoding='utf-8'))
    tot = Counter()
    with ProcessPoolExecutor(j) as ex:
        for c in ex.map(un_chant, R):
            tot.update(c)
    sortie = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--sortie=')), None)
    if sortie:
        json.dump(dict(tot), open(sortie, 'w', encoding='utf-8'), indent=1)
    n = max(1, tot['notes'])
    print(f"{tot['pages']} pages ({tot['greffees']} greffées), {tot['notes']} notes : justes − en trop "
          f"{tot['utile'] / n:.1%} ; mesures qui débordent {tot['debordent']} sur {tot['mesures']} ; erreurs {tot['erreurs']}")
    p = Counter({k[2:]: v for k, v in tot.items() if k.startswith('p_')})
    print(EP.tableau({'fusion relue': p}))
