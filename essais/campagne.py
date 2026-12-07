"""Campagne de test sur la base de la chorale : lecture de chaque PDF, puis contrôle de chaque
pupitre par son enregistrement (voir verif_audio.py). Aucune vérification humaine nécessaire.

Usage : python -X utf8 essais/campagne.py liste.json resultats.json
  liste.json : chemins de PDF (les enregistrements sont cherchés dans le même dossier)
"""
import json
import os
import random
import re
import sys
import time
import traceback
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import verif_audio as V  # noqa: E402
from moteur import lecture, lignes  # noqa: E402

PUPITRES = {'Soprano': r'sop', 'Alto': r'alt', 'Ténor': r't[ée]n', 'Basse': r'bas'}
AUDIO = ('.mp3', '.m4a', '.wav', '.opus', '.amr')


def pupitre_audio(nom):
    n = nom.lower()
    for p, motif in PUPITRES.items():
        if re.search(motif, n):
            return p
    return None


def melange(evts, graine=0):
    """Même ligne, hauteurs mélangées : niveau atteint par hasard."""
    rng = random.Random(graine)
    ps = [e['pitch'] for e in evts if e['pitch'] is not None]
    rng.shuffle(ps)
    it = iter(ps)
    return [dict(e, pitch=next(it)) if e['pitch'] is not None else e for e in evts]


def notes_audio(f):
    """Notes d'un enregistrement (verif_audio). Elles ne dépendent pas du moteur : avec CHORUS_CACHE_AUDIO=dossier,
    elles y sont gardées (clé : chemin, taille, date du fichier), ce qui rend les rejeux bien plus rapides."""
    cache = os.environ.get('CHORUS_CACHE_AUDIO')
    if not cache:
        return V.notes_audio(V.yin(V.charge(f)))
    import hashlib
    st = Path(f).stat()
    cle = hashlib.sha1(f'{Path(f).resolve()}|{st.st_size}|{st.st_mtime_ns}'.encode('utf-8')).hexdigest()[:20]
    c = Path(cache) / f'{cle}.json'
    if c.exists():
        return json.loads(c.read_text(encoding='utf-8'))
    notes = V.notes_audio(V.yin(V.charge(f)))
    c.parent.mkdir(parents=True, exist_ok=True)
    tmp = c.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps([int(x) for x in notes]), encoding='utf-8')
    os.replace(tmp, c)
    return notes


def un_chant(pdf, travail):
    pdf = Path(pdf)
    res = {'pdf': str(pdf), 'nom': pdf.stem}
    t = time.time()
    try:
        part = lecture.lire(pdf, travail)
    except Exception as e:  # noqa: BLE001
        res['erreur'] = f'{type(e).__name__}: {e}'
        traceback.print_exc()
        return res
    res['lecture_s'] = round(time.time() - t)
    res['source'] = part['source']
    res['mesures'] = len(part['mesures'])
    st = lignes.structure_auto(part)
    res['structure'] = [(s['nom'], [(p['nom'], p['divisions']) for p in lignes.pupitres_de(s)]) for s in st if s['chante']]
    L = lignes.toutes(part, st)
    res['paroles'] = {k: sum(1 for e in v['evts'] if e.get('texte')) for k, v in L.items()}
    res['voix'] = []
    if not L:
        res['erreur'] = 'aucune portée chantée trouvée'
        return res
    for f in sorted(pdf.parent.iterdir()):
        if f.suffix.lower() not in AUDIO:
            continue
        pu = pupitre_audio(f.stem)
        if pu is None:
            continue
        try:
            notes = notes_audio(f)
        except Exception as e:  # noqa: BLE001
            res['voix'].append({'audio': f.name, 'erreur': str(e)})
            continue
        motif = PUPITRES[pu]
        cand = [k for k in L if re.search(motif, k.lower())]
        nommees = bool(cand)
        cand = cand or list(L)
        scores = {k: V.score(L[k]['evts'], notes)[0] for k in cand}
        meilleure = max(scores, key=scores.get)
        hasard = V.score(melange(L[meilleure]['evts']), notes)[0]
        res['voix'].append({'audio': f.name, 'pupitre': pu, 'ligne': meilleure, 'score': round(scores[meilleure], 3),
                            'hasard': round(hasard, 3), 'nommee': nommees, 'notes_audio': len(notes)})
    return res


if __name__ == '__main__':
    liste = json.load(open(sys.argv[1], encoding='utf-8'))
    sortie = Path(sys.argv[2])
    travail = ICI / 'campagne_travail'
    tous = json.load(open(sortie, encoding='utf-8')) if sortie.exists() else []
    faits = {r['pdf'] for r in tous}
    for i, pdf in enumerate(liste):
        if pdf in faits:
            continue
        d = travail / f'{i:03d}'
        d.mkdir(parents=True, exist_ok=True)
        r = un_chant(pdf, d)
        tous.append(r)
        json.dump(tous, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        v = ' | '.join(f"{x['pupitre'][:3]} {x['score']:.0%} (hasard {x['hasard']:.0%})" for x in r.get('voix', []) if 'score' in x)
        print(f"[{i + 1}/{len(liste)}] {r['nom'][:40]:40s} {r.get('source', r.get('erreur', ''))[:28]:28s} "
              f"{r.get('lecture_s', '-')}s  {v}", flush=True)
