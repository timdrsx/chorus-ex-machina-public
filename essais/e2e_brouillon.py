"""Vérification de bout en bout (chantier 02) : génération complète d'un projet par Projet.generer (synthèse
répartie entre processus, assemblage, mixage MP3, archive), au réglage « brouillon » (qualite 4) ou par défaut.

  python -X utf8 essais/e2e_brouillon.py PROJET [qualite] [processus]

Le projet (dans livraisons/02/projets/) est copié dans tmp/02-e2e/ (stems effacés) : rien n'est modifié. Affiche
les modèles choisis, le temps, les fichiers produits et la justesse de chaque ligne (controle_chant.controle_ligne).
"""
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
import numpy as np  # noqa: E402
import yaml  # noqa: E402

from moteur import chant, projet  # noqa: E402

DEST = Path('livraisons/02/e2e')


def main():
    ident = sys.argv[1]
    qualite = int(sys.argv[2]) if len(sys.argv) > 2 else chant.PASSES_BROUILLON
    processus = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    shutil.rmtree(DEST / ident, ignore_errors=True)
    shutil.copytree(Path('livraisons/02/projets') / ident, DEST / ident,
                    ignore=shutil.ignore_patterns('stems', 'pistes'))
    projet.RACINE = DEST
    projet.organisation = lambda coeurs=None: (processus, 1)
    P = projet.Projet(ident)
    P.etat['reglages'] = dict(P.etat.get('reglages') or P.reglages_defaut(), qualite=qualite, vitesses=[1.0])
    tmap, taches = P.taches(1.0)
    brouillon = taches[0]['p']['steps'] <= chant.PASSES_BROUILLON
    b = taches[0]['banque']
    root = chant.VOIX_DIR / b / 'configs'
    cfg = yaml.safe_load((root / 'dsconfig.yaml').read_text(encoding='utf-8'))
    voc = yaml.safe_load((root / cfg['vocoder'] / 'vocoder.yaml').read_text(encoding='utf-8'))
    print('passes', taches[0]['p']['steps'], 'brouillon', brouillon)
    print('acoustique', chant.allege(chant.ACOUSTIQUE_ALLEGE, root / cfg['acoustic']))
    print('vocodeur  ', chant.allege(chant.VOCODEUR_BROUILLON if brouillon else chant.VOCODEUR_ALLEGE,
                                     root / cfg['vocoder'] / voc['model']))
    t0 = time.time()
    P.generer()
    job = projet.TRAVAUX[ident]
    print(job['etat'], job['message'], f'({time.time() - t0:.0f} s, {processus} processus)')
    if job['etat'] != 'fini':
        sys.exit(1)
    for f in job['fichiers'] + [job['zip']]:
        print('  ', f, (DEST / ident / 'pistes' / f).stat().st_size // 1024, 'Ko')
    import controle_chant as CC
    duree = 0.0
    total = [0, 0]
    for t in taches:
        audio = np.load(DEST / ident / 'stems' / f"{t['cle']}.npy")
        duree += len(audio) / chant.SR
        j = CC.controle_ligne(audio, t['evts'], tmap, t['p']['transpose'])
        types = {}
        for x in j['defauts']:
            types[x['type']] = types.get(x['type'], 0) + 1
        total[0] += j['justes']
        total[1] += j['jugees']
        print(f"   {t['nom']:28s} {len(audio) / chant.SR:6.1f} s  justes {j['justes']}/{j['jugees']}  {types}")
    print(f'justesse {total[0]}/{total[1]}, {len(taches)} lignes, {duree:.0f} s de son')


if __name__ == '__main__':
    main()
