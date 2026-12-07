"""Choix de la langue des paroles mesuré sur le jeu externe du chantier B1 (partitions PDMX avec la langue notée,
livraisons/b1/jeu.json), qui n'a jamais servi à régler quoi que ce soit : à n'utiliser que pour mesurer.

Pour chaque partition (paroles lues dans le MusicXML source, pour juger la règle et non la lecture du PDF), la
langue de la pièce (paroles.devine_langues) puis celle de chaque phrase (Prononciation.ligne) sont refaites avec
le paroles.py d'une révision git de référence et avec le paroles.py courant. Sortie : part des syllabes chantées
dans la langue notée, avant et après, par langue notée ; syllabes qui changent de langue.

Usage (depuis la racine) : python -X utf8 essais/langue_externe.py [révision git de référence, défaut HEAD]
Projets lus gardés dans livraisons/03/b1_projets (relancer ne relit pas).
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import paroles as nouv, projet  # noqa: E402
import diff_paroles  # noqa: E402

RACINE = Path('livraisons/03/b1_projets')
JEU = Path('livraisons/b1/jeu.json')
CODES = {'italien': 'it', 'latin': 'la', 'français': 'fr', 'anglais': 'en', 'allemand': 'de', 'espagnol': 'es'}


def projets():
    """{id B1: projet lu} ; lit les MusicXML qui ne l'ont pas encore été."""
    RACINE.mkdir(parents=True, exist_ok=True)
    projet.RACINE = RACINE.resolve()
    index_f = RACINE / 'index.json'
    index = json.loads(index_f.read_text(encoding='utf-8')) if index_f.exists() else {}
    for x in json.loads(JEU.read_text(encoding='utf-8')):
        if not x.get('garde') or x.get('langue') not in CODES or x['id'] in index:
            continue
        src = Path(x['source'].replace('\\', '/'))
        try:
            P = projet.Projet.creer(f"{x['id']}{src.suffix}", src.read_bytes())
            P.lire()
            index[x['id']] = {'projet': P.id, 'langue': CODES[x['langue']], 'statut': P.etat.get('statut')}
        except Exception as e:  # noqa: BLE001 - une partition illisible ne compte pas
            index[x['id']] = {'erreur': f'{type(e).__name__}: {e}'}
        index_f.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding='utf-8')
    return index


def phrases_de(lignes, mod):
    """Mots par phrase, comme projet.reglages_defaut (pour devine_langues)."""
    out = []
    for L in lignes.values():
        cur, w = [], ''
        for e in L['evts']:
            if e['pitch'] is None:
                if cur:
                    out.append(cur)
                    cur = []
                continue
            if e.get('texte'):
                w += mod.nettoie_syllabe(e['texte'])
                if e.get('syl') in ('end', 'single'):
                    cur.append(w)
                    w = ''
        if cur:
            out.append(cur)
    return out


def main(revision='HEAD'):
    anc = diff_paroles.module_de(revision)
    index = projets()
    projet.RACINE = RACINE.resolve()
    justes = {'avant': Counter(), 'après': Counter()}
    tot, change, pieces = Counter(), Counter(), Counter()
    for info in index.values():
        if info.get('statut') != 'pret':
            continue
        P = projet.Projet(info['projet'])
        lignes = P.lignes()
        attendu = info['langue']
        pieces[attendu] += 1
        par_version = {}
        for mod, nom in ((anc, 'avant'), (nouv, 'après')):
            ph = phrases_de(lignes, mod)
            reg = dict(P.etat['reglages'], langues=mod.devine_langues(ph) if ph else ['la'])
            par_version[nom] = []
            for L in lignes.values():
                _, rap = mod.Prononciation(reg).ligne(L['evts'])
                par_version[nom] += [x['langue'] for x in rap for _ in x['idx']]
        for a, b in zip(par_version['avant'], par_version['après']):
            tot[attendu] += 1
            justes['avant'][attendu] += a == attendu
            justes['après'][attendu] += b == attendu
            if a != b:
                change[(attendu, a, b)] += 1
    print(f"{sum(pieces.values())} pièces lues ({dict(pieces)})")
    for L in sorted(tot):
        print(f"  langue notée {L}: {tot[L]:6d} syllabes, dans la bonne langue {justes['avant'][L] / tot[L]:.1%} "
              f"-> {justes['après'][L] / tot[L]:.1%}")
    n = sum(tot.values())
    print(f"  toutes : {n} syllabes, {sum(justes['avant'].values()) / n:.2%} -> {sum(justes['après'].values()) / n:.2%}")
    print('syllabes qui changent de langue (langue notée, avant -> après) :',
          {f'{k[0]}: {k[1]}->{k[2]}': v for k, v in change.most_common()})


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'HEAD')
