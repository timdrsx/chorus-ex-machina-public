"""Rejoue l'arbitre sur une campagne déjà faite (campagne_arbitre.py), sans relancer Audiveris ni homr : leurs
lectures sont gardées dans campagne_travail/arb*/omr. Utile après un changement de arbitre.py ou de
lecture._seconde_lecture.

Usage : python -X utf8 essais/rejoue_arbitre.py [controle] [--deux] [--avant] [--travail=dossier] [--sortie=f.json]
        [nom=valeur,...]
  Avec un troisième lecteur installé (lecture.HOMR2), il lit les pages qu'il n'a pas encore lues (gardées ensuite
  dans omr/homr2) ; --deux : sans lui. nom=valeur,... : poids de l'arbitre à essayer (arbitre.POIDS, ou POIDS_3 avec
  le troisième lecteur), comme eval_arbitre.py. La campagne JSON est réécrite : la sauvegarder avant.
  --avant : la note « avant » (Audiveris seul, omr/lu.musicxml) est recalculée elle aussi, pour un changement de la
  lecture des MusicXML de scans (lecture.recale_mesures) qui touche aussi Audiveris seul.
  --travail=dossier : les lectures sont copiées de campagne_travail dans ce dossier (MusicXML et journaux seulement)
  et la fusion y est écrite : campagne_travail, partagé entre les copies du dépôt, reste intact.
  --sortie=f.json : résultats écrits là (lus d'abord dans la campagne JSON habituelle).
  -j=N : N chants à la fois (défaut 1 ; mêmes résultats). CHORUS_CACHE_AUDIO=dossier garde les notes des
  enregistrements (campagne.notes_audio).
"""
import json
import sys
import traceback
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import campagne as C  # noqa: E402
import campagne_arbitre as CA  # noqa: E402
from moteur import arbitre, lecture  # noqa: E402

def copie_lectures(src, dst):
    """MusicXML (lectures d'Audiveris et de homr) et journaux d'un chant de campagne_travail, sans les images."""
    import shutil
    for x in src.rglob('*'):
        if x.is_file() and x.suffix.lower() in ('.musicxml', '.mxl', '.json', '.xml'):
            y = dst / x.relative_to(src)
            y.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(x, y)
    return dst


def _prepare(deux, reglages):
    """Lecteurs et poids de l'arbitre ; lectures de homr gardées (dans chaque processus)."""
    if deux:
        lecture.HOMR2 = []
    if reglages:
        (arbitre.POIDS_3 if lecture.HOMR2 else arbitre.POIDS).update(reglages)
    if getattr(lecture, '_homr_garde', False):
        return
    lit = lecture._homr

    def _homr(png, programme=None):
        # lectures gardées ; seul le troisième lecteur, s'il n'a pas encore lu la page, est lancé
        x = png.with_suffix('.musicxml')
        return x if x.exists() else (lit(png, programme) if programme else None)
    lecture._homr = _homr
    lecture._homr_garde = True


def rejoue(args):
    """Un chant : (f, résultat mis à jour, ligne à afficher)."""
    i, f, r, controle, travail, avant, deux, reglages = args
    _prepare(deux, reglages)
    r = dict(r)
    d = ICI / 'campagne_travail' / f"arb{'c' if controle else 'r'}{i:02d}"
    if travail is not None:
        d = copie_lectures(d, travail / d.name)
    out = d / 'omr'
    omr = lecture.omr
    try:
        if avant:
            lecture.omr = lambda *a, xml=out / 'lu.musicxml', **k: (xml, [])
            r['avant'] = C.un_chant(f, d)
        (out / 'fusion.musicxml').unlink(missing_ok=True)
        (out / 'arbitre.json').unlink(missing_ok=True)  # pas de journal d'une passe précédente en cas d'échec
        pages = [a['page'] for a in r['arbitre']]
        try:
            xml = lecture._seconde_lecture(out / 'lu.musicxml', pages, out, None)
        except Exception:  # noqa: BLE001 - comme lecture.omr : on garde la lecture d'Audiveris
            traceback.print_exc()
            xml = out / 'lu.musicxml'
        fusion = xml != out / 'lu.musicxml'
        if fusion:
            lecture.omr = lambda *a, xml=xml, **k: (xml, [])
            apres = C.un_chant(f, d)
        else:
            apres = r['avant']
    finally:
        lecture.omr = omr
    ancien = r['apres']
    arb = out / 'arbitre.json'
    journal = json.loads(arb.read_text(encoding='utf-8')) if arb.exists() else         [{'page': pg, 'erreur': 'seconde lecture échouée'} for pg in pages]
    r.update(apres=apres, fusion=fusion, arbitre=journal)
    return f, r, (f"{Path(f).stem[:35]:35s} avant: {CA.resume(r['avant'])} | ancien: {CA.resume(ancien)} | "
                  f"nouveau: {CA.resume(apres)}")


if __name__ == '__main__':
    controle = 'controle' in sys.argv[1:]
    deux = '--deux' in sys.argv[1:]
    reglages = {}
    for a in sys.argv[1:]:
        if '=' in a and not a.startswith('-'):
            reglages = {k: float(v) for k, v in (x.split('=') for x in a.split(','))}
    _prepare(deux, reglages)
    print('lecteurs', ['audiveris', 'homr'] + (['homr2'] if lecture.HOMR2 else []),
          'poids', arbitre.POIDS_3 if lecture.HOMR2 else arbitre.POIDS, flush=True)
    sortie = ICI / ('campagne_arbitre_controle.json' if controle else 'campagne_arbitre.json')
    tous = json.load(open(sortie, encoding='utf-8'))
    sortie = next((Path(a.split('=', 1)[1]) for a in sys.argv[1:] if a.startswith('--sortie=')), sortie)
    travail = next((Path(a.split('=', 1)[1]) for a in sys.argv[1:] if a.startswith('--travail=')), None)
    avant = '--avant' in sys.argv[1:]
    j = int(next((a[3:] for a in sys.argv[1:] if a.startswith('-j=')), 1))
    travaux = [(i, f, tous[f], controle, travail, avant, deux, reglages)
               for i, f in enumerate(CA.scans(controle)) if f in tous and tous[f]['arbitre']]
    # sans les lectures gardées (campagne_travail est hors git : un worktree ne l'a pas), chaque chant échouait en
    # silence et le banc rendait un faux recul (2026-12-10 : arbitre 85,2 -> 82,0 %) : on s'arrête net
    manquent = [t[0] for t in travaux
                if not (ICI / 'campagne_travail' / f"arb{'c' if controle else 'r'}{t[0]:02d}" / 'omr' / 'lu.musicxml').exists()]
    if manquent:
        sys.exit(f"rejoue_arbitre : lectures absentes de {ICI / 'campagne_travail'} pour {len(manquent)} chant(s) "
                 f"sur {len(travaux)} (dossier hors git : dans un worktree, le lier à celui du dépôt principal)")
    if j > 1:
        from concurrent.futures import ProcessPoolExecutor
        ex = ProcessPoolExecutor(j)
        resultats = ex.map(rejoue, travaux)
    else:
        resultats = map(rejoue, travaux)
    for f, r, ligne in resultats:
        tous[f] = r
        json.dump(tous, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
        print(ligne, flush=True)
