"""Tableau du banc navigateur / Python : une ligne par projet (livraisons/04/synthese/*/comparaison.json), puis le
total des notes justes de controle_chant par variante.

Depuis le chantier voix 1, la hauteur sort du modèle de hauteur de la voix, qui tire du bruit : la f0 du navigateur
se compare au rendu « même bruit » (écart maximal en Hz) ; contre l'appli telle quelle, l'écart moyen en cents se lit
à côté de celui de deux rendus Python (python2 / python).

  .venv/Scripts/python.exe -X utf8 navigateur/essais/tableau_synthese.py [variante du navigateur] [--json f.json]
Variante par défaut : navigateur_webgpu.
"""
import json
import sys
from pathlib import Path

SYNTH = Path('livraisons/04/synthese')
VARIANTES = ('python', 'python2', 'meme_bruit', 'navigateur_webgpu', 'navigateur_wasm')


def cellule(c, paire, cle, fmt='{:.4f}'):
    a = c['audio'].get(paire)
    return '—' if a is None else fmt.format(a[cle])


def entree(c, paire, cle, fmt='{:.4f}'):
    e = c['entrees'].get(paire)
    return '—' if e is None or e.get(cle) is None else fmt.format(e[cle])


def phonemes_identiques(e):
    if not e:
        return None
    a, _, b = e.get('phrases', '').partition('/')
    return bool(e.get('syllabes_identiques')) and a == b


def main(nav='navigateur_webgpu', sortie=None):
    total = {v: [0, 0] for v in (*VARIANTES, nav)}
    resume = {'variante': nav, 'projets': {}}
    print(f'Navigateur : {nav}\n')
    print('| Projet | lignes | phonèmes nav. = py (phrases) | f0 nav./même bruit (Hz max) | f0 py2/py · nav./py (cents) '
          '| onde py2/py | onde nav./py | onde nav./même bruit | spectre py2/py · nav./py (dB) '
          '| controle py · py2 · même bruit · nav. | temps py / nav. (s) |')
    print('|---|---|---|---|---|---|---|---|---|---|---|')
    for f in sorted(SYNTH.glob('*/comparaison.json')):
        c = json.loads(f.read_text(encoding='utf-8'))
        if nav not in c['variantes']:
            continue
        e = c['entrees'].get(f'{nav} / python')
        ph = phonemes_identiques(e)
        ctl = c['controle']
        for v in total:
            if v in ctl:
                total[v][0] += ctl[v]['justes']
                total[v][1] += ctl[v]['notes_jugees']
        cc = ' · '.join(f"{ctl[v]['justes']}/{ctl[v]['notes_jugees']}" if v in ctl else '—'
                        for v in ('python', 'python2', 'meme_bruit', nav))
        f0_mb = c['entrees'].get(f'{nav} / meme_bruit', {}).get('f0_ecart_max_hz')
        print(f"| {c['projet'][16:]} | {len(c['lignes'])} | {'oui' if ph else 'NON'} ({e.get('phrases') if e else '—'}) "
              f"| {'—' if f0_mb is None else f'{f0_mb:.4g}'} "
              f"| {entree(c, 'python2 / python', 'f0_ecart_cents_moyen', '{:.1f}')} · "
              f"{entree(c, f'{nav} / python', 'f0_ecart_cents_moyen', '{:.1f}')} "
              f"| {cellule(c, 'python2 / python', 'onde_relatif_moyen')} "
              f"| {cellule(c, f'{nav} / python', 'onde_relatif_moyen')} "
              f"| {cellule(c, f'{nav} / meme_bruit', 'onde_relatif_moyen', '{:.6f}')} "
              f"| {cellule(c, 'python2 / python', 'spectre_db_moyen', '{:.2f}')} · "
              f"{cellule(c, f'{nav} / python', 'spectre_db_moyen', '{:.2f}')} | {cc} "
              f"| {c['secondes'].get('python')} / {c['secondes'].get(nav)} |")
        resume['projets'][c['projet']] = {
            'phonemes_identiques': ph, 'f0_nav_meme_bruit_hz_max': f0_mb,
            'onde_nav_meme_bruit': c['audio'].get(f'{nav} / meme_bruit', {}).get('onde_relatif_moyen'),
            'onde_nav_py': c['audio'].get(f'{nav} / python', {}).get('onde_relatif_moyen'),
            'onde_py2_py': c['audio'].get('python2 / python', {}).get('onde_relatif_moyen'),
            'controle': {v: [ctl[v]['justes'], ctl[v]['notes_jugees']] for v in ctl}}
    print()
    resume['controle'] = {}
    for v, (j, n) in total.items():
        if n:
            print(f'{v:28s} {j}/{n} notes justes ({j / n:.2%})')
            resume['controle'][v] = [j, n]
    if sortie:
        Path(sortie).write_text(json.dumps(resume, ensure_ascii=False, indent=1), encoding='utf-8')
    return resume


if __name__ == '__main__':
    a = sys.argv[1:]
    sortie = None
    if '--json' in a:
        sortie = a.pop(a.index('--json') + 1)
        a.remove('--json')
    main(a[0] if a else 'navigateur_webgpu', sortie)
