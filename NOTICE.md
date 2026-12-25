# Composants tiers

Chaque composant garde sa propre licence. Sauf Signalsmith Stretch, recopié ici avec sa licence en tête de fichier, et les sons du piano,
ils sont installés à part ou chargés à l'exécution.

| Composant | Licence |
|---|---|
| Voix Albus Korde from LUNAI Project et Llane Crow from LUNAI Project | CC BY-NC-SA 4.0 |
| Piano `appli/moteur/piano.npz` : « Salamander Grand Piano » d'Alexander Holm (https://github.com/sfzinstruments/SalamanderGrandPiano), sons modifiés (une nuance, raccourcis, allégés, accordés) | CC BY 3.0 |
| PyMuPDF | AGPL-3.0 |
| homr, Audiveris | AGPL-3.0 |
| espeak-ng (`espeakng-loader`, `@echogarden/espeak-ng-emscripten`) | GPL-3.0 |
| paquet `cmudict` | GPL-3.0 ou ultérieure |
| `lameenc`, `@breezystack/lamejs`, Verovio | LGPL-3.0 |
| Signalsmith Stretch (`appli/web/signalsmith-stretch.js`) | MIT |
| Pyodide | MPL-2.0 |
| `phonemizer`, PaddleOCR / RapidOCR (PP-OCR) | Apache-2.0 |
| onnxruntime, `wasm-media-encoders` | MIT |
| music21 | BSD-3-Clause |
| Police Cormorant Garamond | SIL OFL |

Les autres paquets Python de `requirements.txt` gardent leur licence.

`appli/moteur/formes_ref.npz`, `formes_nolets.npz` et `lettres_ref.npz` sont de petites vignettes de symboles et de
lettres, servant à les reconnaître. Les fichiers `*.json` de `appli/moteur/` sont des comptes de mots, de syllabes et
de lettres, sans texte suivi. `textes_connus_latin.txt` contient des textes liturgiques latins du domaine public.
