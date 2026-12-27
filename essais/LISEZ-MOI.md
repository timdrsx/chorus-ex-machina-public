# Bancs d'essai

Tous les scripts se lancent **depuis la racine** : `python -X utf8 essais/<script>.py`. Le tableau des bancs et de
leurs chiffres de référence est dans les règles du projet ; le détail de chacun est dans l'en-tête de son script.

## Accélérer sans rien changer : `identite_lecture.py`

Empreinte exacte de tout ce que l'appli tire de chacun des 321 PDF numériques (~4 min par passage avec `essais\wsl.cmd`) :
`identite_lecture.py avant.json` sur l'ancien code, `apres.json` sur le nouveau, puis `identite_lecture.py avant.json apres.json`
(code 1 au moindre écart). Les deux codes doivent voir les mêmes données (`appli/outils`, `outil/voix`), sur
le même Python. Rapport rapport interne.

## Après une fusion : `apres_fusion.py`

```
python -X utf8 essais/apres_fusion.py            # ~11 min 30 s sur le portable : tout
python -X utf8 essais/apres_fusion.py --rapide   # ~6 min 40 s : sans audio, étiquettes, greffe, langue, tempo des vrais scans
```

À lancer **après chaque fusion dans `main`, avant de pousser** (règle du projet). Il fait tourner en parallèle
une variante rapide de chaque banc (PDF numériques, tempo, faux scans et arbitre, greffe, paroles des scans, vrais
scans, audio des vrais scans, notes répétées, parties, langue, prononciation, mesures douteuses, navigateur, tests), compare leurs chiffres réglage
et contrôle à `essais/apres_fusion_ref.json` et imprime un tableau « stable / mieux / changé / RECUL ». Code de
retour 1 s'il y a un recul, 2 si un banc a planté.

- Un recul liste les fichiers **du réglage** qui bougent le plus ; le contrôle ne donne que ses chiffres globaux.
- `--reference` réécrit la référence, seulement si la passe ne recule pas (`--force` sinon, quand le recul est
  expliqué et accepté). La référence ne contient que des chiffres et des empreintes de chemins.
- `--appli=<dossier>/appli` mesure une autre révision du moteur avec les bancs d'ici :
  `git archive <rév> appli | tar -x -C <dossier>`. Le paquet `moteur` est alors pris dans ce dossier par
  `essais/autre_appli/sitecustomize.py` (variable `CHORUS_APPLI`), dans tous les processus des bancs.
  L'extraire dans `livraisons/fige/<rév>` et y relier `appli/outils` (jonction, à retirer seule ensuite) : ailleurs, le
  moteur ne trouve ni homr 617 ni PP-OCR ; la commande le refuse au lieu de donner de faux chiffres.
- `--verite=<dossier>/appli` : **la lecture recule-t-elle, ou la vérité a-t-elle changé ?** La vérité des paroles des faux
  scans, de la greffe et des notes répétées est lue par notre moteur ; la faire lire par une révision d'avant. Un recul qui
  disparaît vient de la vérité (rapport `34-reculs-verite-des-bancs.md`).
- `--seul=pdf,parties` : quelques bancs seulement ; `--travail=<dossier>` : où vont les journaux (défaut
  `livraisons/Q/<date-heure>`, hors git) ; `-j=N` : cœurs occupés.
- **Navigateur** (passe complète seulement, chantier 04b) : `navigateur/essais/banc_navigateur.py` lit et chante un
  PDF en natif et dans Chrome avec le même bruit (~4 min sur le portable). Sauté, avec un message, si le prototype
  n'est pas installé sur la machine (Node, `navigateur/node_modules`, modèles web, Chrome : `navigateur/LISEZ-MOI.md`)
  ou avec `--appli`. « identique » qui tombe à 0 = le navigateur ne chante plus comme le moteur.
- Les bancs du lecteur vectoriel (`eval_vect`, `banc_attaques`, `banc_parties`) passent par le Python ARM64 natif
  (`.venv-arm64`) quand il existe : mêmes chiffres au fichier près, ~2,5 à 3,5 fois plus vite.

