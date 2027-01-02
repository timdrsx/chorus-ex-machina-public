# Site public de Chorus ex machina (chantier 07c)

Le site ne fait que servir des fichiers : tout le calcul (lecture, voix, MP3) se fait dans le navigateur (Pyodide,
onnxruntime-web). Hébergement prévu : Cloudflare Pages (`*.pages.dev`). **Rien n'est déployé par ce dossier.**

## Contenu

| Fichier | Rôle |
|---|---|
| `assemble.mjs` | assemble le dossier à déployer (`site/dist/`, hors git) : pages, appli, moteur, voix, modèles en morceaux, `_headers`, `_routes.json`, manifeste des fichiers, service worker versionné |
| `gabarit.html`, `pages/fr/*.html` | pages du site (accueil, crédits, licence, mentions légales, vie privée, 404) |
| `textes/fr.json` | textes de l'habillage et des scripts (traduire = copier `pages/fr/` et `textes/fr.json`) |
| `web/site.mjs` | module de chaque page : service worker, compteur, case « Ne pas me compter », premier chargement (`pret()`) |
| `web/sw.js` | service worker : site hors ligne, gros fichiers recollés, listes de dossiers |
| `web/entree-web.js` | entrée de `/chanter/` (interface complète, défaut) : pose `window.CHORUS_AVANT_MOTEUR`, qui appelle `pret()` |
| | la carte d'installation de `pret()` va dans `#preparation` ; tant que `CHORUS_SITE.pret` n'est pas tenu, `app.js` montre `vuePreparation()` et le champ de dépôt n'existe pas |
| `web/entree-prototype.mjs` | entrée de `/chanter/` avec `--appli prototype` : `pret()` puis le prototype `navigateur/index.mjs` |
| `web/site.css`, `web/icone-*.png` | habillage (palette d'`appli/web/style.css`) et icônes de l'appli installable (`outils/icones.py`) |
| `functions/partage.js`, `web/partage.mjs`, `web/ecoute.mjs` | partage d'un chant par lien (`/ecoute/#<id>.<clé>`) : contenu chiffré dans le navigateur, rangé dans R2 (`PARTAGES`), fiche dans D1 ; effacé après 183 jours ou par son auteur |
| `functions/signale.js`, `web/signale.mjs`, `signalements.mjs` | « Signaler un problème » : envoi dès l'appui, puis détail et partition facultatifs (D1 `signalements`, R2 `signalement-<id>`, trois mois) ; `signalements.mjs` les lit depuis cet ordinateur |
| `functions/compte.js`, `d1/schema.sql` | compteur (Pages Function + base D1) : des totaux par jour, rien d'autre |
| `wrangler.toml` | configuration Cloudflare (identifiant de la base à remplir) |
| `essais/serveur_site.mjs` | faux Cloudflare Pages local (fichiers, `_headers`, redirections, Function sur SQLite) |
| `essais/compteur_essai.mjs` | essai du compteur (~1 s) |
| `essais/hors_ligne.mjs` | banc complet dans Chrome, en une commande |
| `essais/lecture_fluide.mjs` | gel du moteur pendant la lecture de PDF numériques (délai des réponses ; chantier 07b, rapport interne) ; `--iphone` : par les chemins que Pyodide réserve à iOS (`28-lecture-iphone.md`) |
| `essais/captures_mobile.mjs` | captures de chaque écran à la taille d'un téléphone (ou d'un ordinateur : `--largeur 1280 --hauteur 800`) ; échoue si un fichier peut être déposé avant que le site soit prêt, si un écran déborde ou si la page fait une erreur |
| `essais/maj_site.mjs` | passage d'une version du site à la suivante (bandeau « Recharger », deux publications de suite, requête restée en suspens, version prête à l'ouverture) |
| `essais/duree_chant.mjs`, `essais/etalonne_duree.mjs` | durée réelle de la génération contre la durée annoncée (WebGPU ou `--sans-webgpu`), et étalonnage des coefficients de `navigateur/site/api.js` (chantier 07b) |

## Installer (une fois)

