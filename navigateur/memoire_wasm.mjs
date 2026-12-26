// Mémoire partagée d'onnxruntime-web sur iPhone et iPad.
//
// onnxruntime-web demande une mémoire partagée (calcul à plusieurs fils) d'au plus 65 536 pages, soit 4 Go. Le navigateur
// réserve ces adresses d'avance : une mémoire partagée ne peut pas être déplacée en grandissant. Sur un ordinateur cela ne
// coûte rien ; iOS n'accorde pas autant d'adresses à une page et refuse aussitôt (« RangeError: Out of memory »), avant
// d'avoir chargé un seul modèle : ni chant, ni lecture de scan.
// Ici, une réservation refusée est redemandée plus petite. Le module WebAssembly l'accepte (son maximum déclaré est une
// borne) et onnxruntime grandit dedans comme d'habitude. Rien ne change là où 4 Go sont accordés.
// PALIERS (en pages de 64 Kio) : le premier suffit largement (mesures : rapport interne) ; demander
// davantage prendrait des adresses dont Python et la carte graphique ont besoin.
const PALIERS = [16384, 12288, 8192, 6144];

// reduite : l'appareil a refusé la réservation d'origine (peu d'adresses, donc peu de mémoire par page)
export const memoirePartagee = { reduite: false, max_mo: null, memoire: null };

let Vraie = WebAssembly.Memory;

export function installeMemoire() {
  const Origine = WebAssembly.Memory;
  if (Origine.chorus) return;
  Vraie = Origine;
  const garde = (m, pages) => {
    memoirePartagee.memoire = m;
    memoirePartagee.max_mo = pages / 16;
    return m;
  };
  WebAssembly.Memory = new Proxy(Origine, {
    get: (cible, k) => (k === 'chorus' ? true : Reflect.get(cible, k)),
    construct(cible, [d, ...reste]) {
      if (!d?.shared) return new cible(d, ...reste);
      try {
        return garde(new cible(d, ...reste), d.maximum);
      } catch (e) {
        if (!(e instanceof RangeError)) throw e;
        for (const maximum of PALIERS) {
          if (maximum >= d.maximum || maximum < d.initial) continue;
          try {
            const m = garde(new cible({ ...d, maximum }, ...reste), maximum);
            memoirePartagee.reduite = true;
            console.warn(`Mémoire partagée : ${d.maximum / 16} Mo refusés, ${maximum / 16} Mo accordés.`);
            return m;
          } catch (e2) {
            if (!(e2 instanceof RangeError)) throw e2;
          }
        }
        throw e;
      }
    },
  });
}

// L'appareil refuse-t-il la réservation d'origine (iPhone, iPad) ? Se demande avant qu'onnxruntime-web soit ouvert.
let refus = null;
export function peuDeMemoire() {
  if (refus === null) {
    try { refus = !new Vraie({ initial: 1, maximum: 65536, shared: true }); } catch (e) { refus = e instanceof RangeError; }
  }
  return refus;
}
