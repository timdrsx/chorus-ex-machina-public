// Partie Chrome de banc_repetition.py : node banc_repetition.mjs suivi|boucle|hauteur <adresse> <projet> <projet d'avant> <node_modules> <chrome> [captures]
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const [PARTIE, BASE, ID, ANCIEN, MODULES, CHROME, CAPTURES, HUIT] = process.argv.slice(2);
const puppeteer = createRequire(path.join(MODULES, 'x.js'))('puppeteer-core');
os.setPriority(os.constants.priority.PRIORITY_BELOW_NORMAL);
const pause = (ms) => new Promise((ok) => setTimeout(ok, ms));
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-repetition-'));
const nav = await puppeteer.launch({ executablePath: CHROME, headless: 'new', userDataDir: profil,
  args: ['--no-first-run', '--mute-audio', '--window-size=1280,900'], defaultViewport: { width: 1280, height: 900 } });
const garde = setTimeout(() => { console.error('200 s dépassées'); nav.process()?.kill(); process.exit(3); }, 200000);
const criteres = [], erreurs = [];
const juge = (nom, valeur, juste) => criteres.push([nom, valeur, !!juste]);
let code = 0;
try {
  const p = await nav.newPage();
  await p.evaluateOnNewDocument(() => {  // écran du téléphone : verrous tenus et demandes, sans dépendre de la machine
    window.ecranVu = { tenus: 0, demandes: 0 };
    Object.defineProperty(navigator, 'wakeLock', { configurable: true, value: { request: async () => {
      window.ecranVu.demandes++; window.ecranVu.tenus++;
      return { released: false, async release() { if (!this.released) { this.released = true; window.ecranVu.tenus--; } } };
    } } });
  });
  const tenus = async () => { await pause(150); return p.evaluate(() => window.ecranVu.tenus); };
  p.on('pageerror', (e) => erreurs.push(String(e).slice(0, 300)));
  // « Permissions policy violation: unload » : avertissement de Chrome sur les écouteurs « unload », pas une panne
  p.on('console', (m) => { if (['error', 'warn'].includes(m.type()) && !m.text().includes('unload is not allowed')) erreurs.push(m.text().slice(0, 300)); });
  const photo = async (n) => { if (CAPTURES) { fs.mkdirSync(CAPTURES, { recursive: true }); await p.screenshot({ path: path.join(CAPTURES, n + '.png') }); } };
  // au centre de l'écran d'abord : le bandeau du haut, fixe, peut recouvrir un bouton et recevoir le clic à sa place
  const clic = async (s) => { await p.$eval(s, (e) => e.scrollIntoView({ block: 'center' })); await p.click(s); };
  const ouvre = async (id) => { await p.goto('about:blank'); await p.goto(`${BASE}#/p/${encodeURIComponent(id)}/4`); await p.waitForFunction('repetition?.gMesures?.length', { timeout: 60000 }); };
  const auTempo = (pc) => p.evaluate((v) => repetition.changeTempo(repetition.base * v / 100), pc);  // pc : % du tempo des pistes
  const adresse = `${BASE}#/p/${encodeURIComponent(ID)}/4`;
  // attaques et surlignages datés sur l'horloge audio ; ecart : temps mort minimal entre deux attaques
  const releve = (secondes, ecart = 0.6) => p.evaluate(async (s, mort) => {
    const M = repetition.moteur, ctx = M.ctx, N = 4096, x = new Float32Array(N);
    const a = ctx.createAnalyser(); a.fftSize = N; M.sortie.connect(a);
    await new Promise((ok) => setTimeout(ok, N / ctx.sampleRate * 1000 + 30));  // analyseur rempli : pas de fausse attaque
    const attaques = [], vues = []; let derniere = -1, rang = repetition.rang;
    const fin = performance.now() + s * 1000;
    const minuteur = setInterval(() => {
      a.getFloatTimeDomainData(x); const t = ctx.currentTime;
      for (let i = 200; i < N; i++) {
        const quand = t - (N - i) / ctx.sampleRate;
        if (Math.abs(x[i]) > 0.02 && quand > derniere + mort) {
          let calme = true;
          for (let k = i - 200; k < i - 10; k++) if (Math.abs(x[k]) > 0.02) { calme = false; break; }
          if (calme) attaques.push(quand);
          derniere = quand;
        }
      }
    }, 20);
    await new Promise((ok) => { const f = () => {
      const g = document.querySelector('.mesure-jouee')?.parentNode, r = g ? repetition.gMesures.indexOf(g) : -1;
      if (r !== rang) { rang = r; vues.push([r, ctx.currentTime]); }
      performance.now() < fin ? requestAnimationFrame(f) : ok(); }; f(); });
    clearInterval(minuteur); M.sortie.disconnect(a);
    const m = repetition.repere.mesures, L = ctx.outputLatency || 0;
    // pour chaque mesure surlignée : l'attaque entendue la plus proche
    const ecarts = vues.map(([r, t]) => { const e = attaques.map((u) => t - (u + L)).sort((u, v) => Math.abs(u) - Math.abs(v))[0]; return [r, e == null ? null : Math.round(e * 1000)]; });
    return { ecarts, attaques: attaques.length, quand: attaques, latence: L, temps: M.instant(), debuts: vues.map(([r]) => m[r]?.debut) };
  }, secondes, ecart);
  // --- boucle, décompte, vitesse, clavier ---
  async function boucle() {
    await ouvre(ID);  // une mesure par seconde
    await p.evaluate(() => { repetition.choix.compte = false; document.querySelector('#rep-compte').checked = false; });
    await p.keyboard.press('b');
    const pris = await p.evaluate(() => repetition.choix.boucle);
    juge('touche B : quatre mesures à partir de la première', JSON.stringify(pris), pris.a === 0 && pris.b === 3);
    // passage d'une mesure choisi sur la partition : deux clics sur la même
    const centre = (i) => p.evaluate((k) => { const g = repetition.gMesures[k]; g.scrollIntoView({ block: 'center' }); const r = g.querySelector('g.staff > path').getBoundingClientRect(); return [r.left + r.width / 2, r.top + 4]; }, i);
    await clic('#rep-choisir');
    for (let k = 0; k < 2; k++) await p.mouse.click(...await centre(5));
    const choisi = await p.evaluate(() => [repetition.choix.boucle, document.querySelectorAll('.mesure-boucle').length, document.querySelector('#rep-passage').innerText.length > 0]);
    juge('passage choisi sur la partition', JSON.stringify(choisi), choisi[0].a === 5 && choisi[0].b === 5 && choisi[1] === 1);
    await p.keyboard.press(' ');
    await p.waitForFunction('repetition.moteur.enMarche', { timeout: 40000 });
    const tours = await releve(21.5, 0.5);
    const d = tours.quand.slice(0, 21), pas = await p.evaluate(() => { const m = repetition.repere.mesures[5]; return m.fin - m.debut; });
    const derive = (d.at(-1) - d[0] - (d.length - 1) * pas) * 1000;
    const pire = Math.max(...d.map((x, k) => Math.abs(x - d[0] - k * pas))) * 1000;
    juge('boucle : dérive après 20 tours (ms, moins de 5)', `${derive.toFixed(3)}, pire ${pire.toFixed(3)}, ${d.length - 1} tours`, d.length === 21 && pire < 5);
    // décompte avant chaque tour : quatre clics, régulièrement espacés jusqu'à l'attaque
    await clic('#rep-compte'); await pause(100);
    for (const pc of [100, 50, 150]) {
      await auTempo(pc); await pause(300);
      const c = await p.evaluate(async (s) => {
        const M = repetition.moteur, ctx = M.ctx, N = 4096, x = new Float32Array(N), lit = [[M.clics, []], [M.sortie, []]].map(([n, l]) => { const a = ctx.createAnalyser(); a.fftSize = N; n.connect(a); return { a, l, n, der: -1 }; });
        const fin = performance.now() + s * 1000;
        while (performance.now() < fin) { for (const y of lit) { y.a.getFloatTimeDomainData(x); const t = ctx.currentTime;
          for (let i = 200; i < N; i++) { const q = t - (N - i) / ctx.sampleRate; if (Math.abs(x[i]) > 0.02 && q > y.der + 0.1) { let calme = true; for (let k = i - 200; k < i - 10; k++) if (Math.abs(x[k]) > 0.02) { calme = false; break; } if (calme) y.l.push(q); y.der = q; } else if (Math.abs(x[i]) > 0.02) y.der = Math.max(y.der, q); } }
          await new Promise((ok) => setTimeout(ok, 15)); }
        lit.forEach((y) => y.n.disconnect(y.a)); return { clics: lit[0].l, sons: lit[1].l };
      }, pc >= 100 ? 5 : 11);  // au moins deux tours entiers, clics compris
      const temps = 0.25 / (pc / 100);  // une noire à 240
      // chaque attaque précédée de ses quatre clics (l'attaque est repérée au seuil : quelques ms après son début)
      const ec = c.sons.filter((s) => c.clics.filter((x) => x < s - 0.05 && x > s - 4.5 * temps).length === 4)
        .map((s) => c.clics.filter((x) => x < s - 0.05 && x > s - 4.5 * temps).map((x, k) => Math.round((s - x - (4 - k) * temps) * 1000)));
      juge(`décompte à ${pc} % : quatre clics avant chaque tour (écart en ms à la pulsation)`, JSON.stringify(ec), ec.length >= 2 && ec.flat().every((x) => Math.abs(x) < 25));
    }
    // un clic juste après un changement de vitesse, pendant qu'elle se prépare : il compte
    await p.keyboard.press('b');
    const saut = await p.evaluate(async () => { const M = repetition.repere.mesures; repetition.changeTempo(repetition.base * 0.8); repetition.va(M[9].debut); await new Promise((ok) => setTimeout(ok, 900)); return [repetition.moteur.enMarche, repetition.moteur.position === M[9].debut]; });
    juge('saut pendant un changement de vitesse', JSON.stringify(saut), saut[0] && saut[1]);
    // vitesse : durée et suivi, sans boucle ; + et − au clavier
    await clic('#rep-compte');
    const lu = await p.evaluate(() => [repetition.base, repetition.unite, document.querySelector('#rep-bpm').value]);
    juge('tempo des pistes lu dans le repère (240 à la noire), 80 % affiché', JSON.stringify(lu), lu.join() === '240,noire,192');
    for (const pc of [50, 70, 125, 200, 85]) {
      await p.evaluate((v) => { repetition.changeTempo(repetition.base * v / 100); return repetition.va(repetition.repere.mesures[1].debut); }, pc); await pause(250);
      const x = await releve(pc === 50 ? 13 : pc === 200 ? 4.5 : pc > 100 ? 7 : 9, pc > 100 ? 0.3 : 0.5), q = x.quand, k = q.length - 1, reel = (q[k] - q[0]) / k;
      juge(`vitesse ${pc} % : durée (écart en %, moins de 0,5)`, `${((reel * pc / 100 - 1) * 100).toFixed(3)} sur ${k} mesures`, k >= 5 && Math.abs(reel * pc / 100 - 1) < 0.005);
      const e = x.ecarts.map((y) => y[1]);
      juge(`vitesse ${pc} % : écart surlignage - son (ms, moins de 50)`, JSON.stringify(e), e.length >= 4 && e.every((y) => y != null && Math.abs(y) < 50));
    }
    await p.keyboard.press('+'); const plus = await p.evaluate(() => repetition.tempo);
    await p.keyboard.press('-'); await p.keyboard.press('-'); const moins = await p.evaluate(() => repetition.tempo);
    juge('touches + et − (de 204)', `${plus} puis ${moins}`, plus === 209 && moins === 199);
    // champ du tempo tapé au clavier, borné au double ; « Revenir à 240 » rend le tempo des pistes, sans étirement
    await p.$eval('#rep-bpm', (e) => { e.scrollIntoView({ block: 'center' }); e.focus(); e.select(); }); await p.keyboard.type('900'); await p.keyboard.press('Enter'); await pause(300);
    const tape = await p.evaluate(() => [repetition.tempo, repetition.moteur.vitesse, document.querySelector('#rep-bpm').value, document.querySelector('#rep-origine').hidden]);
    await clic('#rep-origine'); await pause(300);
    const rendu = await p.evaluate(() => [repetition.choix.tempo, repetition.moteur.vitesse, document.querySelector('#rep-origine').hidden, repetition.moteur.enMarche]);
    juge('tempo tapé (900, borné à 480), puis « Revenir à »', JSON.stringify([tape, rendu]), tape.join() === '480,2,480,false' && rendu[0] === null && rendu[1] === 1 && rendu[2] && rendu[3]);
    await p.evaluate(() => document.activeElement?.blur());
    await p.keyboard.press(' '); await pause(100);
    const fleches = [];
    await p.evaluate(() => repetition.va(repetition.repere.mesures[4].debut));
    for (const f of ['ArrowRight', 'ArrowRight', 'ArrowLeft']) { await p.keyboard.press(f); await pause(80); fleches.push(await p.evaluate(() => repetition.rang)); }
    juge('Espace (pause) et flèches', `${await p.evaluate(() => repetition.moteur.enMarche)}, mesures ${fleches}`, !(await p.evaluate(() => repetition.moteur.enMarche)) && fleches.join() === '5,6,5');
    await photo('boucle');
  }

  // hauteur : notes tenues, une voix à la fois
  async function hauteur() {
    await ouvre(ID);
    await p.evaluate(() => { repetition.choix.compte = false; });
    await clic('#rep-jouer'); await p.waitForFunction('repetition.moteur.enMarche', { timeout: 40000 });
    for (const pc of [100, 50, 70, 85, 125, 150, 200]) {
      const cents = [];
      for (const v of [0, 2]) {
        cents.push(await p.evaluate(async (vitesse, k) => {
          const L = repetition, M = L.moteur, ctx = M.ctx, N = 32768;
          L.changeTempo(L.base * vitesse / 100); L.choix.reglages = Object.fromEntries(L.repere.voix.map((y, i) => [y.nom, { muet: i !== k }])); L.applique();
          await L.va(L.repere.mesures[3].debut);
          const a = ctx.createAnalyser(); a.fftSize = N; a.smoothingTimeConstant = 0; M.sortie.connect(a);
          await new Promise((ok) => setTimeout(ok, 1500));
          const s = new Float32Array(N / 2); a.getFloatFrequencyData(s); M.sortie.disconnect(a);
          let i = 1; for (let j = 1; j < s.length - 1; j++) if (s[j] > s[i]) i = j;
          const f = (i + 0.5 * (s[i - 1] - s[i + 1]) / (s[i - 1] - 2 * s[i] + s[i + 1])) * ctx.sampleRate / N;
          return +(1200 * Math.log2(f / (440 * 2 ** ((L.repere.voix[k].notes[4][2] - 69) / 12)))).toFixed(1);
        }, pc, v));
      }
      juge(`vitesse ${pc} % : hauteur (cents, moins de 10)`, JSON.stringify(cents), cents.every((x) => Math.abs(x) < 10));
    }
  }
  // enregistrements de la page : la partition suit celui qu'on écoute (projet « vif », une mesure par seconde)
  async function enregistrements(id) {
    await ouvre(id);
    await clic('.repetition h2');  // un geste, comme le ferait le choriste, autorise le son
    for (const [k, nom] of [[0, 'normal'], [1, 'lent x0.7']]) {
      const r = await p.evaluate(async (rang) => {
        const pistes = repetition.pistes, a = pistes[rang].audio; a.scrollIntoView({ block: 'end' });
        const ctx = window.ctxBanc ??= new AudioContext(), N = 4096, x = new Float32Array(N), an = ctx.createAnalyser(); an.fftSize = N;
        ctx.createMediaElementSource(a).connect(an); an.connect(ctx.destination);
        // la levée (0,25 s) tombe dans le temps mort entre deux attaques : la mesure qui la suit n'est pas jugée
        const attaques = [], vues = [], recul = []; let der = -1, vu = -1, avant = -1;
        const lit = setInterval(() => { an.getFloatTimeDomainData(x); const t = ctx.currentTime;
          for (let i = 200; i < N; i++) { const q = t - (N - i) / ctx.sampleRate; if (Math.abs(x[i]) > 0.02 && q > der + 0.5) {
            let calme = true; for (let j = i - 200; j < i - 10; j++) if (Math.abs(x[j]) > 0.02) { calme = false; break; } if (calme) attaques.push(q); der = q; } } }, 20);
        await a.play(); const fin = performance.now() + 9000;
        await new Promise((ok) => { const f = () => {
          const g = document.querySelector('.mesure-jouee')?.parentNode, m = repetition.gMesures.indexOf(g), T = document.querySelector('.trait-lecture').getBoundingClientRect();
          if (m !== vu) { if (vu > 0) vues.push([m, ctx.currentTime]); vu = m; } else if (T.left < avant - 0.5) recul.push(m);
          avant = T.left; performance.now() < fin ? requestAnimationFrame(f) : ok(); }; f(); });
        clearInterval(lit);
        const v = document.querySelector('#rep-partition').getBoundingClientRect(), b = document.querySelector('#rep-jouer');
        return { vitesse: pistes[rang].vitesse, seuls: pistes.filter((y) => !y.audio.paused).length, bouton: b.textContent, recul: recul.length,
          visible: v.top >= 0 && v.top < innerHeight * 0.6, ecarts: vues.map(([, t]) => Math.round(1000 * attaques.map((u) => t - u - (ctx.outputLatency || 0)).sort((u, w) => Math.abs(u) - Math.abs(w))[0])) };
      }, k);
      juge(`enregistrement ${nom} : écart surlignage - son (ms, moins de 50)`, JSON.stringify(r.ecarts), r.ecarts.length >= 4 && r.ecarts.every((e) => e != null && Math.abs(e) < 50));
      juge(`enregistrement ${nom} : une seule écoute, partition à l'écran, trait sans recul`, `${r.seuls}, ${r.visible}, ${r.recul}, « ${r.bouton} », x${r.vitesse}`,
        r.seuls === 1 && r.visible && !r.recul && r.bouton.includes('Pause') && r.vitesse === (k ? 0.7 : 1));
      await photo(`enregistrement-${k}`);
    }
    // le bouton du lecteur met l'enregistrement en pause ; un clic sur une mesure y déplace l'enregistrement lent
    const allume = await tenus(); await clic('#rep-jouer'); const eteint = await tenus();
    juge('écran gardé allumé pendant un enregistrement, rendu à la pause', `${allume} puis ${eteint}`, allume === 1 && eteint === 0);
    const saut = await p.evaluate(async () => {
      const L = repetition, g = L.gMesures[7], r = g.querySelector('g.staff > path').getBoundingClientRect(), pause = L.suivi.audio.paused;
      L.clic({ clientX: r.left + r.width / 2, clientY: r.top + 4 }); await new Promise((ok) => setTimeout(ok, 500));
      const T = L.trait.getBoundingClientRect(), n = g.querySelector('g.notehead').getBoundingClientRect();
      return { pause, rang: L.rang, t: +(L.instant() - L.repere.mesures[7].debut).toFixed(3), trait: +(T.left + T.width / 2 - n.left - n.width / 2).toFixed(1) };
    });
    juge('enregistrement : pause, puis clic sur une mesure (trait sur la note, px)', JSON.stringify(saut), saut.pause && saut.rang === 7 && Math.abs(saut.t) < 0.02 && Math.abs(saut.trait) < 3);
    await clic('#rep-lache'); await pause(100);
    const rendu = await p.evaluate(() => [repetition.suivi, document.querySelector('#rep-suivi').hidden, repetition.rang]);
    juge('« Revenir aux voix réglables » garde la place', JSON.stringify(rendu), rendu[0] === null && rendu[1] && rendu[2] === 7);
    // et le mélange, relancé, fait taire l'enregistrement
    await clic('#rep-jouer'); await p.waitForFunction('repetition.moteur.enMarche', { timeout: 40000 });
    const melange = await tenus();
    const seul = await p.evaluate(async () => { const a = repetition.pistes[0].audio; await a.play(); await new Promise((ok) => setTimeout(ok, 200)); const x = [repetition.moteur.enMarche, a.paused]; document.querySelector('[data-mode="choeur"]').click(); await new Promise((ok) => setTimeout(ok, 200)); return [...x, a.paused]; });
    juge("mélange et enregistrement jamais ensemble ; l'équilibre rend la main au mélange", JSON.stringify(seul), !seul[0] && !seul[1] && seul[2]);
    const rienNeJoue = await tenus();
    // un enregistrement qui joue quand on quitte l'étape : l'écran est rendu
    await p.evaluate(() => repetition.pistes[0].audio.play()); const relu = await tenus();
    await p.evaluate(() => { location.hash = '#/'; }); const parti = await tenus();
    juge("écran : mélange, puis enregistrement qui prend la suite et s'arrête ; relancé ; étape quittée", [melange, rienNeJoue, relu, parti].join(), [melange, rienNeJoue, relu, parti].join() === '1,0,1,0');
    await ouvre(id);
    // téléphone : pendant l'écoute d'un enregistrement, le bouton Pause et toute la partition visible tiennent à l'écran
    const avantVue = p.viewport(); await p.setViewport({ width: 390, height: 700 }); await pause(1500);
    const tel = await p.evaluate(async () => {
      const a = repetition.pistes[0].audio; a.scrollIntoView({ block: 'end' }); await a.play(); await new Promise((ok) => setTimeout(ok, 1500));
      const v = document.querySelector('#rep-partition').getBoundingClientRect(), b = document.querySelector('#rep-jouer').getBoundingClientRect(), t = document.querySelector('.trait-lecture').getBoundingClientRect();
      const r = { bouton: Math.round(b.top), haut: Math.round(v.top), bas: Math.round(v.bottom), trait: [Math.round(t.top), Math.round(t.bottom)], ecran: innerHeight }; document.querySelector('#rep-lache').click();
      return { ...r, reglages: document.querySelector('.rep-outils').offsetHeight > 0 };
    });
    juge("téléphone : Pause et partition entières à l'écran pendant un enregistrement ; réglages rendus ensuite", JSON.stringify(tel), tel.bouton >= 0 && tel.haut > 0 && tel.bas <= tel.ecran && tel.trait[0] >= 0 && tel.trait[1] <= tel.ecran && tel.reglages);
    await p.setViewport(avantVue ?? { width: 1280, height: 900 });
  }
  // --- huit voix : toutes visibles ensemble dans le cadre, et le cadre à l'écran pendant l'écoute ---
  async function huitVoix() {
    const avant = p.viewport();
    for (const [nom, width, height] of [['portable', 1366, 650], ['grand écran', 1920, 1000], ['téléphone', 390, 760]]) {
      await p.setViewport({ width, height }); await ouvre(HUIT);
      await p.evaluate(() => { scrollTo(0, 0); repetition.choix.compte = false; });
      await p.$eval('#rep-jouer', (b) => b.click());
      await p.waitForFunction('repetition.moteur.enMarche', { timeout: 20000 }); await pause(1200);
      // ce qui se voit : de la première ligne de la première portée aux paroles de la dernière
      const vue = () => p.evaluate(() => {
        const v = document.querySelector('#rep-partition').getBoundingClientRect(), g = repetition.gMesures[repetition.rang], b = document.querySelector('#rep-jouer').getBoundingClientRect();
        const s = [...g.querySelectorAll('g.staff > path, g.verse')].map((x) => x.getBoundingClientRect());
        return { portees: g.querySelectorAll('g.staff').length, cadre: [v.top, v.bottom].map(Math.round), voix: [Math.min(...s.map((x) => x.top)), Math.max(...s.map((x) => x.bottom))].map(Math.round), bouton: Math.round(b.top), ecran: innerHeight };
      });
      const debut = await vue(); await photo(`huit-${width}`);
      await p.evaluate(() => repetition.va(repetition.repere.mesures[repetition.repere.mesures.length - 12].debut)); await pause(500);
      const fin = await vue(); await photo(`huit-${width}-fin`);
      juge(`huit voix ensemble à l'écran, début et fin (${nom})`, JSON.stringify([debut, fin]), [debut, fin].every((r) => r.portees === 8
        && r.voix[0] >= r.cadre[0] && r.voix[1] <= r.cadre[1] && r.cadre[1] <= r.ecran && r.bouton >= 0));
      await p.$eval('#rep-jouer', (b) => b.click());
      const ms = await p.evaluate(async () => {
        const el = document.querySelector('#rep-partition'), t = performance.now(); await rendXml(el, repetition.xml);
        const u = performance.now(); await repetition.dessinePartition(); return [u - t, performance.now() - u].map(Math.round);
      });
      juge(`huit voix, 74 mesures : une gravure, puis l'affichage complet (ms, pour mémoire) (${nom})`, ms.join(', '), true);
    }
    // fenêtre rapetissée : la partition s'y adapte d'elle-même
    await p.setViewport({ width: 1366, height: 900 }); await ouvre(HUIT);
    await p.setViewport({ width: 1366, height: 600 }); await pause(1500);
    const [h, s] = await p.evaluate(() => [document.querySelector('#rep-partition').clientHeight, repetition.gMesures[0].closest('g.system').getBoundingClientRect().height].map(Math.round));
    juge('huit voix, fenêtre rapetissée : système dans le cadre, cadre dans la fenêtre', `${s} dans ${h} px`, s <= h && h < 600);
    await p.setViewport(avant ?? { width: 1280, height: 900 });
  }
  if (PARTIE === 'boucle') await boucle(); else if (PARTIE === 'hauteur') { await hauteur(); await enregistrements(ANCIEN); await huitVoix(); } else {
  await p.goto(adresse);
  await p.waitForFunction('repetition?.gMesures?.length', { timeout: 40000 });
  const nb = await p.evaluate(() => [repetition.gMesures.length, repetition.repere.mesures.length]);
  juge('mesures affichées / repère', nb.join(' / '), nb[0] === nb[1]);
  await photo('ouvert');

  // écoute par un vrai clic
  await clic('#rep-jouer');
  await p.waitForFunction('repetition.moteur.enMarche', { timeout: 40000 });
  const ecranJoue = await tenus();
  const debut = await releve(17);
  await photo('joue');

  // le surlignage tient dans sa mesure, même quand un texte (« m. 1 (2e fois) ») en déborde
  const deborde = await p.evaluate(() => { let pire = 0; for (let i = 0; i + 1 < repetition.gMesures.length; i++) {
    const m = repetition.repere.mesures; repetition.rang = -1; repetition.montre(m[i].debut);
    const r = document.querySelector('.mesure-jouee').getBoundingClientRect(), s = repetition.gMesures[i + 1].querySelector('g.staff > path').getBoundingClientRect();
    if (s.top < r.bottom && s.left > r.left) pire = Math.max(pire, r.right - s.left); } return +pire.toFixed(1); });
  // retour à la mesure jouée, en haut : sinon le défilement « à la main » qui suit ne déplacerait rien
  await p.waitForFunction('document.querySelector("#rep-partition").scrollTop < 100', { timeout: 6000 }); await pause(300);
  juge('surlignage : débord sur la mesure suivante (px)', deborde, deborde <= 1);

  // clic sur une mesure proche de la fin, au son en marche
  const cible = await p.evaluate(async () => {
    const i = repetition.gMesures.length - 6, vol = document.querySelector('#rep-partition');
    vol.scrollTop += repetition.gMesures[i].getBoundingClientRect().top - vol.getBoundingClientRect().top - 60;
    vol.scrollIntoView({ block: 'center' });
    // plus d'une mesure (4 s) : le défilement à la main doit tenir pendant que le son continue
    const voulu = vol.scrollTop; if (voulu < 300) throw new Error('partition trop courte pour ce banc'); await new Promise((ok) => setTimeout(ok, 4600));
    const tenu = Math.abs(vol.scrollTop - voulu);
    const r = repetition.gMesures[i].getBoundingClientRect();
    return { tenu, i, x: r.left + r.width * 0.6, y: r.top + r.height / 2, debut: repetition.repere.mesures[i].debut };
  });
  juge('défilement à la main respecté pendant l’écoute (px de recul)', cible.tenu, cible.tenu < 2);
  await p.mouse.click(cible.x, cible.y);
  await pause(300);
  const parti = await p.evaluate(() => [repetition.rang, repetition.moteur.position]);
  juge('clic sur une mesure : mesure et instant de départ', `${parti[0]} à ${parti[1].toFixed(2)} s (voulu ${cible.i} à ${cible.debut})`,
    parti[0] === cible.i && Math.abs(parti[1] - cible.debut) < 1e-6);
  const fin = await releve(14);
  // le suivi reprend : la mesure jouée est à l'écran
  const visible = await p.evaluate(() => { const v = document.querySelector('#rep-partition').getBoundingClientRect(), m = document.querySelector('.mesure-jouee').getBoundingClientRect(); return m.top >= v.top - 1 && m.bottom <= v.bottom + 1; });
  juge('mesure jouée visible', visible, visible);
  await photo('fin');
  for (const [nom, r, mini] of [['au début', debut, 2], ['à la fin (5 min)', fin, 2]]) {
    const e = r.ecarts.map((x) => x[1]);
    juge(`écart surlignage - son ${nom} (ms, moins de 50)`, `${JSON.stringify(e)}, ${r.attaques} attaques, carte son ${Math.round(r.latence * 1000)} ms`,
      e.length >= mini && e.every((x) => x != null && Math.abs(x) < 50));
  }

  // retard du MP3 dans chaque voix décodée : première et dernière attaque contre le repère
  const retards = await p.evaluate(() => repetition.moteur.sons.map((s, k) => {
    const x = s.getChannelData(0), n = repetition.repere.voix[k].notes, F = s.sampleRate;
    return [n[0], n[n.length - 1]].map(([t]) => {
      const a = Math.round(t * F); let max = 0;
      for (let i = a; i < a + 6000; i++) max = Math.max(max, Math.abs(x[i]));
      for (let i = a - 2000; i < a + 6000; i++) if (Math.abs(x[i]) > max * 0.3) return i - a;
      return null; });
  }));
  const plat = retards.flat(), attendu = await p.evaluate(() => Math.round(RETARD_MP3 * 44100));
  juge('retard du MP3 par voix, début et fin (échantillons)', `${JSON.stringify(retards)}, page : ${attendu}`,
    plat.every((x) => x != null && Math.abs(x - attendu) < 100) && Math.max(...plat) - Math.min(...plat) < 44);

  // pause : l'instant ne bouge plus ; équilibre ; ma voix seule ; réglages retenus au rechargement
  await clic('#rep-jouer');
  const t1 = await p.evaluate(() => repetition.moteur.instant()); await pause(400);
  const t2 = await p.evaluate(() => repetition.moteur.instant());
  const ecranPause = await tenus();
  juge('écran gardé allumé pendant le mélange, rendu à la pause', `${ecranJoue} puis ${ecranPause}`, ecranJoue === 1 && ecranPause === 0);
  juge('pause', `${t1.toFixed(2)} puis ${t2.toFixed(2)} s`, t1 === t2 && t1 > cible.debut);
  const gains = () => p.evaluate(async () => { await new Promise((ok) => setTimeout(ok, 300)); return repetition.moteur.canaux.map((c) => +c.g.gain.value.toFixed(2)); });
  await p.select('#rep-ma', 'Alto'); const g1 = await gains();
  await clic('[data-mode="sans"]'); const g2 = await gains();
  await clic('#rep-jouer'); await p.waitForFunction('repetition.moteur.enMarche');  // et pendant l'écoute
  await clic('[data-mode="choeur"]'); const g3 = await gains();
  await clic('[data-mode="sans"]'); const g4 = await gains();
  await clic('#rep-jouer');
  juge('équilibre (Alto devant, sans Alto ; en écoute : chœur, sans Alto)', JSON.stringify([g1, g2, g3, g4]),
    [g1, g2, g3, g4].map(String).join(' ') === '0.32,1,0.32 0.6,0,0.6 0.6,0.6,0.6 0.6,0,0.6');
  await clic('#rep-seule');
  await p.waitForFunction('repetition.gMesures[0]?.isConnected && repetition.gMesures[0].querySelectorAll("g.staff").length === 1', { timeout: 20000 }).catch(() => {});
  const portees = await p.evaluate(() => repetition.gMesures[0].querySelectorAll('g.staff').length);
  juge("n'afficher que ma voix : portées par mesure", portees, portees === 1);
  await p.reload(); await p.waitForFunction('repetition?.gMesures?.length', { timeout: 40000 });
  const retenu = await p.evaluate(() => [repetition.choix.ma, repetition.choix.mode, repetition.choix.vue]);
  juge('réglages retenus', retenu.join(', '), retenu.join() === 'Alto,sans,mienne');
  await p.setViewport({ width: 390, height: 800 }); await p.reload(); await p.waitForFunction('repetition?.gMesures?.length', { timeout: 40000 });
  const large = await p.evaluate(() => document.documentElement.scrollWidth);
  juge('petit écran : rien ne dépasse', `${large} px pour 390`, large <= 390);
  await photo('petit');
  // quitter l'étape arrête le son et libère la mémoire
  await p.evaluate(() => { location.hash = '#/'; }); await pause(500);
  juge("lecteur fermé en quittant l'étape", await p.evaluate(() => String(repetition)), await p.evaluate(() => repetition === null));
  // pistes d'avant le lecteur
  await p.setViewport({ width: 1280, height: 900 });
  await p.evaluate((i) => { location.hash = `#/p/${encodeURIComponent(i)}/4`; }, ANCIEN);
  await p.waitForSelector('#rep-prepare', { timeout: 20000 }); await photo('ancien');
  await clic('#rep-prepare');
  await p.waitForFunction('repetition?.gMesures?.length', { timeout: 40000 }).catch(() => {});
  const ancien = await p.evaluate(() => repetition?.gMesures?.length ?? 0);
  juge("pistes d'avant : « Préparer le lecteur » l'ouvre (mesures)", ancien, ancien === 10);
  }
  juge(`erreurs de la page (${PARTIE})`, erreurs.length ? JSON.stringify(erreurs) : 'aucune', !erreurs.length);
  console.log(JSON.stringify({ criteres }));
} catch (e) { console.error(e, JSON.stringify(criteres), JSON.stringify(erreurs)); code = 1; }
clearTimeout(garde);
await nav.close().catch(() => {});
try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 }); } catch { /* profil encore tenu */ }
process.exit(code);
