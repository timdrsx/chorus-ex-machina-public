"""Diagnostic du chantier U (réglage seulement) : notes au son de la lecture du moteur et de celle de Claude, pupitre
par pupitre, pour des projets déjà lus par banc_vrais_scans.py avec CHORUS_LECTURE_IA (le dossier « omr » garde les
deux lectures : fusion.musicxml et lecture_ia/lecture_ia.musicxml, et éventuellement lecture_mixte/*.musicxml).

    python -X utf8 essais/diag_lecture_mixte.py <dossier de projets> [nom ...] [--exacte]

Les notes au son favorisent une lecture qui divise les pupitres à tort (le banc garde la meilleure des lignes d'un
pupitre) ou qui met des silences en trop (les phrases, coupées aux silences, s'alignent chacune à part) : sur un scan et
Soleil, la partition exacte elle-même y fait moins bien que le moteur.
--exacte : pour les scans qui ont un PDF numérique du même arrangement (livraisons/G/verite_projets), les notes de
chaque pupitre contre celles de la partition exacte : notes de la ligne exacte retrouvées dans l'ordre (alignement
des hauteurs) moins les notes en trop, sur le nombre de notes exactes ; meilleure ligne lue du même pupitre.
"""
import re
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(ICI))

import banc_vrais_scans as B  # noqa: E402
import jeux  # noqa: E402


def lignes(xml):
    from moteur import lecture, lignes as ml
    part = lecture.lire_musicxml(xml, 'Scan (reconnaissance optique)', True)
    lecture.nettoie_noms_omr(part)
    return part, ml.toutes(part, ml.structure_auto(part), 'auto')


def au_son(L, dossier):
    import campagne as C
    import verif_audio as V
    pistes = {}
    for f in sorted(dossier.iterdir()):
        if f.suffix.lower() in C.AUDIO and C.pupitre_audio(f.stem):
            pistes.setdefault(C.pupitre_audio(f.stem), []).append(f)
    out = {}
    for pu, fs in sorted(pistes.items()):
        notes = []
        for f in fs:
            try:
                notes += B.notes_enregistrement(f)
            except Exception:  # noqa: BLE001
                pass
        if not notes:
            continue
        cand = [k for k in L if re.search(C.PUPITRES[pu], k.lower())] or list(L)
        sc = {k: float(V.score(L[k]['evts'], notes)[0]) for k in cand}
        k = max(sc, key=sc.get) if sc else None
        out[pu] = (round(sc[k], 4) if k else 0.0, k)
    return out


def exacte(L, vrai):
    """{pupitre: (justes, en trop, notes exactes)} des lignes lues L contre les lignes exactes."""
    import campagne as C
    from moteur import arbitre
    out = {}
    for nom, x in vrai.items():
        pu = next((p for p, motif in C.PUPITRES.items() if re.search(motif, nom.lower())), None)
        if pu is None:
            continue
        v = [e['pitch'] for e in x['evts'] if e['pitch'] is not None]
        best = None
        for k in [k for k in L if re.search(C.PUPITRES[pu], k.lower())] or list(L):
            lu = [e['pitch'] for e in L[k]['evts'] if e['pitch'] is not None]
            j = sum(a is not None for a in arbitre.aligne(v, lu))
            s = (j - max(0, len(lu) - j), j, len(lu) - j)
            best = max(best or s, s)
        r = out.setdefault(pu, [0, 0, 0])
        r[0] += best[1]
        r[1] += max(0, best[2])
        r[2] += len(v)
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    dossier, noms = Path(args[0]), args[1:]
    scans = {n: (s, j) for n, s, _, j in B.tous_scans()}
    for nom in noms or sorted(scans):
        scan, jeu = scans.get(nom, (None, None))
        if jeu != 'reglage' or scan is None:
            continue  # le contrôle ne se regarde pas un par un
        if not Path(scan).resolve().is_relative_to((B.RACINE / B.BASE).resolve()):
            continue
        omr = next((dossier / nom).glob('*/omr'), None)
        if omr is None:
            continue
        moteur = omr / 'fusion.musicxml'
        variantes = {'moteur': moteur if moteur.exists() else omr / 'lu.musicxml',
                     'ia': omr / 'lecture_ia' / 'lecture_ia.musicxml'}
        variantes['mixte'] = omr / 'lecture_mixte' / 'lecture_ia.musicxml'
        res = {}
        if '--exacte' in sys.argv:
            import pickle
            from moteur import lignes as ml
            vp = next((RACINE / 'livraisons' / 'G' / 'verite_projets' / nom).glob('*/partition.pkl'), None)
            if vp is None:
                continue
            P = pickle.loads(vp.read_bytes())
            vrai = ml.toutes(P, ml.structure_auto(P), 'auto')
            for v, f in variantes.items():
                if f.exists():
                    res[v] = exacte(lignes(f)[1], vrai)
            print(f'== {nom} (contre la partition exacte : justes, en trop, notes)')
            for v, r in res.items():
                j, e, n = (sum(x[i] for x in r.values()) for i in range(3))
                print(f'  {v:7s} {(j - e) / max(1, n):6.1%}  ' + '  '.join(f'{pu} {a}-{b}/{c}' for pu, (a, b, c) in sorted(r.items())))
                TOTAL.setdefault(v, [0, 0, 0])
                TOTAL[v] = [TOTAL[v][0] + j, TOTAL[v][1] + e, TOTAL[v][2] + n]
            continue
        for v, f in variantes.items():
            if f.exists():
                res[v] = au_son(lignes(f)[1], Path(scan).parent)
        print(f'== {nom}')
        for pu in sorted({p for r in res.values() for p in r}):
            print(f'  {pu:8s} ' + '  '.join(f'{v} {r.get(pu, (0, ""))[0]:.1%} ({r.get(pu, (0, ""))[1]})'
                                             for v, r in res.items()))


TOTAL = {}

if __name__ == '__main__':
    main()
    for v, (j, e, n) in TOTAL.items():
        print(f'total {v:7s} justes {j} en trop {e} sur {n} : {(j - e) / max(1, n):.1%}')
