// Recyclage des tampons WebGPU d'onnxruntime-web (chantier 07b, rapport rapport interne).
//
// Cause du processus GPU à 2 – 12 Go : onnxruntime-web (moteur « JSEP ») garde en cache les tampons de stockage
// jusqu'à 160 Mio et détruit les plus gros dès qu'il les rend, juste après avoir soumis les calculs qui s'en
// servent. Le GPU a alors du retard sur le JavaScript : un tampon détruit n'est vraiment libéré qu'une fois ces
// calculs finis, et la boucle en a déjà créé d'autres. Les tampons intermédiaires du vocodeur (32 canaux à
// 22 kHz : 200 Mo pour 3 000 trames) s'empilent donc presque tous : 12,7 Go pour une phrase de 3 000 trames, alors
// que le calcul n'en tient jamais plus de 4,5 à la fois. Son cache, lui, ne se vide jamais (ni entre deux calculs,
// ni en fermant les sessions) : jusqu'à 4,4 Go gardés après une longue phrase.
//
// Remède, sans toucher à onnxruntime-web ni aux calculs : un tampon de stockage qu'il détruit est gardé ici et rendu
// au prochain createBuffer de même usage, s'il est assez grand (au plus `ecart` fois la taille demandée : 2, comme
// les tailles arrondies du cache d'onnxruntime, qui lie toujours le tampon entier et donne les formes à part).
// C'est sûr pour la même raison que son propre cache : onnxruntime ne détruit un tampon qu'après avoir soumis tout
// ce qui le lit, et la file du GPU exécute dans l'ordre. De plus, son propre cache est contourné : il range un
// tampon rendu selon sa propriété JavaScript « size » (et ne la lit que là) ; on lui en donne une qui ne tombe sur
// aucune de ses tailles, il le détruit donc, et le tampon arrive ici. vide() rend les tampons gardés au pilote :
// appelé après chaque calcul (les tailles suivent la longueur de la phrase).
const gardes = new Map();  // usage -> [{ b, n }] (n : vraie taille)
const tailles = new WeakMap();
const stats = { crees: 0, recycles: 0, vides_mo: 0, garde_max_mo: 0 };
let garde = 0;
let tenu = 0;  // octets des tampons de stockage pas encore rendus au pilote
let pic = 0;
export function gpuPic() {  // Mo, au plus haut depuis l'appel précédent
  const p = Math.round(pic / 2 ** 20);
  pic = tenu;
  return p;
}
let installe = false;

const recyclable = (usage) => (usage & GPUBufferUsage.STORAGE) !== 0
  && (usage & (GPUBufferUsage.MAP_READ | GPUBufferUsage.MAP_WRITE)) === 0;

// max : octets gardés au plus (essais seulement) : à 0, la page tient moins, mais le pilote garde bien plus (rapport 29)
export function installeRecyclage({ ecart = 2, max = Infinity } = {}) {
  if (installe || typeof GPUDevice === 'undefined') return stats;
  installe = true;
  stats.ecart = ecart;
  const cree = GPUDevice.prototype.createBuffer;
  const detruit = GPUBuffer.prototype.destroy;
  GPUDevice.prototype.createBuffer = function createBuffer(d) {
    if (d.mappedAtCreation || !recyclable(d.usage)) return cree.call(this, d);
    const l = gardes.get(d.usage);
    let k = -1;
    if (l) {
      // le plus petit tampon gardé qui convient
      for (let i = 0; i < l.length; i++) {
        if (l[i].n >= d.size && l[i].n <= d.size * ecart && (k < 0 || l[i].n < l[k].n)) k = i;
      }
    }
    if (k >= 0) {
      const { b, n } = l[k];
      l[k] = l[l.length - 1];
      l.pop();
      stats.recycles += 1;
      garde -= n;
      return b;
    }
    const b = cree.call(this, d);
    stats.crees += 1;
    tailles.set(b, d.size);
    tenu += d.size;
    pic = Math.max(pic, tenu);
    Object.defineProperty(b, 'size', { value: d.size + 1 });
    return b;
  };
  GPUBuffer.prototype.destroy = function destroy() {
    const n = tailles.get(this);
    if (n === undefined) return detruit.call(this);
    if (garde + n > max) {
      tailles.delete(this);
      tenu -= n;
      return detruit.call(this);
    }
    if (!gardes.has(this.usage)) gardes.set(this.usage, []);
    gardes.get(this.usage).push({ b: this, n });
    garde += n;
    stats.garde_max_mo = Math.max(stats.garde_max_mo, Math.round(garde / 1e6));
    return undefined;
  };
  GPUBuffer.prototype.destroy.vraie = detruit;
  return stats;
}

// Rend au pilote les tampons gardés, sauf les plus petits dans la limite de `reste` octets (gardés pour le calcul
// suivant : les recréer coûte du temps ; les gros suivent la longueur de la phrase).
export function vide(reste = 0) {
  const detruit = GPUBuffer.prototype.destroy.vraie;
  if (!detruit) return;
  const tous = [...gardes.values()].flat().sort((x, y) => x.n - y.n);
  let k = 0, somme = 0;
  while (k < tous.length && somme + tous[k].n <= reste) somme += tous[k++].n;
  const garder = new Set(tous.slice(0, k).map((x) => x.b));
  for (const [u, l] of gardes) {
    const r = [];
    for (const x of l) {
      if (garder.has(x.b)) r.push(x);
      else {
        tailles.delete(x.b);
        tenu -= x.n;
        detruit.call(x.b);
      }
    }
    gardes.set(u, r);
  }
  stats.vides_mo += Math.round((garde - somme) / 1e6);
  garde = somme;
}
