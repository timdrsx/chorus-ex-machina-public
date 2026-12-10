// Étalonnage de la durée annoncée avant de chanter (chantier 07b), à partir des mesures de duree_chant.mjs.
//   node site/essais/etalonne_duree.mjs livraisons/07b/duree_webgpu.json [autres.json …]
// Modèle (navigateur/site/api.js, COEFS) : secondes = fixe + (phrase × phrases + chante × secondes chantées) × qualité/20
//   + mixage × durée de la musique × fichiers. Moindres carrés sur l'écart relatif (une erreur de 30 s pèse plus sur un
//   chant de 1 min que sur un de 20 min), coefficients négatifs retirés. Erreur annoncée : en validation croisée
//   (chaque partition prédite par les coefficients appris sans aucune mesure de ce chant), et avec les coefficients en place dans api.js.
import fs from 'node:fs';

const COLONNES = ['fixe', 'phrase', 'chante', 'mixage'];
const x = (c) => { const q = (c.qualite || 20) / 20; return [1, c.phrases * q, c.secondes_chantees * q, c.duree_musique * c.fichiers]; };

function resous(A, b) {  // Gauss avec pivot partiel
  const n = A.length;
  const M = A.map((l, i) => [...l, b[i]]);
  for (let k = 0; k < n; k++) {
    let p = k;
    for (let i = k + 1; i < n; i++) if (Math.abs(M[i][k]) > Math.abs(M[p][k])) p = i;
    [M[k], M[p]] = [M[p], M[k]];
    if (Math.abs(M[k][k]) < 1e-12) return null;
    for (let i = k + 1; i < n; i++) {
      const f = M[i][k] / M[k][k];
      for (let j = k; j <= n; j++) M[i][j] -= f * M[k][j];
    }
  }
  const s = Array(n).fill(0);
  for (let i = n - 1; i >= 0; i--) s[i] = (M[i][n] - M[i].slice(i + 1, n).reduce((a, v, j) => a + v * s[i + 1 + j], 0)) / M[i][i];
  return s;
}

// moindres carrés pondérés (1/y : écart relatif), colonnes actives seulement ; une colonne négative est retirée
function ajuste(points, actives = [0, 1, 2, 3]) {
  const lignes = points.map((p) => actives.map((j) => x(p.compte)[j] / p.y));
  const b = points.map(() => 1);
  const AtA = actives.map((_, i) => actives.map((__, j) => lignes.reduce((s, l) => s + l[i] * l[j], 0)));
  const Atb = actives.map((_, i) => lignes.reduce((s, l, k) => s + l[i] * b[k], 0));
  const s = resous(AtA, Atb);
  if (!s) return ajuste(points, actives.slice(0, -1));
  const neg = s.findIndex((v) => v < 0);
  if (neg >= 0 && actives.length > 1) return ajuste(points, actives.filter((_, i) => i !== neg));
  const coefs = Object.fromEntries(COLONNES.map((c) => [c, 0]));
  actives.forEach((j, i) => { coefs[COLONNES[j]] = s[i]; });
  return coefs;
}
const predit = (k, c) => x(c).reduce((s, v, j) => s + v * k[COLONNES[j]], 0);

// coefficients en place dans api.js
const api = fs.readFileSync('navigateur/site/api.js', 'utf8');
const enPlace = Object.fromEntries([...api.matchAll(/(webgpu|wasm): \{ fixe: ([\d.]+), phrase: ([\d.]+), chante: ([\d.]+), mixage: ([\d.]+) \}/g)]
  .map((m) => [m[1], { fixe: +m[2], phrase: +m[3], chante: +m[4], mixage: +m[5] }]));

const parEp = {};
for (const f of process.argv.slice(2).filter((a) => !a.startsWith('--'))) {
  const r = JSON.parse(fs.readFileSync(f, 'utf8'));
  for (const p of r.partitions) {
    if (p.etat !== 'fini' || !p.compte) continue;
    (parEp[r.moteur.ep] ??= []).push({ nom: p.fichier.split(/[\\/]/).pop(), compte: p.compte, y: p.generation_s, fichier: f });
  }
}
const pc = (v) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(0)} %`;
const sortie = {};
// termes retenus : parmi les combinaisons qui gardent la constante, celle de plus petite erreur en validation croisée
// (peu de mesures : un terme de trop sur-apprend)
const moyAbs = (a) => a.reduce((s, v) => s + Math.abs(v), 0) / a.length;
const validation = (points, actives) => points.map((p, i) => {
  const ki = ajuste(points.filter((q) => q.nom !== p.nom), actives);  // par chant : ses autres mesures sortent aussi
  return (predit(ki, p.compte) - p.y) / p.y;
});
for (const [ep, points] of Object.entries(parEp)) {
  if (new Set(points.map((p) => p.nom)).size < 2) {  // un seul chant : pas d'ajustement ni de validation croisée
    console.log(`
== ${ep} : ${points.length} mesure(s) d'un seul chant : coefficients en place (api.js) seulement ==`);
    for (const p of points) {
      const e = enPlace[ep] ? predit(enPlace[ep], p.compte) : null;
      console.log(`${p.nom.slice(0, 40).padEnd(40)} | mesuré ${p.y.toFixed(0)} s | en place ${e === null ? '-' : `${e.toFixed(0)} s (${pc((e - p.y) / p.y)})`}`);
    }
    continue;
  }
  const choix = [[0], [0, 1], [0, 2], [0, 3], [0, 1, 2], [0, 1, 3], [0, 2, 3], [0, 1, 2, 3]]
    .filter((a) => a.length < points.length)
    .map((a) => ({ a, err: moyAbs(validation(points, a)) }))
    .sort((x, y) => x.err - y.err);
  for (const c of choix) console.log(`  termes ${c.a.map((j) => COLONNES[j]).join(' + ')} : validation croisée ${(c.err * 100).toFixed(0)} %`);
  const actives = choix[0].a;
  const k = ajuste(points, actives);
  const croisee = validation(points, actives);
  const place = enPlace[ep] ? points.map((p) => (predit(enPlace[ep], p.compte) - p.y) / p.y) : null;
  console.log(`\n== ${ep} : ${points.length} partitions ==`);
  console.log('coefficients ajustés :', JSON.stringify(Object.fromEntries(Object.entries(k).map(([c, v]) => [c, +v.toPrecision(3)]))));
  console.log('partition | mesuré s | ajusté | validation croisée | en place (api.js)');
  points.forEach((p, i) => console.log(`${p.nom.slice(0, 40).padEnd(40)} | ${p.y.toFixed(0).padStart(5)} | ${predit(k, p.compte).toFixed(0).padStart(5)} | ${pc(croisee[i]).padStart(6)} | ${place ? pc(place[i]) : '-'}`));
  const moy = (a) => a.reduce((s, v) => s + Math.abs(v), 0) / a.length;
  console.log(`écart absolu moyen : validation croisée ${pc(moy(croisee))}, pire ${pc(Math.max(...croisee.map(Math.abs)))}`
    + (place ? ` ; coefficients en place ${pc(moy(place))}, pire ${pc(Math.max(...place.map(Math.abs)))}` : ''));
  sortie[ep] = { coefficients: k, croisee, place, points: points.map((p) => ({ nom: p.nom, mesure_s: p.y, compte: p.compte })) };
}
if (process.argv.includes('--json')) console.log(JSON.stringify(sortie, null, 1));
