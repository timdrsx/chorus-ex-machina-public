"""Image des mesures autour d'un instant (en noires depuis le début) d'un PDF du réglage.

Usage : python -X utf8 essais/voir_instant.py fichier.pdf instant image.png  (instant : 137 ou 1235/2)
"""
import subprocess
import sys
from fractions import Fraction as F

sys.path.insert(0, 'appli')
from moteur import vectoriel as V  # noqa: E402

f, t, out = sys.argv[1], F(sys.argv[2]), sys.argv[3]
m = V.lire_modele(f)
mes = next(x for x in m['mesures'] if F(x['debut']) <= t < F(x['debut']) + F(x['duree']))
print('mesure', mes['n'], 'page', mes['page'], 'temps', float(t - F(mes['debut'])) + 1)
for n in (mes['n'] - 1, mes['n']):
    if n >= 1:
        subprocess.run([sys.executable, '-X', 'utf8', 'essais/voir_mesure.py', f, str(n), out.replace('.png', f'_{n}.png')],
                       capture_output=True)
