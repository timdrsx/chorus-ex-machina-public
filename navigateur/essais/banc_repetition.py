"""Lecteur de répétition (chantier 11) de bout en bout dans Chrome : le son et la mesure surlignée vont-ils ensemble ?

Un chant de 5 minutes à trois voix est fabriqué, sans synthèse : chaque voix y sonne une note brève au début de chaque
note, donc à des instants connus. L'appli (serveur.py, port libre, dossier de projets temporaire) le sert à un Chrome
sans tête, piloté par banc_repetition.mjs. Mesures :
  - retard ajouté par le MP3 dans chaque voix décodée, au début et à la fin (critère 5 : moins de 1 ms entre les voix) ;
  - écart entre l'attaque entendue et le surlignage de la mesure, au début puis près de la fin après un clic sur la
    partition (critère 4 : moins de 50 ms) ;
  - pistes d'avant le lecteur : « Préparer le lecteur » les complète, puis le lecteur s'ouvre ;
  - boucle : 20 tours, dérive (critère 6 : moins de 5 ms), clics du décompte ; tempo de 50 à 200 % de celui des pistes : durée à 0,5 %,
    hauteur à 10 cents (critère 7) et mesure surlignée ; clavier, choix du passage sur la partition ;
  - enregistrements (MP3) de la page, vitesse normale et lente : la partition et le trait suivent (moins de 50 ms) ;
  - écran du téléphone gardé allumé pendant l'écoute (mélange ou enregistrement), rendu à la pause et en quittant l'étape ;
  - huit voix : elles tiennent toutes ensemble dans le cadre de la partition, portable, grand écran et téléphone ;
  - équilibre des voix, « n'afficher que ma voix », réglages retenus ; erreurs de la page.

    python -X utf8 navigateur/essais/banc_repetition.py [--partie=suivi|boucle|hauteur] [--captures=<dossier>]
        [--sortie=<fichier.json>]     (~1 min 30)

Code de sortie : 0 tout juste, 1 un critère manqué, 2 impossible ici (Node, puppeteer-core ou Chrome absent).
Node : variable NODE, sinon « node ». puppeteer-core : navigateur/node_modules (ou CHORUS_NODE_MODULES).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / 'appli'))
CHROME = os.environ.get('CHROME', 'C:/Program Files/Google/Chrome/Application/chrome.exe')
MODULES = Path(os.environ.get('CHORUS_NODE_MODULES') or RACINE / 'navigateur' / 'node_modules')
MESURES = 74
HUIT = tuple((f'{nom} {k}', pas) for nom, pas in zip(('Soprano', 'Alto', 'Ténor', 'Basse'), 'GECC') for k in (1, 2))
TENU = [False]  # faux chant : notes tenues (pour mesurer la hauteur) au lieu de notes brèves


def partition(mesures=MESURES, voix=(('Soprano', 'G'), ('Alto', 'E'), ('Ténor', 'C'))):
    """Trois voix (ou celles demandées) : levée, deux mesures répétées, puis des rondes (noire à 60, 4/4)."""
    def note(pas, duree, texte):
        genre = {1: 'quarter', 4: 'whole'}[duree]
        return (f'<note><pitch><step>{pas}</step><octave>4</octave></pitch><duration>{duree}</duration><type>{genre}</type>'
                f'<lyric number="1"><syllabic>single</syllabic><text>{texte}</text></lyric></note>')
    noms, parties = [n for n, _ in voix], ''
    for i, pas in enumerate(p for _, p in voix):
        m = [('<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign>'
              '<line>2</line></clef></attributes><direction><direction-type><metronome><beat-unit>quarter</beat-unit>'
              '<per-minute>60</per-minute></metronome></direction-type><sound tempo="60"/></direction>') + note(pas, 1, 'ô')]
        m += [note(pas, 4, 'la') for _ in range(mesures - 3)]
        m[1] = '<barline location="left"><repeat direction="forward"/></barline>' + m[1]
        m[2] += '<barline location="right"><repeat direction="backward"/></barline>'
        parties += f'<part id="P{i + 1}">' + ''.join(
            f'<measure number="{k}"{"" if k else " implicit=" + chr(34) + "yes" + chr(34)}>{x}</measure>'
            for k, x in enumerate(m)) + '</part>'
    liste = ''.join(f'<score-part id="P{i + 1}"><part-name>{n}</part-name></score-part>' for i, n in enumerate(noms))
    return ('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>' + liste + '</part-list>'
            + parties + '</score-partwise>').encode('utf-8')


def faux_chant(taches, tmap, progres=None, coeurs=None, arret=None):
    """Une note brève (attaque franche, 0,25 s) au début de chaque note."""
    from moteur import mixage
    sr, out = mixage.SR, {}
    for k, t in enumerate(taches):
        x = np.zeros(int((tmap.total + 0.5) * sr), np.float32)
        u = np.arange(int(0.25 * sr)) / sr
        s = (np.sin(2 * np.pi * (600 + 250 * k) * u) * np.exp(-u * 12) * 0.5).astype(np.float32)
        for e in t['evts']:
            if e['pitch'] is not None and TENU[0]:
                a, b = int(tmap(e['t']) * sr), int(tmap(e['t'] + e['dur']) * sr)
                v = np.arange(b - a) / sr
                x[a:b] += (0.3 * np.sin(2 * np.pi * 440 * 2 ** ((e['pitch'] - 69) / 12) * v)
                           * np.clip(np.minimum(v, v[-1] - v) / 0.02, 0, 1)).astype(np.float32)
            elif e['pitch'] is not None:
                a = int(round(tmap(e['t']) * sr))
                x[a:a + len(s)] += s
        out[t['nom']] = (t['cle'], x)
    return out


def main():
    node = os.environ.get('NODE') or shutil.which('node')
    manque = [n for n, ok in (('Node', node), ('puppeteer-core', (MODULES / 'puppeteer-core').is_dir()),
                              ('Chrome', Path(CHROME).exists())) if not ok]
    if manque:
        print('Impossible ici : absent, ' + ', '.join(manque))
        return 2
    opt = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    import uvicorn

    import api
    from moteur import projet
    with tempfile.TemporaryDirectory(prefix='banc_repetition_') as d:
        projet.RACINE = Path(d)
        projet.synthese = faux_chant
        lance, api.TACHE = api.TACHE, lambda f: f()
        idents = []
        for titre, n in (('Chant de banc', MESURES), ('Chant vif', 12), ('Chant tenu', 12), ('Chant à huit voix', MESURES), ('Chant ancien', 10)):
            ident = api.appelle('POST', '/api/projets', fichier=(f'{titre}.musicxml', partition(n, HUIT) if 'huit' in titre else partition(n))).json['id']
            P = projet.Projet(ident)
            # « vif » : une mesure par seconde, pour vingt tours de boucle en vingt secondes
            P.maj_reglages({'sorties': ['tutti'], **({'tempos': [{'mesure': 1, 'qpm': 240}], 'vitesses': [1.0, 0.7]} if n == 12 and 'vif' in titre else {})})
            TENU[0] = 'tenu' in titre
            P.generer()
            assert projet.TRAVAUX[ident]['etat'] == 'fini', projet.TRAVAUX[ident]
            idents.append(ident)
        api.TACHE = lance
        # le dernier, comme un projet chanté avant le lecteur : ni fichiers du lecteur, ni mention dans son état
        shutil.rmtree(P.dir / 'pistes' / 'lecteur')
        P.etat['derniere_generation'].pop('lecteur')
        P.sauve()
        projet.TRAVAUX.clear()
        import serveur
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        srv = uvicorn.Server(uvicorn.Config(serveur.app, host='127.0.0.1', port=port, log_level='warning'))
        fil = threading.Thread(target=srv.run, daemon=True)
        fil.start()
        while not srv.started:
            time.sleep(0.05)
        # trois Chrome à la fois (suivi ; boucle et tempo ; hauteur) : le banc tient en 1 min 30
        banc, vif, tenu, huit, ancien = idents
        ps = [subprocess.Popen([node, str(RACINE / 'navigateur' / 'essais' / 'banc_repetition.mjs'), partie,
                                f'http://127.0.0.1:{port}/', a, b, str(MODULES), CHROME, opt.get('captures', ''), huit],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
              for partie, a, b in (('suivi', banc, ancien), ('boucle', vif, ancien), ('hauteur', tenu, vif))
              if opt.get('partie', partie) == partie]
        sorties = [p.communicate(timeout=240) for p in ps]
        srv.should_exit = True
        fil.join(5)
    res, tout = {'criteres': []}, True
    for p, (o, e) in zip(ps, sorties):
        if p.returncode:
            print(o[-3000:], e[-3000:])
            tout = False
        else:
            res['criteres'] += json.loads(o.strip().splitlines()[-1])['criteres']
    if opt.get('sortie'):
        Path(opt['sortie']).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    for nom, valeur, juste in res['criteres']:
        tout &= juste
        print(f"{'ok    ' if juste else 'MANQUÉ'} {nom} : {valeur}")
    return 0 if tout else 1


if __name__ == '__main__':
    sys.exit(main())
