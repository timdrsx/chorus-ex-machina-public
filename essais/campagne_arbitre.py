"""Campagne audio sur de vrais scans : Audiveris seul contre Audiveris + homr + arbitre (lecture._seconde_lecture).

Chaque chant n'est reconnu qu'une fois, avec la seconde lecture ; quand l'arbitre a changé quelque chose
(omr/fusion.musicxml), la note « avant » est recalculée sur omr/lu.musicxml, la lecture d'Audiveris seul.

Usage : python -X utf8 essais/campagne_arbitre.py N [controle]   (N scans tirés au sort parmi ceux qui ont des
        enregistrements, dans le jeu de réglage, ou dans le jeu de contrôle avec « controle »)
"""
import json
import os
import random
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import campagne as C  # noqa: E402
import jeux  # noqa: E402
from moteur import lecture  # noqa: E402

vraie_omr = lecture.omr


def scans(controle):
    O = json.load(open(ICI / 'compare_interligne.json', encoding='utf-8'))
    fs = sorted({o['f'] for o in O if jeux.controle(o['f']) == controle
                 and any(x.lower().endswith(C.AUDIO) for x in os.listdir(os.path.dirname(o['f'])))})
    random.Random(1).shuffle(fs)
    return fs


def resume(r):
    return ' '.join(f"{x['pupitre'][:3]} {x['score']:.0%}" for x in r.get('voix', []) if 'score' in x) \
        or r.get('erreur', '?')[:50]


if __name__ == '__main__':
    n = int(sys.argv[1])
    controle = len(sys.argv) > 2 and sys.argv[2] == 'controle'
    sortie = ICI / ('campagne_arbitre_controle.json' if controle else 'campagne_arbitre.json')
    tous = json.load(open(sortie, encoding='utf-8')) if sortie.exists() else {}
    for i, f in enumerate(scans(controle)[:n]):
        if f in tous:
            continue
        d = ICI / 'campagne_travail' / f"arb{'c' if controle else 'r'}{i:02d}"
        d.mkdir(parents=True, exist_ok=True)
        exclues = []

        def omr_note(*a, **k):
            xml, ex = vraie_omr(*a, **k)
            exclues[:] = ex
            return xml, ex

        lecture.omr = omr_note
        apres = C.un_chant(f, d)
        fusion = (d / 'omr' / 'fusion.musicxml').exists()
        if fusion:
            lu = d / 'omr' / 'lu.musicxml'
            lecture.omr = lambda *a, **k: (lu, list(exclues))
            avant = C.un_chant(f, d)
        else:
            avant = apres
        arb = d / 'omr' / 'arbitre.json'
        tous[f] = {'avant': avant, 'apres': apres, 'fusion': fusion,
                   'arbitre': json.loads(arb.read_text(encoding='utf-8')) if arb.exists() else None}
        json.dump(tous, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
        print(f"[{i + 1}/{n}] {Path(f).stem[:35]:35s} {'FUSION' if fusion else 'inchangé'} avant: {resume(avant)}"
              f"  |  après: {resume(apres)}", flush=True)
