"""Lecture d'une partition vers un modèle commun, quel que soit le format d'origine.

Formats : MusicXML (.musicxml, .xml, .mxl), MuseScore (.mscz, via MuseScore en ligne
de commande), PDF exporté par MuseScore (lecture vectorielle exacte), autre PDF
(reconnaissance optique avec Audiveris, si installé).

Modèle renvoyé (temps en noires, fractions exactes) :
  titre, source
  mesures  : [{n, num, orig, passage, debut, duree, ts}]   (reprises développées)
  tempos   : [{t, qpm[, progressif, qpm_fin]}]             (noires par minute ; rampe : module agogique)
  indications : [{t, texte | tirets | barre}]              (« rit. », fins de traits, doubles barres)
  portees  : [{nom, cle, armures, notes, silences}]
     notes    : {t, dur, pitch, voix, accord, paroles {couplet: {texte, syl}}, po, mesure, passage}
     silences : {t, dur, voix, visible, po, mesure}
  alertes  : [{mesure, portee, texte}]
"""
import bisect
import copy
import glob
import json
import os
import re
import shutil
import subprocess
import traceback
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path

import numpy as np
from music21 import (bar, chord, clef as m21clef, converter, expressions, harmony, note, repeat, stream,
                     tempo as m21tempo)

from . import agogique, fredonne, metronome, synthese_externe

OUTILS = Path(__file__).resolve().parent.parent / 'outils'


def _programme(motifs, noms):
    """Programmes trouvés : d'abord aux emplacements donnés (motifs glob), sinon dans le PATH (Linux, macOS)."""
    trouves = sorted(p for m in motifs for p in glob.glob(str(m)))
    return trouves or [p for p in (shutil.which(n) for n in noms) if p][:1]


MUSESCORE = _programme([r'C:\Program Files\MuseScore*\bin\MuseScore*.exe'], ('mscore', 'musescore', 'mscore4portable'))
AUDIVERIS = _programme([OUTILS / 'audiveris' / '*' / 'Audiveris.exe', r'C:\Program Files\Audiveris*\Audiveris.exe',
                        OUTILS / 'audiveris' / 'bin' / 'Audiveris', '/opt/audiveris/bin/Audiveris'], ('Audiveris', 'audiveris'))
HOMR = _programme([OUTILS / 'homr' / 'Scripts' / 'homr.exe', OUTILS / 'homr' / 'bin' / 'homr'], ('homr',))
# homr de WSL (Linux ARM64, .venv-wsl/homr.txt, essais/installe_wsl.py) : passe devant celui de Windows, dont
# Smart App Control peut refuser une extension (shapely._geos, 2026-11-19 : homr x64 ne lisait plus rien)
HOMR_WSL = synthese_externe.programme_wsl('homr')
HOMR = HOMR or (['homr (WSL)'] if HOMR_WSL else [])
# troisième avis pour l'arbitre, s'il est installé : homr du modèle 465 (deux voix par portée), poids du chantier 01
HOMR2 = _programme([OUTILS / 'homr2' / 'homr2.cmd', OUTILS / 'homr2' / 'homr2'], ())
IMAGES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp')
# secondes qu'Audiveris laisse à une étape sur une page (temps réel : il dépend de la charge de la machine ; les
# bancs le rallongent par CHORUS_DELAI_AUDIVERIS pour que leurs chiffres n'en dépendent pas)
DELAI_ETAPE = int(os.environ.get('CHORUS_DELAI_AUDIVERIS', '600'))


class ErreurLecture(Exception):
    pass


def q(x):
    return F(x).limit_denominator(3840)


# --- point d'entrée ---------------------------------------------------------------

def lire(chemin, travail, reprises=True, enchainer=1, progres=None, langues_ocr='fra+lat+eng', source=None):
    """enchainer : nombre de couplets à chanter à la suite (cantique dont les couplets sont superposés).
    source : origine d'un MusicXML qui n'est pas celle de son nom (lecture d'un scan corrigée dans l'éditeur : ses
    durées restent celles d'une lecture d'image, voir recale_mesures)."""
    chemin, travail = Path(chemin), Path(travail)
    ext = chemin.suffix.lower()
    if ext in ('.musicxml', '.xml', '.mxl'):
        src = source or ('MusicXML' if chemin.parent.name != 'omr' else 'PDF (reconnaissance optique)')
        part = lire_musicxml(chemin, src, reprises)
    elif ext in ('.mscz', '.mscx'):
        xml = travail / 'export_musescore.musicxml'
        exporter_musescore(chemin, xml)
        part = lire_musicxml(xml, 'MuseScore', reprises)
    elif ext == '.pdf' and (part := _vectoriel_ou_rien(chemin, progres, echecs := [])):
        pass
    elif ext == '.pdf' or ext in IMAGES:
        xml, illisibles = omr(chemin, travail, progres, langues_ocr)
        part = lire_musicxml(xml, 'Scan (reconnaissance optique)', reprises)
        part['omr'] = str(xml.relative_to(travail))
        _tempo_scan(part, travail / 'omr' / 'page001.png')
        nettoie_noms_omr(part)
        if ext == '.pdf' and echecs:
            part['alertes'].insert(0, {'mesure': None, 'portee': None, 'texte': 'La lecture exacte de ce PDF '
                                       f'numérique a échoué deux fois ({echecs[0]}) : il a été lu par la '
                                       'reconnaissance optique, moins sûre. Relance la lecture.'})
        for pg in illisibles:
            part['alertes'].insert(0, {'mesure': None, 'portee': None, 'page': pg,
                                       'texte': f'Page {pg} illisible par la reconnaissance optique : ses mesures '
                                                'manquent. Corrige-la à la main ou rescanne-la.'})
    else:
        raise ErreurLecture(f'Format non pris en charge : {ext}')
    if enchainer > 1:
        part = enchaine(part, enchainer)
    return part


def _tempo_scan(part, png):
    """Tempo de départ d'un scan lu sur l'image de la page 1 (metronome.corrige_scan) ; une erreur n'empêche pas
    la lecture."""
    from . import metronome
    try:
        import cv2
        gris = cv2.imdecode(np.fromfile(str(png), np.uint8), cv2.IMREAD_GRAYSCALE) if png.exists() else None
        metronome.corrige_scan(part, gris)
    except Exception:  # noqa: BLE001 - au pire on garde les tempos d'Audiveris
        traceback.print_exc()


def nettoie_noms_omr(part):
    """Noms et instruments par défaut d'Audiveris (« Piano » pour toute accolade, « Voice ») : sans valeur."""
    for i, po in enumerate(part['portees']):
        po['instrument'] = ''
        if re.fullmatch(r'(Piano|Voice)( \(\d\))?', po['nom']):
            po['nom'] = f'Portée {i + 1}'
    return part


def enchaine(part, n):
    """Répète toute la pièce n fois ; le k-ième passage chante le couplet k."""
    base = part['mesures']
    fin = base[-1]['debut'] + base[-1]['duree']
    # avec des reprises, chaque couplet occupe plusieurs lignes de paroles : couplet k, passage p -> ligne (k-1)*P + p
    P = max(m['passage'] for m in base)
    mes = []
    for k in range(n):
        for m in base:
            mes.append(dict(m, n=len(mes) + 1, passage=k * P + m['passage'], debut=m['debut'] + k * fin))
    portees = []
    for p in part['portees']:
        q2 = dict(p, notes=[], silences=[])
        for k in range(n):
            for x in p['notes']:
                q2['notes'].append(dict(x, t=x['t'] + k * fin, passage=k * P + x['passage'],
                                        mesure=x['mesure'] + k * len(base)))
            for x in p['silences']:
                q2['silences'].append(dict(x, t=x['t'] + k * fin, mesure=x['mesure'] + k * len(base)))
        portees.append(q2)
    tempos = [dict(t, t=t['t'] + k * fin) for k in range(n) for t in part['tempos']]
    return dict(part, mesures=mes, portees=portees, tempos=tempos, enchaine=n)


FIABILITE_MIN = 0.85


def _vectoriel_ou_rien(chemin, progres=None, echecs=None):
    """Lecture exacte d'un PDF numérique (texte et traits du PDF, sans reconnaissance d'image). None si le PDF
    ne s'y prête pas (scan, musique dessinée en contours) ou si trop de mesures ne tombent pas juste : on passe
    alors par la reconnaissance optique. Une erreur de la lecture exacte est journalisée et la lecture refaite une
    fois (erreur passagère : mémoire saturée par des lectures en parallèle) ; si elle échoue encore, l'erreur est
    ajoutée à echecs."""
    from . import vectoriel
    if progres:
        progres('Lecture du PDF numérique…')
    for essai in (1, 2):
        try:
            part = vectoriel.lire_modele(chemin)
            break
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            if essai == 2:
                if echecs is not None:
                    echecs.append(f'{type(e).__name__} : {e}')
                return None
            import gc
            gc.collect()
    if part is None or not part['portees'] or not any(p['notes'] for p in part['portees']):
        return None
    f = vectoriel.fiabilite(part)
    if f < FIABILITE_MIN:
        return None
    part['titre'] = Path(chemin).stem
    part['fiabilite'] = round(f, 3)
    if not any(n['paroles'] for p in part['portees'] for n in p['notes']):
        # texte dessiné en contours, ou police sans table de caractères
        part['alertes'].insert(0, {'mesure': None, 'portee': None, 'texte': "Aucune parole lue dans ce PDF : "
                                   "son texte n'est pas exploitable, les pistes seraient chantées sans paroles."})
    return part


def exporter_musescore(src, out):
    if not MUSESCORE:
        raise ErreurLecture('MuseScore est introuvable : il faut MuseScore 4 pour lire un fichier .mscz.')
    subprocess.run([MUSESCORE[-1], '-o', str(out), str(src)], check=True, capture_output=True, timeout=300)


def pdf_musescore(chemin):
    """Vrai si le PDF a été exporté par MuseScore 4 (glyphes de la police Leland)."""
    import pymupdf
    doc = pymupdf.open(str(chemin))
    return any('Leland' in f[3] for f in doc[0].get_fonts())