Depuis la racine du dépôt, après l'installation du prototype (`navigateur/LISEZ-MOI.md` : `npm install`,
`prepare.mjs`, modèles dans `livraisons/04/modeles/web/`) :

```
cd site && npm install && cd ..
```

`site/node_modules/` reçoit la police Cormorant Garamond (`@fontsource`, OFL) et Verovio (LGPL) : le site les sert
lui-même, sans Google Fonts ni jsDelivr.

## Commandes (depuis la racine)

| Quoi | Commande |
|---|---|
| Assembler | `node site/assemble.mjs [--sortie site/dist] [--appli web\|prototype] [--sans-compteur] [--lien-code <url>]` (`web`, l'interface complète, par défaut depuis la bêta du 2026-12-10) |
| Essayer à la main | `node site/essais/serveur_site.mjs` puis http://127.0.0.1:8655/ |
| Essai du compteur | `node site/essais/compteur_essai.mjs` |
| Essai du partage, côté serveur (~1 s) | `node site/essais/partage_essai.mjs` |
| Partage par lien (~2 min, site déjà assemblé) | `node site/essais/partage_site.mjs [--dossier site/dist] [--url <site>/chanter/]` (chant généré, lien créé, ouvert sur un téléphone simulé, joué, supprimé) |
| Signalements, côté serveur (~1 s) | `node site/essais/signale_essai.mjs` |
| Signaler un problème (~20 s, site assemblé) | `node site/essais/signale_site.mjs` (ordinateur, téléphone, connexion coupée, chant partagé, moteur en panne) |
| Lire les signalements reçus | `node site/signalements.mjs`, puis `node site/signalements.mjs <début de l'id>` (partition copiée dans `signalements/`, hors git) ; `--efface` |
| Téléchargements (~1 min, site déjà assemblé) | `node site/essais/telecharge_site.mjs [--dossier site/dist] [--url <site>/chanter/]` (MP3, zip, projet et MusicXML cliqués, fichiers reçus relus) |
| Gel pendant la lecture (~2 min) | `node site/essais/lecture_fluide.mjs [--sans-assembler] [pdf…]` (code 0 : tout gel sous 2 s) |
| Parcours d'un débutant (~50 s, site déjà assemblé) | `node site/essais/parcours_debutant.mjs [--largeur 390 --hauteur 844] [--chant] [--images]` (aide à chaque écran, boutons nommés présents, exemple et PDF lus ; `--images` refait `web/aide/*.webp`) |
| Écrans du téléphone (~45 s, site déjà assemblé) | `node site/essais/captures_mobile.mjs --sortie <dossier> [--largeur 1280 --hauteur 800] [--sombre]` |
| Vérification sur ordinateur (~1 min, site déjà assemblé) | `node site/essais/relecture_pc.mjs --pdf <partition numérique> [--dossier site/dist]` (original et lecture côte à côte, jamais recouverts) |
| Mise à jour (~1 min, site déjà assemblé) | `node site/essais/maj_site.mjs [--dossier site/dist]` ; à lancer avant de publier quand `site.mjs` ou `sw.js` change |
| Dépôt d'un fichier (~20 s, site déjà assemblé) | `node site/essais/depot_fichier.mjs [--dossier site/dist] [--pdf <partition>]` (défaut de Safari simulé : corps `FormData` vidé dans le Service Worker) |
| Place sur l'appareil (~1 min, site déjà assemblé) | `node site/essais/place_site.mjs [--dossier site/dist]` (tailles affichées, pistes effacées, partitions supprimées, vérifiées dans l'OPFS) |
| Génération en cours sur l'accueil (~1 min, site déjà assemblé) | `node site/essais/accueil_generation.mjs [--dossier site/dist]` (avancement à côté du nom, second chant qui attend son tour, extrait écouté pendant le chant, fin annoncée) |
| Onglet quitté pendant son chargement (~20 s, site déjà assemblé) | `node site/essais/quitte_onglet.mjs [--dossier site/dist]` (« Écouter chaque voix » et « Corriger la lecture », réponse du moteur retardée) |
| Piano des pistes et de l'éditeur (~2 min, site déjà assemblé) | `node site/essais/piano_site.mjs [--dossier site/dist]` (sons de la page comparés au calcul natif) |
| **Banc complet** (~5 à 10 min) | `node site/essais/hors_ligne.mjs --dossier site/dist-web --sortie livraisons/07-beta/hors_ligne_web.json` (interface complète par défaut : un PDF du réglage lu, gravé et chanté en ligne puis hors ligne) |
| Banc complet du prototype | `node site/essais/hors_ligne.mjs --appli prototype --captures livraisons/07c/captures --sortie livraisons/07c/hors_ligne.json` (un MusicXML chanté) |
| Durée de la génération | `node site/essais/duree_chant.mjs [--sans-webgpu] <partition…>` puis `node site/essais/etalonne_duree.mjs livraisons/07b/duree_*.json` |

