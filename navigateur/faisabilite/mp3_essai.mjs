// Encodeur MP3 en WASM (wasm-media-encoders, LAME) : vitesse sur 3 min de stéréo 44,1 kHz à 160 kbit/s, comme
// mixage.mp3 (lameenc, qualité 2). Même WASM sous Node et dans le navigateur.
// node navigateur/faisabilite/mp3_essai.mjs
import { createMp3Encoder } from 'wasm-media-encoders';

const SR = 44100, SECONDES = 180, BLOC = 4096;
const n = SR * SECONDES;
const g = new Float32Array(n), d = new Float32Array(n);
for (let i = 0; i < n; i++) {
  g[i] = 0.3 * Math.sin(2 * Math.PI * 220 * i / SR) + 0.05 * Math.sin(2 * Math.PI * 1760 * i / SR);
  d[i] = 0.3 * Math.sin(2 * Math.PI * 330 * i / SR);
}
const enc = await createMp3Encoder();
enc.configure({ sampleRate: SR, channels: 2, vbrQuality: undefined, bitrate: 160 });
const t = performance.now();
let octets = 0;
for (let i = 0; i < n; i += BLOC) octets += enc.encode([g.subarray(i, i + BLOC), d.subarray(i, i + BLOC)]).length;
octets += enc.finalize().length;
const s = (performance.now() - t) / 1000;
console.log(JSON.stringify({ secondes_audio: SECONDES, encodage_s: +s.toFixed(2), x_temps_reel: +(SECONDES / s).toFixed(0),
                             mo: +(octets / 1e6).toFixed(2), kbit_s: Math.round(octets * 8 / SECONDES / 1000) }));