def omr(chemin, travail, progres=None, langues='fra+lat+eng', seconde=True):
    """Reconnaissance optique (Audiveris) d'un scan : renvoie (MusicXML lu, pages illisibles).

    Les pages sont d'abord nettoyées (redressées, à 300 dpi, fond égalisé, binarisées) puis
    reconnues ensemble : Audiveris garde ainsi le chiffrage et les pupitres d'une page à l'autre.
    Si une page le fait échouer, on recommence sans elle. Si homr est installé, il relit chaque page
    et l'arbitre garde, page par page et portée par portée, la lecture la plus cohérente (_seconde_lecture).
    """
    if not AUDIVERIS:
        raise ErreurLecture(
            "Ce PDF n'a pas été exporté par MuseScore : il faut la reconnaissance optique (Audiveris), "
            "qui n'est pas installée dans appli/outils/audiveris.")
    import cv2
    import pymupdf
    from . import nettoyage
    out = travail / 'omr'
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    if chemin.suffix.lower() == '.pdf':
        doc = pymupdf.open(str(chemin))
        images, total = (nettoyage.rend_page(pg) for pg in doc), len(doc)
        from .garde import PAGES_SCAN_MAX  # garde d'entrée (B6) : un long PDF numérique mal lu ne part pas en OMR
        if total > PAGES_SCAN_MAX:
            raise ErreurLecture(f"Ce PDF n'a pas pu être lu exactement, et la reconnaissance optique de ses {total} "
                                f'pages prendrait trop longtemps ({PAGES_SCAN_MAX} pages au plus). Garde seulement '
                                'les pages du chant voulu, ou dépose le fichier MusicXML.')
    else:
        images, total = iter([cv2.imdecode(np.fromfile(str(chemin), np.uint8), cv2.IMREAD_GRAYSCALE)]), 1
    livre = pymupdf.open()
    (out / 'homr').mkdir()
    for i, gris in enumerate(images):
        if progres:
            progres(f'Préparation des pages : {i + 1} sur {total}')
        # homr lit mieux l'image d'origine que la page binarisée
        cv2.imencode('.png', gris)[1].tofile(str(out / 'homr' / f'page{i + 1:03d}.png'))
        bw, _ = nettoyage.nettoie(gris)
        f = out / f'page{i + 1:03d}.png'
        cv2.imencode('.png', bw)[1].tofile(str(f))
        h, w = bw.shape
        pg = livre.new_page(width=w * 72 / 300, height=h * 72 / 300)
        pg.insert_image(pg.rect, filename=str(f))
    livre.save(str(out / 'partition.pdf'))
    exclues = []
    for essai in range(3):
        pages = [i for i in range(1, total + 1) if i not in exclues]
        if not pages:
            break
        res, echecs = _audiveris(out / 'partition.pdf', out / f'essai{essai}', pages, total, langues, progres)
        if res:
            break
        if not echecs:
            break
        exclues += echecs
    else:
        res = []
    if not res and seconde and HOMR:
        # Audiveris n'a rien lu : homr seul, page par page (sans paroles, il n'en lit pas)
        lus = []
        for pg in range(1, total + 1):
            if progres:
                progres(f'Seconde lecture (homr) : page {pg} sur {total}')
            x = _homr(out / 'homr' / f'page{pg:03d}.png')
            if x is not None:
                lus.append((pg, x))
        if lus:
            faites = {pg for pg, _ in lus}
            xml = lus[0][1] if len(lus) == 1 else _assemble(lus, out / 'homr_seul.musicxml')
            return xml, [pg for pg in range(1, total + 1) if pg not in faites]
    if not res:
        raise ErreurLecture("La reconnaissance optique n'a rien produit : le scan est peut-être trop pâle, "
                            "trop petit ou de travers. Essaie un scan à 300 points par pouce, bien droit.")
    livre_omr = res[0].with_suffix('.omr') if len(res) == 1 else None
    if len(res) > 1:
        res = [_assemble([(None, f) for f in res], out / 'assemble.musicxml')]
    lu = regroupe_parties(res[0], out / 'lu.musicxml', livre_omr)
    if livre_omr is not None:
        # paroles relues ligne par ligne par un meilleur lecteur de texte (Tesseract « best ») et le lexique
        from . import ocr_paroles
        try:
            ocr_paroles.relit_fichier(lu, livre_omr, out)
        except Exception:  # noqa: BLE001 - au pire on garde les paroles d'Audiveris
            traceback.print_exc()
        # relecture IA facultative des lignes de paroles douteuses (chantier F) : désactivée par défaut,
        # CHORUS_RELECTURE_IA=1 et Claude Code connecté à l'abonnement de l'utilisateur (usage personnel)
        from . import relecture
        if relecture.active():
            try:
                j = relecture.paroles_fichier(lu, out / 'homr', [i for i in range(1, total + 1) if i not in exclues],
                                              progres=progres)
                (out / 'relecture_ia.json').write_text(json.dumps(j, ensure_ascii=False, default=str),
                                                       encoding='utf-8')
            except Exception:  # noqa: BLE001 - au pire on garde les paroles lues
                traceback.print_exc()
    if chemin.suffix.lower() == '.pdf' and not exclues:
        # PDF numérique : les paroles du texte du PDF remplacent celles de la reconnaissance de caractères
        from . import texte_pdf
        try:
            if texte_pdf.pose_paroles(chemin, lu):
                # paroles exactes : les lignes lues sur l'image ne valent plus
                Path(lu).with_suffix('.lignes.json').unlink(missing_ok=True)
        except Exception:  # noqa: BLE001 - au pire on garde les paroles reconnues
            traceback.print_exc()
    if seconde and HOMR and len(res) == 1:
        try:
            lu = _seconde_lecture(lu, [i for i in range(1, total + 1) if i not in exclues], out, progres)
        except Exception:  # noqa: BLE001 - au pire on garde la lecture d'Audiveris
            traceback.print_exc()
            # journal du repli : la partition retenue est alors celle d'Audiveris seul
            (out / 'seconde_lecture_erreur.txt').write_text(traceback.format_exc(), encoding='utf-8')
    # lecture IA facultative de chaque page entière, qui corrige la lecture retenue (chantier S) : désactivée par
    # défaut, CHORUS_LECTURE_IA=1 et Claude Code connecté à l'abonnement de l'utilisateur (usage personnel)
    from . import lecture_ia
    if lecture_ia.active():
        try:
            nom = 'lecture_mixte' if lecture_ia.mode() == 'mixte' else 'lecture_ia'
            xml, j = lecture_ia.relit_fichier(lu, out / 'homr', [i for i in range(1, total + 1) if i not in exclues],
                                              out / nom, progres=progres)
            (out / f'{nom}.json').write_text(json.dumps(j, ensure_ascii=False, default=str), encoding='utf-8')
            if xml is not None:
                lu = xml
        except Exception:  # noqa: BLE001 - au pire on garde la lecture du moteur
            traceback.print_exc()
    return lu, exclues


def _audiveris(pdf, dossier, pages, total, langues, progres):
    """Une passe d'Audiveris sur les pages données. Renvoie (fichiers .mxl, pages en échec)."""
    dossier.mkdir(parents=True, exist_ok=True)
    cmd = [AUDIVERIS[-1], '-batch', '-export', '-output', str(dossier),
           '-constant', f'org.audiveris.omr.text.Language.defaultSpecification={langues}',
           # délai par étape et par page (120 s par défaut) : une grosse page, ou une machine chargée, le dépassait,
           # l'export de tout le livre échouait et tout était relu sans cette page
           '-constant', f'org.audiveris.omr.Main.sheetStepTimeOut={DELAI_ETAPE}']
    if len(pages) < total:
        cmd += ['-sheets'] + [str(p) for p in pages]
    cmd += ['--', str(pdf)]
    echecs, page = set(), pages[0]
    with open(dossier / 'audiveris.log', 'w', encoding='utf-8', errors='replace') as journal:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                                errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        for ligne in proc.stdout:
            journal.write(ligne)
            m = re.search(r'#(\d+)\]', ligne)
            if m:
                page = int(m.group(1))
                if 'Error processing' in ligne or 'Exception' in ligne.split('|')[-1][:40]:
                    echecs.add(page)
            m = re.search(r'StepMonitoring\s+\d+\s+\|\s+(\w+)', ligne)
            if m and progres:
                progres(f'Reconnaissance optique : page {page} sur {total} '
                        f'({ETAPES_OMR.get(m.group(1), m.group(1).lower())})')
        proc.wait(timeout=7200)
    return sorted(dossier.rglob('*.mxl')), sorted(echecs)


# --- seconde lecture (homr) et arbitrage -------------------------------------------

