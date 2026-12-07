"""Relecture IA de bout en bout dans l'appli (chantier F) : un scan passe par le vrai chemin (Projet.creer puis
Projet.lire : lecture.omr, parties, paroles) sans puis avec CHORUS_RELECTURE_IA=1, dans un dossier de projets à
part ; les paroles de chaque partie sont comparées à une version corrigée à la main, et le reste (notes, parties,
pupitres) entre les deux passages. Deux mesures des paroles :
- eval_paroles.compare_paroles : syllabe juste sur la bonne note et dans le bon couplet (sévère quand la version
  corrigée est écrite à plat et la lecture en couplets superposés) ;
- syllabes chantées : ce que l'appli chante sur chaque ligne (lignes.toutes), aligné sur ce que chante la version
  corrigée (lignes appariées au mieux, syllabes justes dans l'ordre).

Usage : python -X utf8 essais/relecture_bout_en_bout.py scan.pdf projet_corrige [travail]
  projet_corrige : projet de l'appli dont les parties <id>-p<k> ont un corrige.musicxml (écrit à plat, dans l'ordre
  chanté) ; les parties sont appariées par leur nom (après « – »).
  Chaque passage est gardé dans travail/sans et travail/avec : relancer réutilise un passage déjà fait.
"""
import json
import os
import pickle
import sys
import time
import unicodedata
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import eval_paroles as E  # noqa: E402
from moteur import lecture, projet  # noqa: E402


def nom_partie(titre):
    t = titre.split('–')[-1].strip().lower()
    return ''.join(c for c in unicodedata.normalize('NFD', t) if c.isalpha())


def passage(pdf, dossier, avec):
    """Projet lu par l'appli dans dossier (fait une fois). Renvoie (projet entier, durée)."""
    fait = dossier / 'fait.json'
    if fait.exists():
        d = json.loads(fait.read_text(encoding='utf-8'))
        projet.RACINE = dossier
        return projet.Projet(d['id']), d['secondes']
    dossier.mkdir(parents=True, exist_ok=True)
    projet.RACINE = dossier
    if avec:
        os.environ['CHORUS_RELECTURE_IA'] = '1'
    else:
        os.environ.pop('CHORUS_RELECTURE_IA', None)
    t0 = time.time()
    P = projet.Projet.creer(Path(pdf).name, Path(pdf).read_bytes())
    P.lire()
    s = round(time.time() - t0)
    fait.write_text(json.dumps({'id': P.id, 'secondes': s}), encoding='utf-8')
    return projet.Projet(P.id), s


def chantees(lignes):
    """Syllabes chantées par ligne, dans l'ordre (lettres seules)."""
    out = {}
    for nom, x in lignes.items():
        syl = [E.norme(e.get('texte')) for e in x['evts'] if e.get('pitch') is not None and E.norme(e.get('texte'))]
        if syl:
            out[nom] = syl
    return out


def justes_chantees(vrai, lu):
    """Chaque ligne de la vérité appariée (sans remise, meilleures d'abord) à la ligne lue dont les syllabes
    s'alignent le mieux : (syllabes de la vérité, syllabes retrouvées dans l'ordre)."""
    couples = sorted(((len(E.aligne_suites(a, b)[1]), k, j) for k, a in vrai.items() for j, b in lu.items()),
                     reverse=True)
    pris_k, pris_j, ok = set(), set(), 0
    for n, k, j in couples:
        if k not in pris_k and j not in pris_j:
            pris_k.add(k)
            pris_j.add(j)
            ok += n
    return sum(len(a) for a in vrai.values()), ok


def resume_notes(part):
    return [[(str(n['t']), n['pitch'], str(n['dur'])) for n in sorted(p['notes'], key=lambda n: (n['t'], n['pitch']))]
            for p in part['portees']]


