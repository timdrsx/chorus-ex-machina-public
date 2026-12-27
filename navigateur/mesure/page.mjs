// Page de mesure d'un appareil (chantier 31) : temps des modèles sur le processeur puis sur la carte graphique, chacun dans
// son Worker, et plus long gel de l'écran pendant chaque calcul. Une page tombée pendant l'essai de la carte graphique est
// notée et cet essai n'est pas refait. Rien ne part de l'appareil : la personne copie le texte.
const $ = (i) => document.getElementById(i);
const CLE = 'chorus-mesure';
const lit = () => { try { return JSON.parse(localStorage.getItem(CLE)); } catch { return null; } };
const garde = (x) => { try { localStorage.setItem(CLE, JSON.stringify(x)); } catch { /* stockage refusé */ } };
const dit = (t) => { $('etat').textContent = t; };
const NOMS = { wasm: 'Processeur', webgpu: 'Carte graphique' };
const TRAMES_S = 44100 / 512;

// plus long gel de l'écran (ms) ; le point qui bouge le montre aussi
let gel = 0, avant = performance.now();
(function image(t) {
  gel = Math.max(gel, t - avant); avant = t;
  $('point').style.transform = `translateX(${(Math.sin(t / 700) + 1) * 228}%)`;
  requestAnimationFrame(image);
}(performance.now()));
document.addEventListener('visibilitychange', () => { avant = performance.now(); gel = 0; });

function essai(ep, r) {
  return new Promise((ok) => {
    const w = new Worker(`travail.mjs?ep=${ep}`, { type: 'module' });
    const m = r.mesures[ep] = { temps: {} };
    let minuteur;
    const fin = (erreur) => { clearTimeout(minuteur); if (erreur) m.erreur = String(erreur).slice(0, 300); w.terminate(); garde(r); ok(); };
    const veille = () => { clearTimeout(minuteur); minuteur = setTimeout(() => fin('plus de 2 min sans réponse'), 120_000); };
    veille();
    w.onerror = (e) => fin(e.message || 'Worker arrêté');
    w.onmessage = ({ data: d }) => {
      veille();
      if (d.type === 'dit') dit(`${NOMS[ep]} : ${d.texte}`);
      else if (d.type === 'debut') { gel = 0; avant = performance.now(); r.encours = `${ep} ${d.nom}`; garde(r); }
      else if (d.type === 'temps') { m.temps[d.nom] = { s: d.s, gel_ms: Math.round(gel) }; garde(r); }
      else if (d.type === 'info') Object.assign(m, d.info);
      else if (d.type === 'fin') fin();
      else if (d.type === 'erreur') fin(d.texte);
    };
  });
}

// secondes de calcul par seconde chantée, avec n passes
function cout(t, n) {
  const p = t['diffusion 1'], q = t['diffusion 5'], v = t['vocodeur 128'], w = t['vocodeur 256'], h = t.hauteur;
  if (!p || !q || !v || !h) return null;
  const passe = Math.max(0, (q.s - p.s) / 4), son = 384 / TRAMES_S;
  return { passes: n * passe / son, final: v.s / (128 / TRAMES_S), final_256: w ? w.s / (256 / TRAMES_S) : 0, autres: (Math.max(0, p.s - passe) + h.s) / son };
}

function montre(r) {
  const l = ['<tr><th></th><th>Une minute de chant</th><th>Écran figé au plus</th></tr>'];
  for (const [ep, m] of Object.entries(r.mesures)) {
    const c = cout(m.temps, 20);
    const g = Math.max(0, ...Object.values(m.temps).map((x) => x.gel_ms));
    l.push(`<tr><td>${NOMS[ep]}</td><td>${c ? `${((c.passes + c.final + c.autres) * 60).toFixed(0)} s de calcul` : 'pas mesuré'}</td><td>${(g / 1000).toFixed(1)} s</td></tr>`);
  }
  $('table').innerHTML = l.join(''); $('table').hidden = false;
  r.resume = Object.fromEntries(Object.entries(r.mesures).map(([ep, m]) => { const c = cout(m.temps, 20); return [ep, c && Object.fromEntries(Object.entries(c).map(([k, v]) => [k, +v.toFixed(3)]))]; }));
  garde(r);
  $('texte').value = JSON.stringify(r); $('fin').hidden = false;
  window.resultat = r;
}

async function lance(eps) {
  $('tout').disabled = $('cpu').disabled = true;
  const ua = await navigator.userAgentData?.getHighEntropyValues?.(['model', 'platformVersion']).catch(() => null);
  const r = { v: 1, quand: new Date().toISOString(), appareil: ua?.model || '', ua: navigator.userAgent, coeurs: navigator.hardwareConcurrency, memoire_go: navigator.deviceMemory ?? null, mesures: {} };
  let verrou = null;
  try { verrou = await navigator.wakeLock?.request('screen'); } catch { /* refusé */ }
  for (const [i, ep] of eps.entries()) {
    if (i) { dit('Pause de quelques secondes…'); await new Promise((ok) => setTimeout(ok, 5000)); }
    await essai(ep, r);
  }
  delete r.encours;
  verrou?.release?.();
  dit('');
  montre(r);
  $('tout').disabled = $('cpu').disabled = false;
}
$('tout').onclick = () => lance(navigator.gpu ? ['wasm', 'webgpu'] : ['wasm']);
$('cpu').onclick = () => lance(['wasm']);
$('copie').onclick = async () => { $('texte').select(); try { await navigator.clipboard.writeText($('texte').value); $('copie').textContent = 'Copié'; } catch { document.execCommand('copy'); } };

const ancien = lit();
if (ancien?.encours) {  // page tombée pendant l'essai : ce qui était mesuré est montré, sans rien relancer
  ancien.tombee = ancien.encours; delete ancien.encours;
  dit('La page est tombée pendant la mesure précédente. Voici ce qui avait été mesuré ; inutile de recommencer.');
  montre(ancien);
} else if (ancien?.resume) montre(ancien);
