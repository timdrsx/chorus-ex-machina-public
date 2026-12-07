"""Rejoue la lecture des paroles sur les chants déjà lus de bout en bout par eval_omr_fusion.py, sans relancer
Audiveris ni homr : le MusicXML brut d'Audiveris (omr/essai*/partition.mxl) repasse par regroupe_parties (couplets)
et la relecture des paroles (ocr_paroles.relit_fichier, lecteurs au choix), puis par la seconde lecture et
l'arbitre avec les lectures de homr déjà faites. Sert à mesurer un autre lecteur de paroles de bout en bout.

Usage : python -X utf8 essais/rejoue_paroles.py [controle] [--lecteurs=appli|reseau|tesseract|reseau+tesseract|aucun|avant]
  « aucun » : couplets renumérotés et syllabes rattachées, sans relecture ; « avant » : rien de tout cela (lecture
  d'avant le chantier 05). Totaux seulement pour le contrôle.
"""
import json
import shutil
import sys
import warnings
from collections import Counter
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
import eval_paroles as EP  # noqa: E402
from moteur import lecture, ocr_paroles, vectoriel  # noqa: E402

LECTEURS = {'tesseract': [ocr_paroles.tesseract_lignes], 'reseau': [ocr_paroles.reseau_lignes],
            'reseau+tesseract': [ocr_paroles.reseau_lignes, ocr_paroles.tesseract_lignes], 'aucun': [], 'avant': None,
            'appli': 'appli'}


def _homr_deja_lu(png, programme=None):
    x = png.with_suffix('.musicxml')
    return x if x.exists() else None


def abandonnees(out, n):
    """Pages qu'Audiveris n'a pas rendues (absentes du livre .omr de la passe retenue), sur n."""
    essais = [e for e in sorted(out.glob('essai*')) if list(e.glob('*.mxl'))]
    livres = sorted(essais[-1].glob('*.omr')) if essais else []
    return n - len(ocr_paroles.lignes_omr(livres[0])) if livres else n


def rejoue(dossier, r, lecteurs):
    """Modèles (Audiveris, retenu) d'un chant lu de bout en bout, paroles relues avec ces lecteurs."""
    out = dossier / 'omr'
    essais = [e for e in sorted(out.glob('essai*')) if list(e.glob('*.mxl'))]
    bruts = sorted(essais[-1].glob('*.mxl')) if essais else []
    if len(bruts) != 1:
        # plusieurs mouvements assemblés (l'appli ne relit pas les paroles) : la lecture de bout en bout telle quelle
        fusion = out / 'fusion.musicxml'
        return [lecture.lire_musicxml(x, 'omr', reprises=False)
                for x in (out / 'lu.musicxml', fusion if fusion.exists() else out / 'lu.musicxml')]
    rejeu = dossier / 'rejeu'
    shutil.rmtree(rejeu, ignore_errors=True)
    rejeu.mkdir()
    lu = lecture.regroupe_parties(bruts[0], rejeu / 'lu.musicxml')
    if lecteurs == 'appli':  # chaîne de l'appli (chantier 05b : PP-OCR, lecteur entraîné, placement, bandes)
        ocr_paroles.relit_fichier(lu, bruts[0].with_suffix('.omr'), out)
    elif lecteurs is not None:
        ocr_paroles.relit_fichier(lu, bruts[0].with_suffix('.omr'), out, lecteurs)
    for nom in ('homr', 'homr2'):
        if (out / nom).exists():
            shutil.copytree(out / nom, rejeu / nom)
    # pages qu'Audiveris a lues (sans celles qui l'ont fait échouer et qu'il a relancées sans elles)
    pages = [pg for pg, _ in ocr_paroles.lignes_omr(bruts[0].with_suffix('.omr'))]
    retenu = lecture._seconde_lecture(lu, pages, rejeu, None)
    return [lecture.lire_musicxml(Path(x), 'omr', reprises=False) for x in (lu, retenu)]


if __name__ == '__main__':
    warnings.filterwarnings('ignore')
    controle = 'controle' in sys.argv[1:]
    nom = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--lecteurs=')), 'reseau')
    lecture._homr = _homr_deja_lu
    if nom == 'avant':
        from moteur import paroles_scan
        paroles_scan.renumerote_couplets = lambda root, retire_parasites=True: 0
    sfx = '_controle' if controle else ''
    faits = json.load(open(ICI / f'eval_omr_fusion{sfx}.json', encoding='utf-8'))
    R = json.load(open(ICI / ('banc_scans_controle.json' if controle else 'banc_scans.json'), encoding='utf-8'))
    tot = {'audiveris': Counter(), 'retenu': Counter()}
    notes = Counter()
    pages = Counter()
    for x in faits:
        if 'erreur' in x:
            continue
        r = R[x['rang']]
        modeles = rejoue(ICI / f'eval_omr_fusion{sfx}_travail' / f"{x['rang']:03d}", r, LECTEURS[nom])
        ref = vectoriel.lire_modele(r['f'])
        mesures = {m for p in r['pages'] for m in p['mesures']}
        for k, m in zip(tot, modeles):
            tot[k] += EP.compare_paroles(ref, mesures, m)
            notes[k] += sum(max(0, y['hauteur'] - y['en_trop']) for y in B.compare_page(ref, mesures, m))
        notes['verite'] += x['notes']
        pages['toutes'] += len(r['pages'])
        pages['abandonnees'] += abandonnees(ICI / f'eval_omr_fusion{sfx}_travail' / f"{x['rang']:03d}" / 'omr', len(r['pages']))
        if not controle:
            print(f"[{x['rang']}] {Path(r['f']).stem[:40]:40s} " + ' | '.join(f'{k} {EP.resume(c)}' for k, c in tot.items()),
                  flush=True)
    print(f"{'contrôle' if controle else 'réglage'}, lecteurs {nom} : {sum(1 for x in faits if 'erreur' not in x)} chants,"
          f" notes justes − en trop : audiveris {notes['audiveris'] / max(1, notes['verite']):.1%}, "
          f"retenu {notes['retenu'] / max(1, notes['verite']):.1%}")
    print(f"pages abandonnées par Audiveris (délai dépassé...) : {pages['abandonnees']} sur {pages['toutes']}")
    print(EP.tableau(tot))