if __name__ == '__main__':
    pdf, corrige = Path(sys.argv[1]), Path(sys.argv[2])
    travail = Path(sys.argv[3]) if len(sys.argv) > 3 else ICI.parent / 'livraisons' / 'F' / 'bout_en_bout'
    racine0 = projet.RACINE
    refs, chants = {}, {}
    for d in sorted(racine0.glob(corrige.name + '-p*')):
        if (d / 'corrige.musicxml').exists():
            et = json.loads((d / 'etat.json').read_text(encoding='utf-8'))
            refs[nom_partie(et['titre'])] = lecture.lire_musicxml(d / 'corrige.musicxml', 'corrigé', reprises=False)
            # ce que chante la version corrigée (sa structure, choisie à la main)
            chants[nom_partie(et['titre'])] = chantees(projet.Projet(d.name).lignes())
    out = {}
    for cle, avec in (('sans', False), ('avec', True)):
        P, s = passage(pdf, travail / cle, avec)
        enfants = P.enfants()
        omr = P.dir / 'omr' / 'relecture_ia.json'
        out[cle] = {'secondes': s, 'statut': P.etat.get('statut'), 'parties': [e.etat['titre'] for e in enfants],
                    'structure': {e.etat['titre']: [[pp['nom'] for pp in x['pupitres']] for x in e.etat['structure']]
                                  for e in enfants},
                    'relecture': json.loads(omr.read_text(encoding='utf-8')) if omr.exists() else None,
                    'notes': {e.etat['titre']: resume_notes(e.partition) for e in enfants},
                    'paroles': {}}
        for e in enfants:
            ref = refs.get(nom_partie(e.etat['titre']))
            if ref is None:
                continue
            c = E.compare_paroles(ref, None, e.partition)
            v, ok = justes_chantees(chants[nom_partie(e.etat['titre'])], chantees(e.lignes()))
            out[cle]['paroles'][nom_partie(e.etat['titre'])] = dict(
                {k: c[k] for k in ('verite', 'juste', 'en_trop', 'fausse', 'manquante', 'note')},
                chantees=v, chantees_justes=ok)
    print('parties', out['sans']['parties'] == out['avec']['parties'], len(out['sans']['parties']),
          '| pupitres identiques', out['sans']['structure'] == out['avec']['structure'],
          '| notes identiques', out['sans']['notes'] == out['avec']['notes'])
    for cle in ('sans', 'avec'):
        print(cle, out[cle]['statut'], f"{out[cle]['secondes']} s", out[cle]['relecture'])
    tv = {'sans': [0, 0, 0], 'avec': [0, 0, 0]}
    for nom in out['sans']['paroles']:
        a, b = out['sans']['paroles'][nom], out['avec']['paroles'].get(nom, {})
        print(f"{nom:10s} {a['verite']:4d} syllabes : justes {a['juste']} -> {b.get('juste')}, "
              f"en trop {a['en_trop']} -> {b.get('en_trop')} | chantées dans l'ordre {a['chantees_justes']} -> "
              f"{b.get('chantees_justes')} / {a['chantees']}")
        for cle, x in (('sans', a), ('avec', b)):
            tv[cle][0] += x.get('verite', 0)
            tv[cle][1] += x.get('juste', 0)
            tv[cle][2] += x.get('en_trop', 0)
    for cle, (v, j, t) in tv.items():
        print(f"{cle} : {j}/{v} = {j / max(1, v):.1%} justes sur la bonne note et le bon couplet, {t} en trop")
    for cle in ('sans', 'avec'):
        v = sum(x['chantees'] for x in out[cle]['paroles'].values())
        j = sum(x['chantees_justes'] for x in out[cle]['paroles'].values())
        print(f"{cle} : {j}/{v} = {j / max(1, v):.1%} syllabes chantées justes, dans l'ordre")
    (travail / 'resultat.json').write_text(json.dumps({k: {x: y for x, y in v.items() if x != 'notes'}
                                                       for k, v in out.items()}, ensure_ascii=False, indent=1),
                                           encoding='utf-8')