def _homr(png, programme=None):
    """homr (ou un autre lecteur de même interface) sur une page ; renvoie le MusicXML produit, ou None."""
    if programme is None and HOMR_WSL:
        cmd = HOMR_WSL + [synthese_externe.chemin_wsl(Path(png).resolve())]
    else:
        cmd = [str(programme or HOMR[-1]), str(png)]
    if cmd[0].lower().endswith(('.cmd', '.bat')):
        # cmd /c retire les guillemets extrêmes d'une ligne qui commence par un chemin à espaces : « call » devant
        cmd = ['cmd', '/c', 'call'] + cmd
    try:
        subprocess.run(cmd, capture_output=True, timeout=1800,
                       env={**os.environ, 'PYTHONUTF8': '1'}, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        return None
    x = png.with_suffix('.musicxml')
    return x if x.exists() else None


def _lit_omr(x):
    """Modèle d'une page lue par homr (sans développer les reprises), ou None."""
    try:
        return lire_musicxml(x, 'omr', reprises=False) if x else None
    except ErreurLecture:
        return None


def _extrait(modele, s, e):
    """Mesures s à e - 1 (rangs dans l'ordre écrit) d'un modèle lu sans développer les reprises."""
    mes = modele['mesures'][s:e]
    ns, nums = {m['n'] for m in mes}, {m['num'] for m in mes}
    return dict(modele, mesures=mes,
                portees=[dict(p, notes=[n for n in p['notes'] if n['mesure'] in ns],
                              silences=[n for n in p['silences'] if n['mesure'] in ns]) for p in modele['portees']],
                alertes=[a for a in modele['alertes'] if a.get('mesure') in nums])


def _position(modele):
    """Place de chaque mesure : n -> (rang, début, durée)."""
    return {m['n']: (k, F(m['debut']), F(m['duree'])) for k, m in enumerate(modele['mesures'])}


def _reporte_paroles(anciennes, pos_a, nouvelles, pos_n):
    """homr ne lit pas les paroles : celles d'Audiveris passent aux notes de même hauteur (alignement), puis, pour
    les syllabes restantes, à la note sans parole la plus proche (moins d'une mesure d'écart)."""
    from . import arbitre

    def cle(n):
        return F(n['t']), n['pitch']

    def ou(n, pos):
        k, d0, long = pos[n['mesure']]
        return k + (F(n['t']) - d0) / long

    nouv = sorted((dict(n, paroles={}) for n in nouvelles), key=cle)
    toutes = sorted(anciennes, key=cle)
    if not any(n.get('paroles') for n in toutes):
        return nouv
    r0 = min(pos_a[n['mesure']][0] for n in toutes)  # rangs comptés depuis le début de la page
    n0 = min((pos_n[n['mesure']][0] for n in nouv), default=0)
    lien = arbitre.aligne([n['pitch'] for n in toutes], [n['pitch'] for n in nouv])
    restent = []
    for a, j in zip(toutes, lien):
        if not a.get('paroles'):
            continue
        if j is not None and not nouv[j]['paroles']:
            nouv[j]['paroles'] = a['paroles']
        else:
            restent.append(a)
    for a in restent:
        libres = [n for n in nouv if not n['paroles']]
        if libres:
            n = min(libres, key=lambda n: abs(ou(n, pos_n) - n0 - ou(a, pos_a) + r0))
            if abs(ou(n, pos_n) - n0 - ou(a, pos_a) + r0) < 1:
                n['paroles'] = a['paroles']
    return nouv


def _remplit(m, notes, d0, d1):
    """Contenu d'une mesure music21 à partir de notes du modèle (accords, voix, liaisons, paroles)."""
    from music21 import tie
    from .lignes import sans_becarre
    par_voix = defaultdict(list)
    for n in notes:
        if F(n['t']) < d1 and F(n['t']) + F(n['dur']) > d0:
            par_voix[str(n.get('voix', '1'))].append(n)
    if not par_voix:
        m.insert(0, note.Rest(quarterLength=d1 - d0))
        return
    for vi, v in enumerate(sorted(par_voix)):
        voix = stream.Voice(id=str(vi + 1))
        groupes = defaultdict(list)
        for n in par_voix[v]:
            groupes[(F(n['t']), F(n['dur']))].append(n)
        t = d0
        for (a, dur), ns in sorted(groupes.items()):
            s, f = max(a, d0), min(a + dur, d1)
            if s < t or f <= s:
                continue  # chevauchement dans une même voix
            if s > t:
                voix.append(note.Rest(quarterLength=s - t))
            x = sans_becarre(chord.Chord([n['pitch'] for n in ns]) if len(ns) > 1 else note.Note(ns[0]['pitch']))
            x.quarterLength = f - s
            if a < d0:
                x.tie = tie.Tie('continue' if f < a + dur else 'stop')
            elif f < a + dur:
                x.tie = tie.Tie('start')
            if a >= d0:
                par = next((n['paroles'] for n in ns if n.get('paroles')), {})
                for c in sorted(par, key=lambda c: int(c) if str(c).isdigit() else 1):
                    x.lyrics.append(note.Lyric(text=par[c]['texte'], number=int(c) if str(c).isdigit() else 1,
                                               syllabic=par[c].get('syl', 'single')))
            voix.append(x)
            t = f
        if t < d1:
            voix.append(note.Rest(quarterLength=d1 - t))
        m.insert(0, voix)


def _vide(m):
    for el in list(m.getElementsByClass((note.GeneralNote, stream.Voice))):
        m.remove(el)


CLES_M21 = {'G': m21clef.TrebleClef, 'G8b': m21clef.Treble8vbClef, 'F': m21clef.BassClef, 'C': m21clef.AltoClef}


def grille_commune(M, Ap):
    """La lecture retenue M peut-elle être posée sur les mesures d'Audiveris Ap (qui portent ses reprises, sauts de
    page et paroles) ? Il faut le même nombre de mesures, et que les mesures de M n'y soient pas trop longues pour
    la plupart : quand au moins la moitié d'entre elles dépassent (Audiveris a lu un autre chiffrage, 6/8 pour 9/8),
    le recalage couperait une bonne part des notes de M, et la page prend les mesures de M. Une mesure trop longue
    ici ou là (durée mal lue), ou des mesures plus courtes, ne suffisent pas : la trame d'Audiveris vaut mieux."""
    if len(M['mesures']) != len(Ap['mesures']):
        return False
    longues = sum(1 for m, a in zip(M['mesures'], Ap['mesures']) if F(m['duree']) > F(a['duree']))
    return 2 * longues < len(M['mesures'])


def _seconde_lecture(lu, pages, out, progres):
    """homr relit chaque page ; l'arbitre garde, par page, la lecture de base la plus cohérente et, portée par
    portée, la meilleure des deux. Le résultat est écrit sur la trame d'Audiveris (pupitres, reprises, paroles) :
    une portée retenue chez homr y remplace les notes (ses paroles reviennent d'Audiveris) ; si homr gagne la page
    avec un autre nombre de mesures, la page prend ses mesures. Renvoie le MusicXML retenu."""
    from music21 import clef as m21c, key, layout, meter, spanner
    from . import arbitre
    part0 = _xml_brut(lu).find('part')
    debuts = [i for i, m in enumerate(part0.findall('measure'))
              if i == 0 or m.find('print[@new-page="yes"]') is not None]
    if len(debuts) != len(pages):
        return lu  # page vide ou perdue : on ne sait plus quelles mesures vont avec quelle page
    A = lire_musicxml(lu, 'omr', reprises=False)
    bornes = list(zip(debuts, debuts[1:] + [len(A['mesures'])]))
    journal, travaux = [], []
    for k, (pg, (s, e)) in enumerate(zip(pages, bornes)):
        if progres:
            progres(f'Seconde lecture (homr) : page {k + 1} sur {len(pages)}')
        png = out / 'homr' / f'page{pg:03d}.png'
        lus = {'homr': _lit_omr(_homr(png))}
        if HOMR2:
            # chaque lecteur écrit son MusicXML à côté de l'image : une copie par lecteur
            (out / 'homr2').mkdir(exist_ok=True)
            png2 = out / 'homr2' / png.name
            shutil.copy(png, png2)
            lus['homr2'] = _lit_omr(_homr(png2, HOMR2[-1]))
        lus = {k: v for k, v in lus.items() if v is not None}
        if not lus:
            journal.append({'page': pg, 'homr': 'rien lu'})
            continue
        Ap = _extrait(A, s, e)
        # poids à trois lecteurs seulement quand les deux homr ont lu la page
        M, j = arbitre.fusionne({'audiveris': Ap, **lus}, arbitre.POIDS_3 if len(lus) == 2 else arbitre.POIDS)
        journal.append({'page': pg, **j})
        if M is None:
            continue
        if j['base'] == 'audiveris':
            # portées remplacées, et portées d'Audiveris descendues d'une octave (arbitre.descend_octaves)
            # et portées dont des mesures viennent d'un autre lecteur (durées, arbitre.durees_par_mesure)
            reecrites = {i for i, _, _ in j['remplacees']} | set(j.get('octaves', [])) | {i for i, _, _ in j.get('mesures', [])}
            portees, grille = {i: M['portees'][i] for i in reecrites}, Ap
        else:
            H = lus[j['base']]
            paires = arbitre.apparie(Ap, H)
            couples = [(a, h) for a, h in paires if a is not None and h is not None]
            # portées restées seules (clé mal lue par Audiveris : hauteurs décalées) : dans l'ordre, de haut en bas
            for a, h in zip(sorted(a for a, h in paires if h is None), sorted(h for a, h in paires if a is None)):
                if all((a - a2) * (h - h2) > 0 for a2, h2 in couples):  # sans croiser les autres couples
                    couples.append((a, h))
            if grille_commune(M, Ap):
                portees, grille = {a: arbitre._recale(M['portees'][h], M, Ap) for a, h in couples}, Ap
            else:
                portees, grille = {a: M['portees'][h] for a, h in couples}, M
        if portees or grille is not Ap:
            travaux.append((s, e, grille is Ap, grille, portees))
    (out / 'arbitre.json').write_text(json.dumps(journal, ensure_ascii=False, indent=1, default=str),
                                      encoding='utf-8')
    if not travaux:
        return lu
    sc = converter.parse(str(lu))
    parts = list(sc.parts)
    pos_a = _position(A)
    from . import place_paroles
    lignes = place_paroles.lit_lignes(Path(lu).with_suffix('.lignes.json'))
    ancres = place_paroles.ancres(lu) if lignes else None
    for s, e, en_place, grille, portees in reversed(travaux):  # de la fin, pour que les rangs restent valables
        pos_g = _position(grille)
        # syllabes d'Audiveris reportées sur les notes de homr, ou lignes de paroles lues entières reposées par leur
        # position là où Audiveris a perdu des notes (place_paroles.reporte_lignes)
        reportees = {i: _reporte_paroles([n for n in A['portees'][i]['notes'] if s <= pos_a[n['mesure']][0] < e]
                                         if i < len(A['portees']) else [], pos_a, portees[i]['notes'], pos_g)
                     for i in portees}
        if lignes and en_place:
            reportees.update(place_paroles.reporte_lignes(lignes, ancres, reportees, pos_g))
        for i, p in enumerate(parts):
            ms = list(p.getElementsByClass(stream.Measure))
            notes = reportees.get(i)
            cle_h = CLES_M21.get(portees[i]['cle'], m21c.TrebleClef)() if i in portees else None
            if en_place:
                if notes is not None:
                    # les notes de homr vont avec sa clé (celle d'Audiveris est parfois fausse)
                    for c in ms[s].getElementsByClass(m21c.Clef):
                        ms[s].remove(c)
                    ms[s].insert(0, cle_h)
                    for me, m in zip(grille['mesures'], ms[s:e]):
                        _vide(m)
                        _remplit(m, notes, F(me['debut']), F(me['debut']) + F(me['duree']))
                continue
            # la page prend les mesures de homr ; une portée sans partenaire chez homr se tait
            cle0 = ms[s].getContextByClass(m21c.Clef)
            apres = (ms[e].getContextByClass(key.KeySignature), ms[e].getContextByClass(meter.TimeSignature)) \
                if e < len(ms) else None
            nouvelles, ts = [], None
            for r, me in enumerate(grille['mesures']):
                m = stream.Measure()
                if r == 0:
                    if s:
                        m.insert(0, layout.PageLayout(isNew=True))
                    if cle_h is not None or cle0 is not None:
                        m.insert(0, cle_h or copy.deepcopy(cle0))
                    arm = portees[i]['armure'] if i in portees else A['portees'][i]['armure']
                    m.insert(0, key.KeySignature(arm))
                if tuple(me['ts']) != ts:
                    ts = tuple(me['ts'])
                    m.insert(0, meter.TimeSignature(f'{ts[0]}/{ts[1]}'))
                d0 = F(me['debut'])
                _remplit(m, notes or [], d0, d0 + F(me['duree']))
                theor = F(4 * ts[0], ts[1])
                if s == 0 and r == 0 and F(me['duree']) < theor:
                    # levée : sans cela music21 la complète d'un silence de fin à l'écriture
                    m.paddingLeft = float(theor - F(me['duree']))
                nouvelles.append(m)
            if apres:
                if ms[e].keySignature is None and apres[0] is not None:
                    ms[e].insert(0, copy.deepcopy(apres[0]))
                if ms[e].timeSignature is None and apres[1] is not None:
                    ms[e].insert(0, copy.deepcopy(apres[1]))
            for m in ms[s:]:
                p.remove(m)
            for m in nouvelles + ms[e:]:
                p.append(m)
    # liaisons et autres traits qui tenaient à des notes remplacées
    restent = {id(n) for n in sc.recurse().notesAndRests}
    for p in [sc] + parts:
        for sp in list(p.getElementsByClass(spanner.Spanner)):
            if any(id(x) not in restent for x in sp.getSpannedElements()):
                p.remove(sp)
    for p in parts:
        for j, m in enumerate(p.getElementsByClass(stream.Measure)):
            m.number = j + 1
    sortie = out / 'fusion.musicxml'
    try:
        sc.write('musicxml', fp=str(sortie))
    except Exception:  # noqa: BLE001
        # la mise en forme de music21 plante sur certaines mesures (voix absente de la suivante comme dans
        # _assemble, ligatures d'une mesure à 3 temps...) ; sans elle, les durées composées (noire pointée liée à
        # une croche...) doivent être découpées à la main
        for p in parts:
            p.splitAtDurations(recurse=True)
        try:
            sc.write('musicxml', fp=str(sortie), makeNotation=False)
        except Exception:  # noqa: BLE001
            # music21 coupe encore une voix qui déborde vers une mesure qui n'a pas cette voix (KeyError) : on la
            # lui ajoute. En dernier recours seulement : sur le réglage, l'écriture sans mise en forme lit mieux
            for p in parts:
                _voix_suivantes(list(p.getElementsByClass(stream.Measure)))
            sc.write('musicxml', fp=str(sortie))
    return sortie


def _voix_suivantes(mesures):
    """Une voix qui déborde de sa mesure (durée lue plus longue que le chiffrage) est coupée et liée sur la mesure
    suivante par music21 (makeTies), qui y cherche la voix de même numéro : si cette mesure a des voix mais pas
    celle-là (deux voix par portée de homr 465, puis une seule), l'écriture plante (KeyError). On lui ajoute la
    voix, vide ; music21 la complète de silences cachés, que lire_musicxml lit comme invisibles."""
    for m, suivante in zip(mesures, mesures[1:]):
        if not m.hasVoices() or not suivante.hasVoices():
            continue
        fin = m.barDuration.quarterLength
        ids = {v.id for v in suivante.voices}
        for v in m.voices:
            # exactement ce que coupe makeTies : un élément commencé dans la mesure et qui finit après
            coupe = any(e.offset < fin < e.offset + e.quarterLength for e in v.notesAndRests)
            if v.id not in ids and coupe:
                suivante.insert(0, stream.Voice(id=v.id))
                ids.add(v.id)


ETAPES_OMR = {'LOAD': 'chargement', 'BINARY': 'image', 'SCALE': 'échelle', 'GRID': 'portées', 'HEADERS': 'clés',
              'STEM_SEEDS': 'hampes', 'BEAMS': 'ligatures', 'LEDGERS': 'lignes supplémentaires', 'HEADS': 'têtes de notes',
              'STEMS': 'hampes', 'REDUCTION': 'nettoyage', 'CUE_BEAMS': 'petites notes', 'TEXTS': 'paroles',
              'MEASURES': 'mesures', 'CHORDS': 'accords', 'CURVES': 'liaisons', 'SYMBOLS': 'symboles',
              'LINKS': 'liens', 'RHYTHMS': 'rythmes', 'PAGE': 'mise en page'}


def _assemble(fichiers, sortie, illisibles=()):
    """Pages (ou mouvements) reconnues séparément, mises bout à bout portée par portée.

    Chaque page commence par un saut de page, pour que l'affichage suive celui du PDF.
    """
    from music21 import layout, metadata
    base = None
    for page, f in fichiers:
        sc = converter.parse(str(f))
        parts = list(sc.parts)
        for k, p in enumerate(parts):
            ms = list(p.getElementsByClass(stream.Measure))
            if ms and page is not None:
                ms[0].insert(0, layout.PageLayout(isNew=True, pageNumber=page))
        if base is None:
            base = sc
            continue
        bparts = list(base.parts)
        nb = len(bparts[0].getElementsByClass(stream.Measure))
        for k, pb in enumerate(bparts):
            # portées associées par rang ; une portée absente de la page est remplie de silences
            src = parts[k] if k < len(parts) else None
            ref = parts[0]
            for j, m in enumerate(ref.getElementsByClass(stream.Measure)):
                if src is not None:
                    mm = src.getElementsByClass(stream.Measure)[j]
                else:
                    mm = stream.Measure()
                    mm.append(note.Rest(quarterLength=m.barDuration.quarterLength))
                pb.append(mm)
    for p in base.parts:
        for j, m in enumerate(p.getElementsByClass(stream.Measure)):
            m.number = j + 1
    if base.metadata is None:
        base.metadata = metadata.Metadata()
    base.metadata.title = base.metadata.title or ''
    if illisibles:
        base.metadata.addCustom('pages_illisibles', ' '.join(map(str, illisibles)))
    try:
        base.write('musicxml', fp=str(sortie))
    except KeyError:
        # music21 refait les liaisons d'une mesure à l'autre et plante quand une voix d'une page manque à la
        # suivante ; les mesures viennent déjà de MusicXML bien formés, on les écrit telles quelles
        base.write('musicxml', fp=str(sortie), makeNotation=False)
    return sortie


# --- MusicXML ---------------------------------------------------------------------

def _xml_brut(path):
    if path.suffix.lower() == '.mxl':
        with zipfile.ZipFile(path) as z:
            cont = ET.fromstring(z.read('META-INF/container.xml'))
            full = cont.find('.//{*}rootfile').get('full-path')
            return ET.fromstring(z.read(full))
    return ET.parse(path).getroot()


def tempos_joues(path):
    """Tempos de lecture (<sound tempo>) : [(index de mesure, position en noires, qpm)].

    C'est ce que joue réellement le logiciel d'édition, plus fiable que le texte
    (« Maestoso », modulations métriques...).
    """
    root = _xml_brut(path)
    part = root.find('part')
    if part is None:
        return []
    div, out = 1, []
    for i, m in enumerate(part.findall('measure')):
        pos = F(0)
        for el in m:
            if el.tag == 'attributes':
                div = _divisions(el, div)
            for s in ([el] if el.tag == 'sound' else el.findall('.//sound')):
                if s.get('tempo'):
                    try:
                        out.append((i, pos, float(s.get('tempo'))))
                    except ValueError:
                        pass
            if el.tag == 'note' and el.find('chord') is None and el.find('duration') is not None:
                pos += F(int(el.find('duration').text), div)
            elif el.tag == 'backup':
                pos -= F(int(el.find('duration').text), div)
            elif el.tag == 'forward':
                pos += F(int(el.find('duration').text), div)
    return out


def indications_jouees(path):
    """Ce que le fichier écrit sans le jouer, utile aux changements de tempo progressifs (module agogique) : textes
    de direction (<words> : « rit. », « a tempo »), fins de leurs traits (<dashes type="stop">), doubles barres et
    barres finales. [(index de mesure, position en noires ou None = fin de la mesure, genre, valeur)], toutes
    portées confondues."""
    root = _xml_brut(path)
    out = set()
    for part in root.findall('part'):
        div = 1
        for i, m in enumerate(part.findall('measure')):
            pos = F(0)
            for el in m:
                if el.tag == 'attributes':
                    div = _divisions(el, div)
                elif el.tag == 'direction':
                    p = pos
                    off = el.find('offset')
                    if off is not None and off.text:
                        try:
                            p += F(off.text.strip()) / div
                        except ValueError:
                            pass
                    for dt in el.findall('direction-type'):
                        for w in dt.findall('words'):
                            if w.text and w.text.strip():
                                out.add((i, p, 'texte', ' '.join(w.text.split())))
                        for d in dt.findall('dashes'):
                            if d.get('type') == 'stop':
                                out.add((i, p, 'tirets', 'stop'))
                elif el.tag == 'barline' and el.get('location', 'right') == 'right':
                    st = el.find('bar-style')
                    if st is not None and st.text in ('light-light', 'light-heavy', 'heavy-heavy'):
                        out.add((i, None, 'barre', True))
                if el.tag == 'note' and el.find('chord') is None and el.find('duration') is not None:
                    pos += F(int(el.find('duration').text), div)
                elif el.tag == 'backup':
                    pos -= F(int(el.find('duration').text), div)
                elif el.tag == 'forward':
                    pos += F(int(el.find('duration').text), div)
    return sorted(out, key=lambda x: (x[0], -1 if x[1] is None else x[1], x[2], str(x[3])))


def ordre_reprises(part, alertes):
    """Ordre de lecture des mesures (indices d'origine) une fois les reprises développées."""
    n = len(part.getElementsByClass(stream.Measure))
    try:
        p = copy.deepcopy(part)
        for i, m in enumerate(p.getElementsByClass(stream.Measure)):
            m.number = i + 1
            m.numberSuffix = None
        ex = repeat.Expander(p)
        if not ex.isExpandable():
            if p.recurse().getElementsByClass((bar.Repeat, repeat.RepeatExpression)).first() is not None:
                alertes.append({'mesure': None, 'portee': None,
                                'texte': 'Reprises incohérentes : partition lue sans développer les reprises.'})
            return list(range(n))
        out = ex.process()
        return [m.number - 1 for m in out.getElementsByClass(stream.Measure)]
    except Exception as e:  # noqa: BLE001 - une reprise mal formée ne doit pas bloquer la lecture
        alertes.append({'mesure': None, 'portee': None, 'texte': f'Reprises non développées ({e}).'})
        return list(range(n))


def _contenu_mesure(m):
    """Notes et silences d'une mesure, positions relatives au début de la mesure."""
    evts = []
    accord = [0]

    def walk(cont, vid, base):
        for el in cont.notesAndRests:
            if isinstance(el, harmony.ChordSymbol) or el.duration.isGrace or el.quarterLength == 0:
                continue
            on, dur = base + q(el.offset), q(el.quarterLength)
            po = any(isinstance(x, expressions.Fermata) for x in el.expressions)
            if el.isRest:
                evts.append({'k': 'r', 't': on, 'dur': dur, 'voix': vid, 'po': po,
                             'visible': not el.style.hideObjectOnPrint})
                continue
            if getattr(el, 'isUnpitched', False) or not hasattr(el, 'pitches'):
                continue
            paroles = {}
            for ly in el.lyrics:
                if ly.text:
                    paroles[int(ly.number or 1)] = {'texte': ly.text, 'syl': ly.syllabic or 'single'}
            accord[0] += 1
            membres = el.notes if isinstance(el, chord.Chord) else [el]
            for nn in membres:
                if not isinstance(nn, note.Note) or getattr(nn, 'isUnpitched', False):
                    continue
                tie = nn.tie.type if nn.tie is not None else (el.tie.type if el.tie is not None else None)
                evts.append({'k': 'n', 't': on, 'dur': dur, 'pitch': nn.pitch.midi, 'voix': vid,
                             'accord': accord[0], 'paroles': paroles, 'po': po, 'lie': tie})

    if m.voices:
        for v in m.voices:
            walk(v, str(v.id), q(v.offset))
    walk(m, '1', F(0))
    return evts


def _cle(part):
    c = part.recurse().getElementsByClass(m21clef.Clef).first()
    if c is None:
        return 'G'
    s = c.sign or 'G'
    if c.octaveChange == -1:
        s += '8b'
    return s


def lire_musicxml(path, source, reprises=True):
    path = Path(path)
    try:
        sc = converter.parse(str(path))
    except Exception as e:  # noqa: BLE001
        raise ErreurLecture(f'Fichier MusicXML illisible : {e}') from e
    alertes = []
    parts = list(sc.parts)
    if not parts:
        raise ErreurLecture('La partition ne contient aucune portée.')
    mlists = [list(p.getElementsByClass(stream.Measure)) for p in parts]
    nm = max(len(x) for x in mlists)

    # mesures d'origine : chiffrage et durée réelle (anacrouse, dernière mesure incomplète)
    ts, longueurs, nums = [], [], []
    cur = (4, 4)
    for i in range(nm):
        m0 = mlists[0][i] if i < len(mlists[0]) else None
        if m0 is not None and m0.timeSignature is not None:
            cur = (m0.timeSignature.numerator, m0.timeSignature.denominator)
        ts.append(cur)
        theor = F(4 * cur[0], cur[1])
        reel = max((q(ml[i].highestTime) for ml in mlists if i < len(ml)), default=F(0))
        longueurs.append(reel if 0 < reel else theor)
        nums.append(f'{m0.number}{m0.numberSuffix or ""}' if m0 is not None else str(i + 1))

    ordre = ordre_reprises(parts[0], alertes) if reprises else list(range(nm))
    pages, systemes = _pages_systemes(mlists[0])
    mesures, t, passages = [], F(0), Counter()
    for i in ordre:
        passages[i] += 1
        mesures.append({'n': len(mesures) + 1, 'num': nums[i], 'orig': i, 'passage': passages[i],
                        'debut': t, 'duree': longueurs[i], 'ts': list(ts[i]),
                        'page': pages[i] if i < len(pages) else None,
                        'sys': systemes[i] if i < len(systemes) else None})
        t += longueurs[i]

    # Fil du temps propre à chaque partie (export capella d'éditions de musique ancienne, barres entre les portées : une
    # note qui enjambe la barre fait déborder sa mesure, la suivante est d'autant plus courte, et pas aux mêmes mesures
    # d'une partie à l'autre). Si les parties qui chantent ont toutes la même durée totale (à une mesure près :
    # dernière incomplète) mais pas les mêmes mesures, chacune garde ses propres débuts de mesure ; les mesures du modèle
    # sont celles de la partie la plus régulière.
    propres = None
    contenus_p = [[_contenu_mesure(m) for m in ml] for ml in mlists]
    # alertes de mesure trop pleine sur la lecture brute (l'arbitre s'en sert pour juger les lecteurs)
    contenus_bruts = contenus_p
    if est_scan(source):
        contenus_p, recalees = recale_mesures(contenus_p, ts)
        # croches doublées (double_croches) : la mesure s'allonge jusqu'au chiffrage si toutes les voix étaient courtes
        for i in range(nm):
            fin = max((_fin(c[i]) for c in contenus_p if i < len(c)), default=F(0))
            if fin > longueurs[i]:
                longueurs[i] = fin
        for i in recalees:
            longueurs[i] = F(4 * ts[i][0], ts[i][1])
            alertes.append({'mesure': nums[i], 'portee': None,
                            'texte': 'voix plus longues que le chiffrage, ramenées à sa durée'})
        for me in mesures:
            me['duree'] = longueurs[me['orig']]
        t = F(0)
        for me in mesures:
            me['debut'] = t
            t += me['duree']
    sonnent = [pi for pi, cs in enumerate(contenus_p) if any(e['k'] == 'n' for c in cs for e in c)]
    lg = [[q(m.highestTime) for m in ml] for ml in mlists]
    totaux_p = [sum(lg[pi]) for pi in sonnent]
    # Pas pour une lecture d'image : ses voix ne débordent pas parce que la gravure enjambe les barres mais parce que
    # des durées sont mal lues ; leur laisser chacune son temps les décalerait l'une par rapport à l'autre (et ferait
    # taire les alertes de mesure dont l'arbitre se sert)
    if not est_scan(source) and ordre == list(range(nm)) and len(sonnent) >= 2 and max(totaux_p) - min(totaux_p) <= F(4 * ts[-1][0], ts[-1][1]) and any(
            len({lg[pi][i] for pi in sonnent if i < len(lg[pi]) and lg[pi][i] > 0}) > 1 for i in range(nm)):
        def reguliere(pi):
            return sum(1 for i, l in enumerate(lg[pi]) if l == F(4 * ts[min(i, nm - 1)][0], ts[min(i, nm - 1)][1]))
        ref = max(sonnent, key=reguliere)
        mesures, t = [], F(0)
        for i, (m, l) in enumerate(zip(mlists[ref], lg[ref])):
            mesures.append({'n': i + 1, 'num': f'{m.number}{m.numberSuffix or ""}', 'orig': i, 'passage': 1,
                            'debut': t, 'duree': l, 'ts': list(ts[min(i, nm - 1)])})
            t += l
        propres = []
        for pi in range(len(parts)):
            debuts, t = [], F(0)
            for l in lg[pi]:
                debuts.append(t)
                t += l
            propres.append(debuts)
        debuts_modele = [me['debut'] for me in mesures]

    # tempos
    tj = defaultdict(list)
    for i, pos, qpm in tempos_joues(path):
        tj[i].append((pos, qpm))
    if not tj:
        for p in parts:
            for mi, m in enumerate(p.getElementsByClass(stream.Measure)):
                for mm in m.recurse().getElementsByClass(m21tempo.MetronomeMark):
                    bpm = mm.getQuarterBPM()
                    if bpm:
                        tj[mi].append((q(mm.offset), float(bpm)))
            if tj:
                break
    tempos = []
    for me in mesures:
        for pos, qpm in sorted(set(tj.get(me['orig'], []))):
            tempos.append({'t': me['debut'] + pos, 'qpm': qpm})
    tempos = _dedoublonne_tempos(tempos)
    par_mesure = defaultdict(list)
    for i, pos, genre, val in indications_jouees(path):
        par_mesure[i].append((pos, genre, val))
    indications = []
    for me in mesures:
        for pos, genre, val in par_mesure.get(me['orig'], []):
            t = me['debut'] + (me['duree'] if pos is None else min(max(pos, F(0)), me['duree']))
            indications.append({'t': t, genre: val})

    # portées
    noms = Counter()
    portees = []
    for pi, p in enumerate(parts):
        nom = (p.partName or (p.getInstrument().instrumentName if p.getInstrument() else None) or f'Portée {pi+1}')
        nom = nom.strip()
        noms[nom] += 1
        contenus = contenus_p[pi]
        notes, silences = [], []
        if propres is not None:
            for i, c in enumerate(contenus):
                for ev in c:
                    t = propres[pi][i] + ev['t']
                    n = max(1, bisect.bisect_right(debuts_modele, t))
                    e = dict(ev, t=t, mesure=n, passage=1)
                    (silences if e.pop('k') == 'r' else notes).append(e)
        for me in (mesures if propres is None else []):
            i = me['orig']
            if i >= len(contenus):
                continue
            for ev in contenus[i]:
                e = dict(ev, t=me['debut'] + ev['t'], mesure=me['n'], passage=me['passage'])
                if e.pop('k') == 'r':
                    silences.append(e)
                else:
                    notes.append(e)
            _verifie_mesure(contenus_bruts[pi][i], me, longueurs[i], F(4 * ts[i][0], ts[i][1]), pi, alertes,
                            premiere=i == 0, derniere=i == nm - 1)
        notes = _fusionne_liaisons(notes)
        textes = _textes_portee(mlists[pi], mesures, None if propres is None else propres[pi])
        armures = []
        for m in mlists[pi]:
            if m.keySignature is not None:
                armures.append(m.keySignature.sharps)
        portees.append({'nom': nom, 'cle': _cle(p), 'armure': armures[0] if armures else 0,
                        'notes': notes, 'silences': silences, 'instrument': (p.getInstrument().instrumentName
                                                                              if p.getInstrument() else '') or '',
                        'textes': textes})
    if source == 'omr' and _partie_unique_homr(path):
        _separe_systemes(portees, mesures, _systemes(mlists[0]), alertes)
        for po in portees[len(parts):]:  # portées ajoutées : leur nom compte aussi pour les distinguer
            noms[po['nom']] += 1
    # deux portées d'une même partie (piano...) : on les distingue
    vus = Counter()
    for po in portees:
        if noms[po['nom']] > 1:
            vus[po['nom']] += 1
            po['nom'] = f"{po['nom']} ({vus[po['nom']]})"

    titre = (sc.metadata.title if sc.metadata and sc.metadata.title else None) or path.stem
    # dédoublonne les alertes de mesures répétées
    seen, uniq = set(), []
    for a in alertes:
        k = (a['mesure'], a['portee'], a['texte'])
        if k not in seen:
            seen.add(k)
            uniq.append(a)
    if not tempos:
        tempos = metronome.par_les_mots(indications)
    part = {'titre': titre, 'source': source, 'mesures': mesures, 'tempos': tempos, 'portees': portees,
            'alertes': uniq, 'reprises': ordre != list(range(nm)), 'indications': indications}
    # « bouche fermée », vocalises ; textes d'un scan lus par la reconnaissance de caractères : comparés avec une marge
    fredonne.applique(part, flou='optique' in source or source == 'omr')
    return agogique.applique(part)


def _textes_portee(mesures_partie, mesures, debuts_propres=None):
    """Textes écrits sur une portée (<words>, music21 TextExpression) : [{t, texte}] aux temps de lecture (une mesure
    reprise donne un texte par passage)."""
    par_mesure = defaultdict(list)
    for i, m in enumerate(mesures_partie):
        for te in m.recurse().getElementsByClass(expressions.TextExpression):
            if te.content and te.content.strip():
                par_mesure[i].append((q(te.getOffsetInHierarchy(m)), ' '.join(te.content.split())))
    if debuts_propres is not None:
        return [{'t': debuts_propres[i] + o, 'texte': c} for i, lst in par_mesure.items()
                if i < len(debuts_propres) for o, c in lst]
    return [{'t': me['debut'] + o, 'texte': c} for me in mesures for o, c in par_mesure.get(me['orig'], [])]


def _partie_unique_homr(path):
    """MusicXML écrit par homr avec une seule partie (toutes les portées du système le plus fourni). Quand homr
    en écrit plusieurs, c'est qu'il n'a pas réuni les mêmes portées d'un système à l'autre (accolade vue dans un
    système et pas dans les autres) : la musique ne change pas de forme, _separe_systemes n'a pas à s'en mêler."""
    try:
        texte = Path(path).read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return False
    return '<software>homr' in texte[:4000] and len(re.findall(r'<part\s+id=', texte)) == 1


def _systemes(mesures_partie):
    """Rang du système de chaque mesure (dans l'ordre écrit), d'après les sauts de système et de page."""
    from music21 import layout
    rangs, s = [], -1
    for i, m in enumerate(mesures_partie):
        sauts = list(m.getElementsByClass(layout.SystemLayout)) + list(m.getElementsByClass(layout.PageLayout))
        if i == 0 or any(x.isNew for x in sauts):
            s += 1
        rangs.append(s)
    return rangs


def _pages_systemes(mesures_partie):
    """(page, rang du système) de chaque mesure écrite, d'après les sauts de page et de système du MusicXML (page 1 et
    système 0 sans aucun saut). Sert à placer les titres de parties (module parties)."""
    from music21 import layout
    pages, systemes, pg, s = [], [], 1, -1
    for i, m in enumerate(mesures_partie):
        sauts_p = [x for x in m.getElementsByClass(layout.PageLayout) if x.isNew]
        sauts_s = [x for x in m.getElementsByClass(layout.SystemLayout) if x.isNew]
        if i and sauts_p:
            pg = next((x.pageNumber for x in sauts_p if x.pageNumber), pg + 1)
        if i == 0 or sauts_p or sauts_s:
            s += 1
        pages.append(pg)
        systemes.append(s)
    return pages, systemes


def _separe_systemes(portees, mesures, systemes, alertes):
    """homr écrit une seule partie, avec autant de portées que le système le plus fourni. Dans un système où une
    portée n'est pas dessinée (couplets ou soliste sur une portée après un refrain sur deux), il met les portées
    présentes à la place de celles du haut, si bien que les couplets rejoignent les sopranes et altos. Comme le
    lecteur vectoriel et regroupe_parties pour Audiveris, chaque portée d'un tel système devient une portée à part
    (une par place dans le système réduit), à partir du premier système complet : avant lui, une introduction sur
    moins de portées reste à sa place (le lecteur vectoriel la rattache au pupitre de même clé). Une portée est
    dessinée dans un système si elle y a au moins une note ou un silence (homr écrit les silences d'une portée
    muette). Modifie portees et alertes."""
    k = len(portees)
    if k < 2:
        return
    sys_de = {me['n']: systemes[me['orig']] for me in mesures if me['orig'] < len(systemes)}
    presentes = defaultdict(set)
    for j, po in enumerate(portees):
        for e in po['notes'] + po['silences']:
            if e['mesure'] in sys_de:
                presentes[sys_de[e['mesure']]].add(j)
    complets = [s for s, pres in presentes.items() if len(pres) == k]
    if not complets:
        return
    reduits = {s: sorted(pres) for s, pres in presentes.items() if s > min(complets) and len(pres) < k}
    if not reduits:
        return
    places = sorted({(len(pres), r) for pres in reduits.values() for r in range(len(pres))})
    nouvelle = {place: k + i for i, place in enumerate(places)}
    deplace = {}  # (portée d'origine, système) -> nouvelle portée
    origine = {}  # nouvelle portée -> portée d'origine dans son premier système (clé, armure, nom)
    for s in sorted(reduits):
        for r, j in enumerate(reduits[s]):
            deplace[(j, s)] = nouvelle[(len(reduits[s]), r)]
            origine.setdefault(deplace[(j, s)], j)
    ajouts = [dict(portees[origine[n]], notes=[], silences=[]) for n in sorted(origine)]
    for j, po in enumerate(portees):
        for cle in ('notes', 'silences'):
            garde = []
            for e in po[cle]:
                n = deplace.get((j, sys_de.get(e['mesure'])))
                (ajouts[n - k][cle] if n is not None else garde).append(e)
            po[cle] = garde
    portees.extend(ajouts)
    sys_de_num = {me['num']: systemes[me['orig']] for me in mesures if me['orig'] < len(systemes)}
    for a in alertes:  # les alertes nomment la mesure par son numéro écrit
        n = deplace.get((a.get('portee'), sys_de_num.get(a.get('mesure'))))
        if n is not None:
            a['portee'] = n


def _dedoublonne_tempos(tempos):
    out = []
    for x in sorted(tempos, key=lambda x: x['t']):
        if out and out[-1]['t'] == x['t']:
            out[-1] = x
        elif not out or out[-1]['qpm'] != x['qpm']:
            out.append(x)
    return out


def est_scan(source):
    """Lecture d'une image (Audiveris, homr, fusion de l'arbitre) : ses durées ne sont pas sûres."""
    return source == 'omr' or 'reconnaissance optique' in source


def _fin(evts):
    return max((e['t'] + e['dur'] for e in evts), default=F(0))


def recale_mesures(contenus_p, ts):
    """Mesures trop longues d'une lecture d'image. La durée d'une mesure du modèle est celle de sa portée la plus
    longue : une seule voix qui déborde du chiffrage (noire lue blanche, silence en trop, pause comptée sur la
    mesure trop longue) allonge la mesure pour toutes et les voix justes reçoivent un silence qui n'est pas écrit.
    Si une portée remplit exactement le chiffrage (notes ou pause), c'est lui qui vaut : les portées plus longues y sont
    ramenées (recale_voix). Si aucune ne le remplit (changement de chiffrage non lu ?), la mesure reste telle quelle.
    Renvoie (contenus recalés, rangs des mesures recalées)."""
    if CROCHES_DOUBLEES:
        contenus_p = [[double_croches(c, F(4 * ts[i][0], ts[i][1])) for i, c in enumerate(cs)] for cs in contenus_p]
    out = [list(c) for c in contenus_p]
    recalees = []
    for i in range(max((len(c) for c in contenus_p), default=0)):
        theor = F(4 * ts[i][0], ts[i][1])
        fins = [(pi, _fin(c[i])) for pi, c in enumerate(contenus_p) if i < len(c)]
        if not fins or max(f for _, f in fins) <= theor:
            continue
        if not any(f == theor for _, f in fins):
            continue
        for pi, f in fins:
            if f > theor:
                out[pi][i] = recale_voix(contenus_p[pi][i], theor)
        recalees.append(i)
    return out, recalees


CROCHES_DOUBLEES = True


def double_croches(evts, theor):
    """Croches lues comme des doubles croches (homr compte une barre de ligature de trop, surtout sur les vrais scans) :
    la voix ne remplit pas sa mesure, et il lui manque exactement la durée de ses doubles croches (ou plus brèves).
    Elles sont alors doublées et ce qui les suit est reculé d'autant. Seulement si la voix a d'autres notes (une
    anacrouse de doubles croches n'est pas touchée) et si le manque est exactement comblé."""
    par_voix = defaultdict(list)
    for e in evts:
        par_voix[e['voix']].append(e)
    out = []
    for v, es in par_voix.items():
        fin = _fin(es)
        attaques = sorted({e['t'] for e in es})
        breves = [t for t in attaques if all(e['k'] == 'n' and e['dur'] <= F(1, 4) for e in es if e['t'] == t)]
        duree = {t: max(e['dur'] for e in es if e['t'] == t) for t in attaques}
        # (essayé : la voix déborde parce qu'une noire est aussi lue blanche, doubler les brèves et réduire de moitié la
        # note la plus longue ; recul sur les faux scans du réglage, écarté)
        if breves and len(breves) < len(attaques) and sum(duree[t] for t in breves) == theor - fin:
            decale, d = {}, F(0)
            for t in attaques:
                decale[t] = d
                if t in breves:
                    d += duree[t]
            es = [dict(e, t=e['t'] + decale[e['t']], dur=e['dur'] * 2 if e['t'] in breves else e['dur']) for e in es]
        out += es
    return sorted(out, key=lambda e: (e['t'], str(e['voix'])))


def recale_voix(evts, theor):
    """Contenu d'une mesure ramené à la durée theor, voix par voix, du moins au plus coûteux : (1) silences de la
    fin raccourcis ; (2) la note la plus longue (la dernière à égalité) réduite au plus de moitié, les suivantes
    avancées d'autant (une noire lue blanche est l'erreur de durée la plus courante des lecteurs) ; (3) silences
    intérieurs enlevés, de la fin vers le début ; (4) ce qui dépasse encore est coupé."""
    par_voix = defaultdict(list)
    for e in evts:
        par_voix[e['voix']].append(dict(e))
    out = []
    for v, es in par_voix.items():
        groupes = defaultdict(list)
        for e in es:
            groupes[e['t']].append(e)
        g = [[t, max(e['dur'] for e in x), x] for t, x in sorted(groupes.items())]

        def fin():
            return max((a + d for a, d, _ in g), default=F(0))

        def silence(x):
            return all(e['k'] == 'r' for e in x[2])

        def raccourcit(k, delta):
            a = g[k][0]
            g[k][1] -= delta
            for x in g:
                if x[0] > a:
                    x[0] -= delta
            if g[k][1] <= 0:
                del g[k]

        while fin() > theor and g and silence(g[-1]) and g[-1][0] + g[-1][1] == fin():
            raccourcit(len(g) - 1, min(fin() - theor, g[-1][1]))
        while fin() > theor:
            notes = [k for k, x in enumerate(g) if not silence(x) and x[1] >= F(1, 2)]
            if not notes:
                break
            k = max(notes, key=lambda k: (g[k][1], k))
            raccourcit(k, min(g[k][1] / 2, fin() - theor))
        while fin() > theor:
            interieurs = [k for k, x in enumerate(g) if silence(x)]
            if not interieurs:
                break
            raccourcit(interieurs[-1], min(g[interieurs[-1]][1], fin() - theor))
        for a, d, x in g:
            if a >= theor:
                continue
            d = min(d, theor - a)
            out += [dict(e, t=a, dur=min(e['dur'], d)) for e in x]
    return sorted(out, key=lambda e: (e['t'], str(e['voix'])))


def _verifie_mesure(evts, me, longueur, theor, pi, alertes, premiere, derniere):
    """Signale une voix qui déborde ou ne remplit pas sa mesure (fréquent après reconnaissance optique)."""
    par_voix = defaultdict(F)
    vus = set()
    for e in evts:
        k = (e['voix'], e['t'], e.get('accord'))
        if k in vus:
            continue
        vus.add(k)
        par_voix[e['voix']] = max(par_voix[e['voix']], e['t'] + e['dur'])
    for v, fin in par_voix.items():
        if fin > theor:
            alertes.append({'mesure': me['num'], 'portee': pi,
                            'texte': f'voix {v} : mesure trop pleine ({float(fin):g} temps pour {float(theor):g})'})
        elif v == '1' and fin < theor and not (premiere or derniere):
            alertes.append({'mesure': me['num'], 'portee': pi,
                            'texte': f'mesure incomplète ({float(fin):g} temps sur {float(theor):g})'})


def _fusionne_liaisons(notes):
    """Une note liée à la suivante (même hauteur, même voix) devient une seule note longue."""
    notes = sorted(notes, key=lambda n: (n['t'], n['voix'], -n['pitch']))
    ouvertes = {}  # (voix, pitch) -> note en cours de liaison
    out = []
    for n in notes:
        k = (n['voix'], n['pitch'])
        prev = ouvertes.get(k)
        # la note d'arrivée doit elle-même être liée : après une 1re fin, la 2e fin ne l'est pas
        if prev is not None and prev['t'] + prev['dur'] == n['t'] and n['lie'] in ('stop', 'continue') \
                and not n['paroles']:
            prev['dur'] += n['dur']
            prev['po'] = prev['po'] or n['po']
            if n['lie'] in ('continue', 'start'):
                continue
            del ouvertes[k]
            continue
        ouvertes.pop(k, None)
        n = dict(n)
        out.append(n)
        if n['lie'] in ('start', 'continue'):
            ouvertes[k] = n
    for n in out:
        n.pop('lie', None)
    return out


# --- PDF vectoriel (MuseScore) ------------------------------------------------------

def lire_pdf_vectoriel(path):
    from . import pdf_vectoriel
    r = pdf_vectoriel.parse(str(path))
    mesures = [{'n': m['n'], 'num': str(m['n']), 'orig': i, 'passage': 1, 'debut': F(m['start']),
                'duree': F(m['len']), 'ts': m['ts'], 'page': m['page'], 'ytop': m['ytop']}
               for i, m in enumerate(r['measures'])]
    alertes = []
    for w in r['warnings']:
        mm = re.search(r'mesure (\d+)', w)
        alertes.append({'mesure': mm.group(1) if mm else None, 'portee': None, 'texte': w})
    alertes.append({'mesure': None, 'portee': None,
                    'texte': 'Lecture PDF : les reprises ne sont pas développées et seuls les tempos chiffrés '
                             '(♩ = 90) sont lus ; vérifie le tempo à l’étape 3.'})
    noms, tempos = _pdf_noms_tempos(path, len(r['parts']), r['measures'], mesures)
    portees = []
    for k, p in enumerate(r['parts']):
        syl = {}
        prev = False
        for ly in p['lyrics']:
            s = ('middle' if prev else 'begin') if ly['hyph'] else ('end' if prev else 'single')
            syl[F(ly['on'])] = {'texte': ly['text'], 'syl': s}
            prev = ly['hyph']
        notes = []
        accords = {}
        for n in p['notes']:
            t = F(n['on'])
            accords.setdefault(t, len(accords) + 1)
            notes.append({'t': t, 'dur': F(n['dur']), 'pitch': n['pitch'], 'voix': '1', 'accord': accords[t],
                          'paroles': {1: syl[t]} if t in syl else {}, 'po': False, 'mesure': n['m'],
                          'passage': 1})
        ps = sorted(n['pitch'] for n in notes) or [60]
        med = ps[len(ps) // 2]
        portees.append({'nom': noms[k] or f'Portée {k+1}', 'cle': 'F' if med < 55 else 'G', 'armure': 0,
                        'notes': notes, 'silences': [], 'instrument': ''})
    return {'titre': Path(path).stem, 'source': 'PDF MuseScore', 'mesures': mesures, 'tempos': tempos,
            'portees': portees, 'alertes': alertes, 'reprises': False}


FIGURES_MET = {0xECA2: 4, 0xECA3: 2, 0xECA4: 2, 0xECA5: 1, 0xECA6: 1, 0xECA7: 0.5, 0xECA8: 0.5,
               0xECA9: 0.25, 0xECAA: 0.25}


def _pdf_noms_tempos(path, nportees, mes_pdf, mesures):
    """Noms des portées (à gauche du premier système) et indications « ♩ = 90 » du PDF."""
    import pymupdf
    from . import pdf_vectoriel as pv
    doc = pymupdf.open(str(path))
    noms = [None] * nportees
    page = doc[0]
    staves = pv.find_staves(pv.load_page(page)[2])[:nportees]
    mots = page.get_text('words')
    for k, st in enumerate(staves):
        w = [m for m in mots if m[2] < st.x0 - 1 and st.top - st.sp < (m[1] + m[3]) / 2 < st.bottom + st.sp]
        if w:
            noms[k] = ' '.join(m[4] for m in sorted(w, key=lambda m: m[0]))
    tempos = []
    for pno, page in enumerate(doc):
        figs = []
        for t in page.get_texttrace():
            if 'Leland' in t['font']:
                for c in t['chars']:
                    if c[0] in FIGURES_MET or c[0] == 0xECB7:
                        figs.append((c[0], c[2][0], c[2][1]))
        if not figs:
            continue
        spans = []
        for b in page.get_text('rawdict')['blocks']:
            for ln in b.get('lines', []):
                for sp in ln['spans']:
                    spans.append((''.join(ch['c'] for ch in sp['chars']), sp['origin'][0], sp['origin'][1]))
        for code, x, y in figs:
            if code not in FIGURES_MET:
                continue
            unite = FIGURES_MET[code]
            if any(c == 0xECB7 and 0 < x2 - x < 12 and abs(y2 - y) < 3 for c, x2, y2 in figs):
                unite *= 1.5
            txt = ' '.join(t for t, x2, y2 in sorted(spans, key=lambda s: s[1]) if 0 < x2 - x < 45 and abs(y2 - y) < 3)
            mm = re.match(r'\s*=\s*(\d+(?:[.,]\d+)?)', txt.replace('\xa0', ' '))
            if not mm:
                continue
            qpm = float(mm.group(1).replace(',', '.')) * unite
            # mesure : celle du système situé juste sous l'indication, à la même abscisse
            cand = [m for m in mes_pdf if m['page'] == pno + 1 and m['ytop'] > y and m['ytop'] - y < 80]
            if not cand:
                continue
            ytop = min(m['ytop'] for m in cand)
            sys_m = [m for m in cand if m['ytop'] == ytop]
            m = next((m for m in sys_m if m['x'][0] - 15 <= x <= m['x'][1]), sys_m[0])
            tempos.append({'t': mesures[m['n'] - 1]['debut'], 'qpm': qpm})
    return noms, _dedoublonne_tempos(tempos)


# --- regroupement des portées reconnues ------------------------------------------------

def regroupe_parties(src, sortie, livre=None):
    """Recolle les pupitres qu'Audiveris a coupés d'un système à l'autre.

    Avec le livre .omr d'Audiveris : les étiquettes écrites à gauche des portées (« Soprano », « S », « Org. »),
    relues système par système, rangent les portées par pupitre (module etiquettes) ; c'est le cas général.
    Sans étiquettes lisibles :

    Quand les noms changent (« Soprano » au 1er système, « S. » ensuite), Audiveris crée parfois une
    partie par nom : chacune n'a de vraies mesures que dans ses systèmes, des silences ailleurs. On
    reconstitue une partie par portée en prenant, système par système, la partie réellement dessinée
    (mesures avec une largeur ou des notes placées). Écrit un MusicXML non compressé.
    """
    import copy
    from . import paroles_scan
    root = _xml_brut(Path(src))
    repare_divisions(root)
    if livre is not None and _par_etiquettes(root, livre):
        repare_cles(root)
        paroles_depuis_textes(root)
        paroles_scan.renumerote_couplets(root)
        ET.ElementTree(root).write(sortie, encoding='utf-8', xml_declaration=True)
        return Path(sortie)
    plist = root.find('part-list')
    # seules des parties de même forme (même nombre de portées) peuvent être les morceaux d'un même
    # pupitre : un chœur à deux portées et les versets d'un soliste sur une portée restent séparés
    formes = {}
    for p in root.findall('part'):
        st = p.find('measure/attributes/staves')
        formes.setdefault(int(st.text) if st is not None else 1, []).append(p)
    parts = max(formes.values(), key=len)
    noms = {sp.get('id'): (sp.findtext('part-name') or '').strip() for sp in plist.findall('score-part')}
    mesures = [p.findall('measure') for p in parts]
    nm = min(len(m) for m in mesures)

    def reelle(m):
        return m.get('width') is not None or any(n.get('default-x') for n in m.findall('note'))
    actives = [[i for i in range(len(parts)) if reelle(mesures[i][j])] for j in range(nm)]
    k = max((len(a) for a in actives), default=0)
    if k == 0 or k == len(parts):
        repare_cles(root)
        paroles_depuis_textes(root)
        paroles_scan.renumerote_couplets(root)
        ET.ElementTree(root).write(sortie, encoding='utf-8', xml_declaration=True)
        return Path(sortie)

    def norm(s):
        return re.sub(r'[^a-zà-ÿ]', '', s.lower())

    def cle(i, j):
        c = None
        for m in mesures[i][:j + 1]:
            s = m.find('attributes/clef/sign')
            if s is not None:
                c = s.text
        return c
    # cases : définies par le premier système complet
    j0 = next(j for j in range(nm) if len(actives[j]) == k)
    cases = [{'noms': {norm(noms[parts[i].get('id')])}, 'cle': cle(i, j0)} for i in actives[j0]]
    from itertools import combinations
    choix = []
    for j in range(nm):
        a = actives[j]
        if len(a) == k or not a:
            affect = list(range(len(a)))
        else:
            # portées cachées dans ce système : on associe en gardant l'ordre, au mieux des noms et des clés
            def score(i, c):
                n = norm(noms[parts[i].get('id')])
                s = 2 if n and any(x and (x.startswith(n) or n.startswith(x)) for x in cases[c]['noms']) else 0
                return s + (1 if cle(i, j) == cases[c]['cle'] else 0)
            affect = list(max(combinations(range(k), len(a)), key=lambda cs: sum(score(i, c) for i, c in zip(a, cs))))
        ligne = [None] * k
        for i, c in zip(a, affect):
            ligne[c] = i
            cases[c]['noms'].add(norm(noms[parts[i].get('id')]))
        choix.append(ligne)
    # nouvelles parties
    nouvelles = []
    for c in range(k):
        np_ = ET.Element('part', id=f'R{c + 1}')
        courant = {}  # armure, chiffrage et clé en vigueur dans la partie reconstituée
        prec = None
        for j in range(nm):
            i = choix[j][c]
            if i is None:
                i = prec if prec is not None else next(x for x in range(len(parts)) if x in actives[j0])
            m = copy.deepcopy(mesures[i][j])
            if i != prec:
                # changement de partie source : divisions de la source (les durées y sont exprimées),
                # armure, chiffrage et clé de la partie reconstituée
                attrs = dict(courant)
                src_attrs = _attributs_courants(mesures[i][:j])
                if 'divisions' in src_attrs:
                    attrs['divisions'] = src_attrs['divisions']
                a = m.find('attributes')
                if a is None:
                    a = ET.Element('attributes')
                    pos = sum(1 for x in m if x.tag == 'print')
                    m.insert(pos, a)
                for tag in ('divisions', 'key', 'time', 'clef'):
                    if a.find(tag) is None and tag in attrs:
                        ordre = ['divisions', 'key', 'time', 'staves', 'clef']
                        p = sum(1 for x in a if x.tag in ordre and ordre.index(x.tag) < ordre.index(tag))
                        a.insert(p, copy.deepcopy(attrs[tag]))
            m.set('number', str(j + 1))
            for a in m.findall('attributes'):
                for tag in ('key', 'time', 'clef'):
                    x = a.find(tag)
                    if x is not None:
                        courant[tag] = x
            np_.append(m)
            prec = i
        nouvelles.append(np_)
    ids = {p.get('id') for p in parts}
    sps = [sp for sp in plist.findall('score-part') if sp.get('id') in ids]
    pos_part, pos_sp = list(root).index(parts[0]), list(plist).index(sps[0])
    for p in parts:
        root.remove(p)
    for sp in sps:
        plist.remove(sp)
    for c, np_ in enumerate(nouvelles):
        tous = sorted({noms[parts[i].get('id')] for ligne in choix for i in [ligne[c]] if i is not None},
                      key=lambda n: (n.lower() in ('voice', ''), -len(n)))
        sp = ET.Element('score-part', id=f'R{c + 1}')
        ET.SubElement(sp, 'part-name').text = tous[0] if tous else f'Portée {c + 1}'
        plist.insert(pos_sp + c, sp)
        root.insert(pos_part + c, np_)
    repare_cles(root)
    paroles_depuis_textes(root)
    paroles_scan.renumerote_couplets(root)
    ET.ElementTree(root).write(sortie, encoding='utf-8', xml_declaration=True)
    return Path(sortie)


def _par_etiquettes(root, livre):
    """Range les parties par pupitre d'après les étiquettes des portées (etiquettes.regroupe) ; False si les
    étiquettes ne suffisent pas ou en cas de panne (le MusicXML n'est alors pas touché)."""
    from . import etiquettes
    try:
        systemes = etiquettes.systemes_livre(livre)
    except Exception:  # noqa: BLE001 - livre illisible : rangement par position
        traceback.print_exc()
        return False
    essai = copy.deepcopy(root)
    try:
        if not etiquettes.regroupe(essai, systemes):
            return False
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return False
    root[:] = list(essai)
    return True


def _attributs_courants(mesures):
    out = {}
    for m in mesures:
        for a in m.findall('attributes'):
            for tag in ('divisions', 'key', 'time', 'clef'):
                x = a.find(tag)
                if x is not None:
                    out[tag] = x
    return out


PAS_DIA = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
LIGNE_BAS = {('G', '2'): 4 * 7 + 2, ('F', '4'): 2 * 7 + 4, ('C', '3'): 3 * 7 + 3, ('C', '4'): 3 * 7 + 1,
             ('C', '1'): 3 * 7 + 5}  # note de la ligne du bas de la portée (indice diatonique)


def _relit(mesures, decal, fifths=0, portee=None):
    """Décale de `decal` degrés les notes des mesures (relecture dans une autre clé), armure réappliquée.

    portee : numéro de portée (partie à plusieurs portées) ; None = toutes."""
    for m in mesures:
        k = m.find('attributes/key/fifths')
        if k is not None:
            fifths = int(k.text)
        ordre_k = 'FCGDAEB' if fifths > 0 else 'BEADGCF'
        armure = {x: (1 if fifths > 0 else -1) for x in ordre_k[:abs(fifths)]}
        for n in m.findall('note'):
            p = n.find('pitch')
            if p is None or (portee is not None and (n.findtext('staff') or '1') != portee):
                continue
            dia = int(p.findtext('octave')) * 7 + PAS_DIA.index(p.findtext('step')) + decal
            p.find('step').text = PAS_DIA[dia % 7]
            p.find('octave').text = str(dia // 7)
            alt = {'sharp': 1, 'flat': -1, 'natural': 0, 'double-sharp': 2, 'flat-flat': -2}.get(n.findtext('accidental'))
            if alt is None:
                alt = armure.get(PAS_DIA[dia % 7], 0)
            for x in p.findall('alter'):
                p.remove(x)
            if alt:
                e = ET.Element('alter')
                e.text = str(alt)
                p.insert(1, e)
    return fifths


def _hauteur(n):
    p = n.find('pitch')
    return int(p.findtext('octave')) * 12 + DEMI_TON[p.findtext('step')] + int(float(p.findtext('alter') or 0))


DEMI_TON = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}


def _divisions(attributs, prec):
    """Divisions de la noire d'un <attributes> : la valeur écrite si c'est un entier positif ; Audiveris écrit parfois
    0 (ou rien), on garde alors la valeur précédente de la partie."""
    try:
        d = int(attributs.findtext('divisions') or 0)
    except ValueError:
        d = 0
    return d if d > 0 else prec


def repare_divisions(root):
    """Remplace dans chaque partie un <divisions> à 0, vide ou illisible par la valeur précédente (1 au début) : les
    durées se divisent par lui. Renvoie le nombre de valeurs remplacées."""
    reparees = 0
    for part in root.findall('part'):
        div = 1
        for a in part.iter('attributes'):
            el = a.find('divisions')
            if el is None:
                continue
            nouveau = _divisions(a, div)
            if (el.text or '').strip() != str(nouveau):
                el.text = str(nouveau)
                reparees += 1
            div = nouveau
    return reparees


def repare_cles(root):
    """Clé de fa manquée par Audiveris en tête d'un système : il lit alors ce système en clé de sol
    (notes une douzième trop haut), sans le dire dans le fichier. On repère ces systèmes et on les relit.

    Cas 1 : portée sans clé au début mais avec une clé plus loin : cette clé vaut dès le début.
    Cas 2 : portée en clé de fa dont un système est bien plus aigu que les autres.
    """
    reparees = []
    for part in root.findall('part'):
        ms = part.findall('measure')
        if not ms:
            continue
        if ms[0].find('attributes/clef') is None:
            j = next((j for j, m in enumerate(ms) if m.find('attributes/clef') is not None), None)
            if j is not None:
                c = ms[j].find('attributes/clef')
                cle = (c.findtext('sign'), c.findtext('line'))
                if cle != ('G', '2') and cle in LIGNE_BAS:
                    a = ms[0].find('attributes')
                    if a is None:
                        a = ET.Element('attributes')
                        ms[0].insert(sum(1 for x in ms[0] if x.tag == 'print'), a)
                    ordre = ['divisions', 'key', 'time', 'staves', 'part-symbol', 'instruments', 'clef']
                    a.insert(sum(1 for x in a if x.tag in ordre), copy.deepcopy(c))
                    _relit(ms[:j], LIGNE_BAS[cle] - LIGNE_BAS[('G', '2')])
                    reparees.append((part.get('id'), 1))
        # systèmes : coupés aux sauts de système ou de page
        debuts = [i for i, m in enumerate(ms) if i == 0 or m.find('print[@new-system="yes"]') is not None
                  or m.find('print[@new-page="yes"]') is not None]
        systemes = [ms[a:b] for a, b in zip(debuts, debuts[1:] + [len(ms)])]
        for st in sorted({c.get('number', '1') for c in part.iter('clef')}):
            signes = {c.findtext('sign') for c in part.iter('clef') if c.get('number', '1') == st}
            if signes != {'F'}:
                continue
            med = []
            for sy in systemes:
                hs = [_hauteur(n) for m in sy for n in m.findall('note')
                      if n.find('pitch') is not None and (n.findtext('staff') or '1') == st]
                med.append(float(np.median(hs)) if hs else None)
            connues = sorted(x for x in med if x is not None)
            if len(connues) < 2:
                continue
            bas = connues[len(connues) // 4]
            fifths = 0
            for sy, md in zip(systemes, med):
                if md is not None and md - bas > 14:
                    fifths = _relit(sy, LIGNE_BAS[('F', '4')] - LIGNE_BAS[('G', '2')], fifths, st)
                    reparees.append((part.get('id'), st, sy[0].get('number')))
                else:
                    for m in sy:
                        k = m.find('attributes/key/fifths')
                        if k is not None:
                            fifths = int(k.text)
    return reparees


def paroles_depuis_textes(root):
    """Paroles qu'Audiveris a prises pour du texte ordinaire (fréquent entre les deux portées d'un SATB
    serré) : textes placés sous la portée, redécoupés en syllabes et posés sur les notes qui suivent."""
    poses = 0
    for part in root.findall('part'):
        attaques, textes = [], []  # (mesure, position, ordre, portée, élément)
        div = 1
        for mi, m in enumerate(part.findall('measure')):
            pos, last, k = F(0), F(0), 0
            for el in m:
                k += 1
                if el.tag == 'attributes':
                    div = _divisions(el, div)
                elif el.tag == 'direction':
                    for w in el.findall('direction-type/words'):
                        y = float(w.get('default-y', '0') or 0)
                        t = (w.text or '').strip()
                        if y < -40 and re.search(r'[A-Za-zÀ-ÿ]{2,}', t) and not re.search(r'\d', t):
                            textes.append((mi, pos, k, el.findtext('staff') or '1', t))
                elif el.tag == 'note':
                    if el.find('grace') is not None:
                        continue
                    d = F(int(el.findtext('duration') or 0), div)
                    if el.find('chord') is not None:
                        pos = last
                    elif el.find('rest') is None and not any(t.get('type') == 'stop' for t in el.findall('tie')):
                        attaques.append((mi, pos, k, el.findtext('staff') or '1', el))
                    last = pos
                    pos += d
                elif el.tag == 'backup':
                    pos -= F(int(el.findtext('duration')), div)
                elif el.tag == 'forward':
                    pos += F(int(el.findtext('duration')), div)
        if not textes:
            continue
        # une attaque par instant et par portée : la note la plus haute
        par_instant = {}
        for mi, pos, k, st, el in attaques:
            cle = (st, mi, pos)
            if cle not in par_instant:
                par_instant[cle] = el
        instants = sorted(par_instant)
        textes.sort(key=lambda x: (x[3], x[0], x[1], x[2]))
        lie_avant = {}
        for i, (mi, pos, k, st, t) in enumerate(textes):
            suivant = next(((x[0], x[1]) for x in textes[i + 1:] if x[3] == st), None)
            syl, lie_avant[st] = _syllabes(t, lie_avant.get(st, False))
            cibles = [c for c in instants if c[0] == st and (c[1], c[2]) >= (mi, pos)
                      and (suivant is None or (c[1], c[2]) < suivant)]
            for (txt, lie), c in zip(syl, cibles):
                el = par_instant[c]
                if el.find('lyric') is not None:
                    continue
                ly = ET.SubElement(el, 'lyric', number='1')
                ET.SubElement(ly, 'syllabic').text = lie
                ET.SubElement(ly, 'text').text = txt
                poses += 1
        # les textes transformés en paroles ne doivent plus s'afficher en double
        for m in part.findall('measure'):
            for el in list(m):
                if el.tag == 'direction':
                    ws = el.findall('direction-type/words')
                    if ws and all(float(w.get('default-y', '0') or 0) < -40 and re.search(r'[A-Za-zÀ-ÿ]{2,}', w.text or '')
                                  and not re.search(r'\d', w.text or '') for w in ws):
                        m.remove(el)
    return poses


def _syllabes(texte, prec=False):
    """« Lais- sons-nous en - velop - » -> [(Lais, begin), (sons, middle)...]."""
    jetons = []
    for mot in texte.replace('–', '-').replace('—', '-').split():
        if mot in ('-', '_', '__'):
            if jetons and mot == '-':
                jetons[-1][1] = True
            continue
        mot = mot.strip('_')
        morceaux = mot.split('-')
        for j, x in enumerate(morceaux):
            if x:
                jetons.append([x, j < len(morceaux) - 1])
            elif jetons:
                jetons[-1][1] = True
    out = []
    for x, lie in jetons:
        out.append((x, ('middle' if prec else 'begin') if lie else ('end' if prec else 'single')))
        prec = lie
    return out, prec
