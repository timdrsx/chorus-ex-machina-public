"""Durée d'un enregistrement (s) sans le décoder : en-têtes WAV, trames MP3, boîte « mvhd » d'un M4A. None si le format
n'est pas reconnu. Sert aux bancs qui comparent la durée des enregistrements de la chorale à celle de la partition
(essais/banc_couplets.py) sur une machine sans décodeur audio (PyAV)."""
import struct
from pathlib import Path

_DEBITS = {  # kbit/s : MPEG-1 couche III, MPEG-2/2.5 couche III
    1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0],
    2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]}
_FREQ = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


def _wav(b):
    if b[:4] != b'RIFF' or b[8:12] != b'WAVE':
        return None
    i, debit, n = 12, None, None
    while i + 8 <= len(b):
        cid, taille = b[i:i + 4], struct.unpack('<I', b[i + 4:i + 8])[0]
        if cid == b'fmt ':
            debit = struct.unpack('<I', b[i + 16:i + 20])[0]  # octets par seconde
        elif cid == b'data':
            n = taille
            break
        i += 8 + taille + (taille & 1)
    return n / debit if debit and n else None


def _mp3(b):
    i = 0
    if b[:3] == b'ID3':
        i = 10 + ((b[6] & 0x7f) << 21 | (b[7] & 0x7f) << 14 | (b[8] & 0x7f) << 7 | (b[9] & 0x7f))
    duree, trames = 0.0, 0
    while i + 4 <= len(b):
        if b[i] != 0xFF or (b[i + 1] & 0xE0) != 0xE0:
            i += 1
            continue
        version = (b[i + 1] >> 3) & 3  # 3 : MPEG-1, 2 : MPEG-2, 0 : MPEG-2.5
        couche = (b[i + 1] >> 1) & 3
        di, fi, pad = b[i + 2] >> 4, (b[i + 2] >> 2) & 3, (b[i + 2] >> 1) & 1
        if version == 1 or couche != 1 or di in (0, 15) or fi == 3:
            i += 1
            continue
        debit = _DEBITS[1 if version == 3 else 2][di] * 1000
        sr = _FREQ[version][fi]
        ech = 1152 if version == 3 else 576
        taille = (144 if version == 3 else 72) * debit // sr + pad
        if taille < 4:
            i += 1
            continue
        duree += ech / sr
        trames += 1
        i += taille
    return duree if trames > 10 else None


def _m4a(b):
    k = b.find(b'mvhd')
    if k < 4:
        return None
    v = b[k + 4]
    if v == 1:
        echelle, duree = struct.unpack('>IQ', b[k + 24:k + 36])
    else:
        echelle, duree = struct.unpack('>II', b[k + 16:k + 24])
    return duree / echelle if echelle else None


def duree(chemin):
    b = Path(chemin).read_bytes()
    ext = Path(chemin).suffix.lower()
    try:
        if ext == '.wav':
            return _wav(b)
        if ext == '.mp3':
            return _mp3(b)
        if ext in ('.m4a', '.mp4', '.aac'):
            return _m4a(b)
    except (struct.error, IndexError):
        return None
    return None