Le banc complet : pages du site isolées (COOP/COEP), premier chargement coupé au milieu puis repris, une partition
chantée en ligne, le lecteur de répétition joué, puis le serveur arrêté : la page recharge, rejoue et rechante hors ligne ; aucune requête de Chrome hors du
site (journal réseau `--log-net-log`) ; aucune violation de la CSP ; le compteur n'a reçu que des POST sans corps ni
cookie avec `e` et `n`, et sa base ne garde que `(jour, evenement, total)`. Code 0 : tout juste.

## Comment marche le hors-ligne

- **Coquille** (pages, styles, scripts du site, ~0,2 Mo) : mise en cache par le service worker à son installation,
  un cache par version (`chorus-coquille-<version>`), l'ancien effacé à l'activation.
- **Fichiers lourds** (Pyodide, roues, moteur, onnxruntime-web, espeak-ng, voix, modèles) : téléchargés une fois par
  `pret()`, qui annonce la taille, montre la progression, demande le stockage persistant (`navigator.storage.persist()`)
  et reprend tout seul après une coupure. Chaque entrée porte l'empreinte de son contenu (`x-empreinte`) : une mise à
  jour du site ne retélécharge que ce qui a changé.
- **Morceaux** : un fichier de plus de 20 Mio est servi en morceaux (`<fichier>.<empreinte>.000.morceau`, …), sous la
  limite de 25 Mio par fichier de Cloudflare Pages. Le service worker garde chaque morceau (la reprise repart du
  morceau coupé), puis recolle le fichier et le range à son adresse d'origine. Les modèles vont dans le cache que lit
  `navigateur/synthese.mjs` (`CACHE`, lu par `assemble.mjs`) : le moteur n'a pas changé.
- **Listes de dossiers** : `synthese.mjs` demande `<dossier>/?liste` ; le service worker répond d'après le manifeste
  (`/site/fichiers.json`). La page attend donc que le service worker la tienne avant de démarrer le moteur.
- **Mise à jour** : un nouveau service worker attend ; un bandeau propose de recharger (un calcul en cours n'est
  jamais coupé sans le demander).

## Point d'entrée pour l'interface (07a)

L'interface complète a remplacé le prototype à `/chanter/` (défaut d'`assemble.mjs` depuis la bêta du
2026-12-10 ; `--appli prototype` remet le prototype). Elle n'a que deux choses à faire :

1. avant de démarrer le moteur (Worker, Pyodide) :
   ```js
   import { pret } from '/site/site.mjs';
   await pret(document.querySelector('main'));  // SW aux commandes, fichiers lourds en cache
   ```
2. après une génération de pistes :
   ```js
   dispatchEvent(new CustomEvent('chorus:pistes', { detail: { n: nombreDeMp3 } }));
   ```

`node site/assemble.mjs` (`--appli web`) prend alors `appli/web/` comme page `/chanter/` : il remplace Google Fonts par
`/site/polices/polices.css`, Verovio de jsDelivr par `/chanter/verovio-toolkit-wasm.js` (copie de `site/node_modules`),
et ajoute le manifeste et `site.mjs`. L'assemblage échoue si une page, une feuille ou un script de la coquille charge
encore quelque chose d'un autre site. Un fichier ou un modèle de plus se déclare dans `assemble.mjs`
(modèles : tout nom `'xxx.onnx'` cité dans `navigateur/*.mjs` est pris de lui-même).

