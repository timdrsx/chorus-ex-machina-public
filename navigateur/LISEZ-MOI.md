# Chorus ex machina dans le navigateur (chantier 04)

Prototype : faire tourner le moteur de Chorus ex machina dans le navigateur de l'utilisateur, sans serveur de
calcul. Rien ici ne modifie `appli/`.

## Installer (une fois, hors git)

Depuis la racine du dépôt :

```
cd navigateur && npm install && cd ..
node navigateur/prepare.mjs
```

`npm install` met onnxruntime-web, Pyodide 0.29.5, espeak-ng (WASM), l'encodeur MP3 (LAME en WASM) et
puppeteer-core (pour les essais automatiques) dans `navigateur/node_modules/`. `prepare.mjs` télécharge les roues
Python servies localement (PyMuPDF wasm, music21, cmudict…) dans `navigateur/paquets/` et les roues de la
distribution Pyodide à côté de `pyodide.mjs`.

Outils Python d'analyse des modèles (facultatif) :
`uv venv navigateur/.outils && uv pip install --python navigateur/.outils/Scripts/python.exe onnx onnxruntime==1.29.0 numpy`.

Node.js : une version récente (22 ou plus) ; sur une machine sans droits d'installation, l'archive portable de
nodejs.org décompressée dans `%LOCALAPPDATA%/Programs/node-v…` suffit (`banc_navigateur.py` l'y trouve).

Modèles du prototype (hors git, `livraisons/04/modeles/web/`, ~480 Mo), tirés des voix de `outil/voix/` (dont le
modèle de hauteur `linguistique.onnx` + `hauteur.onnx`, chantier 04b ; `prepare_modeles.py hauteur` le refait seul ;
PP-OCR `ppocr.onnx` + `ppocr.json`, chantier 07, tiré de `appli/outils/ppocr` ou `livraisons/05b/ppocr` :
`prepare_modeles.py ppocr`) :

```
navigateur/.outils/Scripts/python.exe -u navigateur/essais/prepare_modeles.py
```

## Lancer le prototype

```
node navigateur/serveur.mjs
```

puis http://127.0.0.1:8643/ dans Chrome (ou Edge) récent. Le serveur ne sert que des fichiers, sur 127.0.0.1 seulement,
avec les en-têtes COOP/COEP du calcul WASM sur plusieurs fils. Choisir un PDF numérique, ou un projet déjà lu par
l'appli, puis « Chanter » : lecture, phonèmes, voix et MP3 sont calculés dans la page. Les voix sont téléchargées
une fois puis gardées dans le cache du navigateur. Les scans restent pour l'appli locale (Audiveris).

Le prototype :
- `index.html`, `index.mjs` : la page ; `moteur_page.mjs` : le moteur vu de la page ;
- `travail.mjs` : le Web Worker où tourne tout le calcul (la page reste fluide ; `?worker=0` le garde dans la page) ;
- `tampons_gpu.mjs` : recyclage des tampons WebGPU d'onnxruntime-web (processus GPU de 12 à 4 Go, chantier 07b) ;
- `synthese.mjs` : Pyodide, onnxruntime-web (vocodeur par morceaux sur les longues phrases ; modèle de hauteur de la
  voix : partie linguistique en WASM, flot en WebGPU, `?ht=wasm` pour le flot en WASM ; `?cache=` mode de cache des
  tampons WebGPU, `?ort=webgpu` moteur WebGPU natif d'onnxruntime-web, essais du chantier 04b), espeak-ng et LAME en WASM ;
- `py/synthese_web.py` : ce qui remplace onnxruntime, espeak-ng et lameenc pour le moteur Python, qui reste tel quel.

## Banc navigateur / Python (`essais/`)

| Essai | Commande (depuis la racine) |
|---|---|
| **Banc d'identité en une commande** (PDF lu et chanté en natif et dans Chrome, même bruit ; code 1 si écart, 2 si impossible ici) | `.venv/Scripts/python.exe -X utf8 navigateur/essais/banc_navigateur.py [--json f] [--ep webgpu\|wasm] [<PDF> ...]` |
| Python sur iPhone (`appels_python.mjs` : appels rapides, tâche qui rend la main) | `node navigateur/essais/appels_ios.mjs` (~15 s, sans navigateur) |
| Mémoire partagée refusée par iOS (`memoire_wasm.mjs`) | `pytest tests/test_memoire_wasm.py` (~2 s) ; dans Chrome `node site/essais/chant_iphone.mjs` (~25 s) |
| Projets du banc (PDF du réglage lus par l'appli) | `.venv/Scripts/python.exe -X utf8 navigateur/essais/projets_essai.py "<PDF>" ...` |
| Banc complet : 2 rendus Python, rendu « même bruit », navigateur WebGPU (et WASM), comparaison | `node navigateur/serveur.mjs --depot`, puis `node navigateur/essais/banc.mjs [--wasm id,id] <projet> ...` |
| Un rendu Python | `.venv/Scripts/python.exe -X utf8 navigateur/essais/rendu_python.py <projet> python\|meme_bruit [graine] [fils] [nom]` |
| Un rendu navigateur | `pilote.mjs "http://127.0.0.1:8643/?auto=1&projet=<id>&ep=webgpu&graine=1&depot=navigateur_webgpu"` |
| PDF lu puis chanté dans le navigateur | `pilote.mjs "http://127.0.0.1:8643/?auto=1&pdf=<chemin dans la base>&ep=webgpu&graine=1&depot=pdf_webgpu"` |
| MusicXML lu dans le navigateur, résultats rangés sous le projet natif | `pilote.mjs "http://127.0.0.1:8643/?auto=1&fichier=<adresse du .musicxml>&ep=webgpu&graine=1&dossier=<projet natif>&depot=navigateur_webgpu"` |
| Projet natif tiré d'un fichier dérivé (MusicXML exporté d'un .mscz) | `projets_essai.py "<fichier>=<fichier de la base>"` |
| Vocodeur par morceaux contre vocodeur d'un bloc | `navigateur/.outils/Scripts/python.exe -u navigateur/essais/vocodeur_morceaux.py 1024 0 8 16 32 64` |
| Comparaison d'un projet | `.venv/Scripts/python.exe -X utf8 navigateur/essais/compare_synthese.py <projet>` |
| Tableau de tous les projets (phonèmes, hauteur, onde, controle_chant, temps) | `.venv/Scripts/python.exe -X utf8 navigateur/essais/tableau_synthese.py [navigateur_webgpu\|navigateur_wasm] [--json f]` |
| Toute la base lue dans Chrome | `pilote.mjs "http://127.0.0.1:8643/banc/lecture_base.html?part=0&parts=2"` (et `part=1`), puis `compare_lecture.py navigateur` ; `&f=<morceau du chemin>` (répétable) : quelques PDF seulement, dans `navigateur_<part>_extrait.json` (à sortir du dossier avant `compare_lecture.py`, qui le lirait aussi) |
| Tempo écrit lu dans Chrome contre natif | `essais/banc_tempo.py pdf livraisons/04/synthese/lecture/navigateur_0.json` contre `… pdf livraisons/04/lecture_natif.json` |
| Temps d'un appel de PP-OCR dans le navigateur | `pilote.mjs "http://127.0.0.1:8643/banc/ppocr_temps.html?fils=1,4&ep=wasm,webgpu&L=320,1024,3616"` |
| Mémoire du processus GPU, modèle par modèle (relevé toutes les 200 ms ; chantier 07b) | `node navigateur/essais/memoire_gpu.mjs "http://127.0.0.1:8643/banc/memoire_gpu.html?modele=vocodeur&pool=2&l=500,1000,3000"` |
| Mémoire du processus GPU d'un chant entier (`&tampons=onnx` : sans le recyclage de `tampons_gpu.mjs`) | `node navigateur/essais/memoire_gpu.mjs "http://127.0.0.1:8643/?auto=1&projet=<id>&ep=webgpu&graine=1&depot=<variante>"` |
| Deux rendus navigateur identiques au bit près ? | `.venv/Scripts/python.exe -X utf8 navigateur/essais/compare_variantes.py <projet> <variante A> <variante B>` |

Résultats : `livraisons/04/synthese/<projet>/<variante>/` (audio brut des lignes, MP3, `journal.json`) et
`comparaison.json`.

## Essais de faisabilité (`faisabilite/`)

| Essai | Commande (depuis la racine) |
|---|---|
| Modules du moteur sous Pyodide | `node navigateur/faisabilite/pyodide_paquets.mjs` |
| Lecture de toute la base sous Pyodide | `node navigateur/faisabilite/pyodide_lecture.mjs <part> 3` (×3), puis `compare_lecture.py` |
| Lecture native de référence | `.venv/Scripts/python.exe -X utf8 navigateur/faisabilite/lecture_empreinte.py livraisons/04/lecture_natif.json` |
| DiffSinger dans Chrome | `fixture_phrase.py`, puis `node navigateur/faisabilite/pilote.mjs "http://127.0.0.1:8643/faisabilite/onnx_essai.html?ep=wasm&fils=3"` |
| homr dans Chrome | `fixture_homr.py`, puis `pilote.mjs ".../faisabilite/homr_essai.html?ep=wasm&fils=3"` |
| espeak-ng WASM contre natif | `mots_paroles.py`, `espeak_natif.py`, puis `node navigateur/faisabilite/espeak_compare.mjs` |
| Pyodide dans Chrome (PDF, JSPI) | `pilote.mjs ".../faisabilite/pyodide_essai.html?pdf=<chemin dans la base>"` |
| Écart naturel Python / Python (étalon) | `.venv/Scripts/python.exe -X utf8 navigateur/faisabilite/ecart_python.py locus 3` |
| Temps natif | `.venv/Scripts/python.exe -X utf8 navigateur/faisabilite/temps_natif.py locus 1 3 6` |
| DiffSinger WebGPU (modèle coupé) | `.outils/.../python.exe navigateur/faisabilite/coupe_acoustique.py llane locus 1`, puis `pilote.mjs ".../faisabilite/onnx_essai.html?fixture=locus&ep=webgpu&modele=coupe"` |
| Poids en float16 | `.outils/.../python.exe navigateur/faisabilite/poids_fp16.py locus`, puis `onnx_essai.html?...&modele=fp16` |
| Défaut WebGPU isolé | `mini_webgpu.py locus 1 n0-39`, puis `pilote.mjs ".../faisabilite/mini_webgpu.html?cas=n0-39&ep=webgpu"` (`&ort=` : autre version) |
| homr, décodeur en WASM | `pilote.mjs ".../faisabilite/homr_essai.html?ep=webgpu&dec=wasm"` |
| Cache API et OPFS | `pilote.mjs ".../faisabilite/cache_essai.html"` |
| MP3 en WASM | `node navigateur/faisabilite/mp3_essai.mjs` |

`pilote.mjs` lance un Chrome sans tête avec un profil jetable 
dans le dossier temporaire (variable `PROFILS`), effacé à la fin ; `CHROME=<chemin de msedge.exe>` pour Edge. Il
relève toutes les 5 s la mémoire de tous les processus du navigateur (`memoire_processus` : pic de la mémoire
privée, carte graphique intégrée comprise). Les versions 1.23.2 et 1.27.0 d'onnxruntime-web (comparaison du défaut WebGPU) sont dans
`navigateur/autres_ort/` (`npm pack`, hors git).