- **homr de l'appli** (chantier 07r) : quand le code principal de homr (modèle 617, `.venv-wsl/homr617.txt`) est
  installé, l'appli lit avec lui et les bancs des scans aussi : faux scans par `banc_scans.xml_homr` (lectures du 617
  à côté de celles de homr 0.7.0, `.../homr617/scan.musicxml`, faites une fois par `lit_homr617.py [reglage|controle]`,
  ~2 à 3 h pour le contrôle sur un portable chargé), vrais scans par un cache à part (`livraisons/G/omr/<scan>/homr617`),
  greffes des mesures douteuses dans `livraisons/T/pages-617`. `CHORUS_HOMR617=0` : l'appli et les bancs d'avant
  (homr 0.7.0). Les chiffres de référence d'avant le 617 ne se comparent donc plus aux nouveaux (rapport 07r).

Choix des bancs, durées et seuils de bruit : rapport interne. Restent hors de cette commande,
trop longs : `controle_chant.py`, `eval_omr_fusion.py`, `banc_tempo.py faux`, `campagne_arbitre.py`,
`banc_vrais_scans.py complet`, `banc_relecture*.py`.

## Paroles des scans sur le site : `banc_paroles_site.py`

```
python -X utf8 essais/banc_paroles_site.py faux controle [--avant]    # faux scans, vérité exacte (~1 min, 5 min la première fois)
python -X utf8 essais/banc_paroles_site.py vrais controle [--avant]   # vrais scans, vérité approchée (Claude en cache) (~15 s)
```

Syllabe juste sur la bonne note, chemin du site (homr seul, PP-OCR seul). Contrôle : totaux seulement. Depuis un
worktree : `CHORUS_DONNEES` = racine du dépôt principal. Rapport : rapport interne.

## Mesures douteuses : `banc_doute.py` (chantier T)

```
python -X utf8 essais/banc_doute.py prepare [controle]   # une fois : greffe refaite par page de faux scan (~1 min 30 en tout)
python -X utf8 essais/banc_doute.py mesure [controle] [--regle]   # ~5 s : rappel / précision selon le seuil
python -X utf8 essais/banc_doute.py notes [controle] [--homr] [--regle]   # la note entourée est-elle la fausse ? (~1 min)
python -X utf8 essais/banc_doute.py vrais                 # parties d'un projet, corrigées à la main
python -X utf8 essais/banc_doute.py tout --sortie=f.json  # les trois (apres_fusion.py), cache préparé s'il manque
```

Mesure `moteur/doute.py` sur les faux scans (cache `livraisons/T/pages/`, hors git). `--regle` réapprend les poids sur
le réglage seulement ; on les recopie dans `doute.POIDS`. Le cache est fait avec la greffe de l'arbitre du moment :
le refaire (effacer `livraisons/T/pages/`) après un changement de la lecture des scans.

## Naturel de la voix chantée : `banc_naturel.py` (chantier voix 0)

```
python -X utf8 essais/banc_naturel.py tout --reglages=hauteur=modele --sortie=livraisons/voix-naturelle/rendus/<nom>
python -X utf8 essais/banc_naturel.py rend --jeu=reglage --reglages=vibrato=0 --sortie=<dossier>   # réglage seul
python -X utf8 essais/banc_naturel.py note <dossier>          # juges humain, ecart (et utmos, pour information)
python -X utf8 essais/banc_naturel.py justesse <dossier>      # notes justes (controle_chant.controle_ligne)
python -X utf8 essais/banc_naturel.py compare <A> <B>         # B - A apparié ligne par ligne, IC 95 %, par jeu
```

Échantillon figé (`prepare`, une fois) : 18 lignes du réglage (19 min) et 13 du contrôle (18 min), fr / la / en, les
deux voix. `tout` (~23 min sur le portable ; `--jeu=reglage` ~12 min pour régler) = rendu (synthèse en ARM64 natif),
notes, justesse, comparaison à `livraisons/voix-naturelle/
reference.json`. Juge principal `humain` : probabilité « vrai chant » apprise sur des mesures de hauteur et de spectre
contre 96 extraits de GTSinger (CC BY-NC-SA, hors git). Un gain = `humain` mieux au réglage et au contrôle (IC 95 %
hors de 0), `ecart` pas moins bien, justesse inchangée. Validation, limites et chiffres :
rapport interne.