**Branché (07a, 2026-12-08)** : avec `--appli web`, la page charge `/site/entree-web.js` (pose
`window.CHORUS_AVANT_MOTEUR`, qui appelle `pret()`), puis `/chanter/api.js` (aiguillage de 07a : il attend
`pret()`, lance le Worker `/chanter/travail_site.mjs`, et lance `chorus:pistes` à chaque génération finie, avec le
nombre de MP3), puis `app.js`. `sw.js` relaie toute requête `/api/…` à la page (même relais que
`navigateur/site/sw.js`, celui du serveur de développement). Le moteur lit aussi `/appli/api.py` et
`/py/site_web.py` (fichiers lourds). Essai fait : assemblé, servi par `site/essais/serveur_site.mjs`, `/chanter/?auto`
télécharge 338 Mo puis lit un MusicXML, génère, rend les MP3 et lance `chorus:pistes` (`n: 3`), sans erreur de CSP.
Rapport : rapport interne.

## Mise en ligne (marche à suivre — à ne faire qu'avec l'accord de l'utilisateur)

Prérequis : un compte Cloudflare (gratuit), l'identité de l'éditeur communiquée à Cloudflare (mentions légales,
LCEN art. 1-1 II), le dépôt public ouvert (lien `--lien-code`), et `npx wrangler login`.

1. Base du compteur : `npx wrangler d1 create chorus-compteur`, reporter son `database_id` dans `site/wrangler.toml`,
   puis `npx wrangler d1 execute chorus-compteur --remote --file site/d1/schema.sql`.
   Partages : activer R2 dans le tableau de bord, puis `npx wrangler r2 bucket create chorus-partages` et
   `npx wrangler r2 bucket lifecycle add chorus-partages fin --expire-days 190` (filet : la Function efface déjà à 183 jours).
   Retirer un partage signalé, `<id>` étant le début du lien jusqu'au point : `npx wrangler r2 object delete chorus-partages/<id> --remote`
   puis `npx wrangler d1 execute chorus-compteur --remote --command "DELETE FROM partages WHERE id = '<id>'"`.
2. Assembler : `node site/assemble.mjs --lien-code https://github.com/<compte>/<dépôt>`.
3. Projet Pages : `cd site/dist && npx wrangler pages project create chorus-ex-machina --production-branch main`.
4. Déployer : `npx wrangler pages deploy` (depuis `site/dist` : `public/` et `functions/` partent ensemble ; la
   liaison D1 `DB` vient de `wrangler.toml`).
5. Dans le tableau de bord du projet Pages : **ne pas** activer Web Analytics ; vérifier que les journaux des Functions
   (Workers Logs / Logpush) sont désactivés ; vérifier après déploiement qu'aucun cookie n'est posé (`__cf_bm` :
   protections contre les robots désactivées).
6. Contrôle : `curl -sI https://<projet>.pages.dev/` montre COOP, COEP et CSP ; `curl -X POST "https://<projet>.pages.dev/compte?e=visite"`
   rend 204 ; ouvrir le site dans Chrome, puis le recharger hors connexion.

Lire les totaux : `npx wrangler d1 execute chorus-compteur --remote --command "SELECT * FROM totaux ORDER BY jour"`.

## Licences

Code du site : AGPL-3.0 (`LICENSE` à la racine, aussi servi à `/licence/agpl-3.0.txt`). Voix LUNAI : usage non
commercial avec l'autorisation écrite de LUNAI, crédits « Albus Korde from LUNAI Project » et « Llane Crow from LUNAI
Project » sur la page Crédits et dans chaque MP3 (`appli/moteur/mixage.py`, étiquette ID3).
homr (lecture des scans, code principal depuis 07q) : code AGPL-3.0 avec la permission additionnelle de son
`LICENSE_EXCEPTION.md` (mention « Uses homr (https://github.com/liebharc/homr), licensed under AGPL-3.0 » sur la page
Crédits), poids des modèles CC BY-SA 4.0 (attribution sur la page Crédits) ; provenance `appli/outils/homr617/PROVENANCE.txt`.
