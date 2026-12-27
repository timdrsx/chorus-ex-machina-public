"""Mémoire partagée d'onnxruntime-web quand l'appareil refuse 4 Go, comme un iPhone (navigateur/memoire_wasm.mjs, joué sous
Deno ou Node ; sauté sans l'un d'eux)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / 'navigateur' / 'memoire_wasm.mjs'
JS = os.environ.get('NODE') or shutil.which('node') or shutil.which('deno')
pytestmark = pytest.mark.skipif(JS is None, reason='ni Node ni Deno')


def _js(limite, code, tmp_path, avant=''):
    f = tmp_path / 'essai.mjs'
    f.write_text(f"""{avant}
const O = WebAssembly.Memory;
WebAssembly.Memory = new Proxy(O, {{ construct(c, a) {{
  if (a[0].shared && a[0].maximum > {limite}) throw new RangeError('Out of memory');
  return new c(...a); }} }});
console.warn = () => {{}};
const {{ installeMemoire, memoirePartagee, peuDeMemoire }} = await import({json.dumps(MODULE.as_uri())});
installeMemoire(); installeMemoire();
const ort = () => new WebAssembly.Memory({{ initial: 256, maximum: 65536, shared: true }});
const r = await (async () => {{ {code} }})();
console.log(JSON.stringify(r));""", encoding='utf-8')
    cmd = [JS, 'run', '--allow-read', str(f)] if 'deno' in Path(JS).stem.lower() else [JS, str(f)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


# module qui importe une mémoire partagée d'au plus 65 536 pages, comme onnxruntime-web
LIE = """const m = ort();
const octets = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 2, 12, 1, 1, 97, 1, 97, 2, 3, 128, 2, 128, 128, 4]);
new WebAssembly.Instance(new WebAssembly.Module(octets), { a: { a: m } });
m.grow(1000);
return [memoirePartagee.reduite, memoirePartagee.max_mo, m.buffer.byteLength / 65536, m instanceof WebAssembly.Memory];"""


def test_rien_ne_change_la_ou_4_go_sont_accordes(tmp_path):
    assert _js(65536, LIE, tmp_path) == [False, 4096, 1256, True]


def test_reservation_refusee_redemandee_plus_petite(tmp_path):
    assert _js(40000, LIE, tmp_path) == [True, 1024, 1256, True]
    assert _js(9000, LIE, tmp_path) == [True, 512, 1256, True]


def test_refus_jusqu_au_bout_garde_l_erreur(tmp_path):
    assert _js(100, 'try { ort(); return null; } catch (e) { return [e.name, e.message]; }', tmp_path) == \
        ['RangeError', 'Out of memory']


def test_memoire_ordinaire_pas_touchee(tmp_path):
    assert _js(100, 'return new WebAssembly.Memory({ initial: 1, maximum: 65536 }).buffer.byteLength;', tmp_path) == 65536


def test_peu_de_memoire_se_sait_avant_onnxruntime(tmp_path):
    code = 'return [peuDeMemoire(), memoirePartagee.reduite];'
    assert _js(65536, code, tmp_path) == [False, False]
    assert _js(40000, code, tmp_path) == [True, False]


def test_iphone_reconnu_meme_s_il_accorde_4_go(tmp_path):
    # Safari 27.2 accorde les 4 Go : sans son nom, l'iPhone perdait toutes ses précautions
    nom = "Object.defineProperty(globalThis, 'navigator', { value: { userAgent: '%s' }, configurable: true });"
    code = 'return [peuDeMemoire(), memoirePartagee.reduite];'
    iphone = nom % 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) Version/27.2 Mobile/15E148 Safari/604.1'
    assert _js(65536, code, tmp_path, iphone) == [True, True]
    assert _js(65536, LIE, tmp_path, iphone) == [True, 1024, 1256, True]
    mac = nom % 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/27.2 Safari/605.1.15'
    assert _js(65536, code, tmp_path, mac) == [False, False]
    assert _js(65536, code, tmp_path, mac + "globalThis.location = { search: '?ios=1' };") == [True, True]
