"""Crédits dans les MP3 (chantier 07c) : étiquette ID3 devant les trames, son inchangé."""
import sys
import types

import numpy as np

sys.path.insert(0, 'appli')
from moteur import mixage  # noqa: E402


class _Encodeur:
    def __getattr__(self, nom):
        return lambda *a: None

    def encode(self, octets):
        return b'\xff\xfbTRAMES'

    def flush(self):
        return b'FIN'


def _lit_id3(data):
    assert data[:3] == b'ID3' and data[3] == 3
    t = data[6:10]
    n = (t[0] << 21) | (t[1] << 14) | (t[2] << 7) | t[3]
    cadres, reste, i = {}, data[10 + n:], 10
    while i < 10 + n:
        ident, taille = data[i:i + 4].decode(), int.from_bytes(data[i + 4:i + 8], 'big')
        cadres[ident] = data[i + 10:i + 10 + taille]
        i += 10 + taille
    return cadres, reste


def test_etiquette_et_son_inchange(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, 'lameenc', types.SimpleNamespace(Encoder=_Encodeur))
    f = tmp_path / 'a.mp3'
    mixage.mp3(f, np.zeros(100), None, 160, mixage.etiquette_id3('Chant - Basse', 'Chant', ['albus']))
    cadres, reste = _lit_id3(f.read_bytes())
    assert reste == b'\xff\xfbTRAMESFIN'  # trames de l'encodeur intactes
    assert 'Albus Korde from LUNAI Project' in cadres['TPE1'][1:].decode('utf-16')
    assert 'Llane' not in cadres['TPE1'][1:].decode('utf-16')
    com = cadres['COMM'][4:].decode('utf-16', errors='ignore')
    for m in ('DiffSinger', 'Pyodide', 'ONNX Runtime', 'eSpeak NG', 'LAME', 'PyMuPDF', 'music21', 'Verovio', 'homr'):
        assert m in com
    mixage.mp3(f, np.zeros(100))  # sans étiquette : comme avant
    assert f.read_bytes() == b'\xff\xfbTRAMESFIN'


def test_deux_voix():
    cadres, _ = _lit_id3(mixage.etiquette_id3('Tutti', 'Chant', ['llane', 'albus', 'llane']))
    assert cadres['TPE1'][1:].decode('utf-16') == 'Llane Crow from LUNAI Project / Albus Korde from LUNAI Project'
