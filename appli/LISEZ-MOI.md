# Chorus ex machina — pistes de répétition chorales

Interface web locale : une partition → une piste chantée (avec paroles) par pupitre et par division.

**Lancer** : double-clic sur `Lancer.vbs` (ou le raccourci du Bureau « Chorus ex machina »). Le serveur
démarre **sans fenêtre** avec le Python de `.venv` (le plus proche en remontant depuis `appli/`, donc aussi
depuis un worktree) et ouvre le navigateur sur http://127.0.0.1:8642 ; s'il tourne déjà, seule la page s'ouvre.
Sortie et erreurs : `journaux/serveur.log` (lancement précédent : `serveur-precedent.log`, hors git) ; si le
serveur s'arrête au démarrage, une fenêtre montre la fin du journal. **Arrêter** : `Arreter.vbs` (raccourci
« Arrêter Chorus ex machina »), qui n'arrête que le serveur lancé par `Lancer.vbs` (option `--lanceur`).
`Creer-raccourci.vbs` (re)crée les deux raccourcis du Bureau vers ce dossier : à relancer si le projet change de
place. Les `.vbs` sont en Windows-1252 (Windows Script Host ne lit pas l'UTF-8).

Avec la sortie visible : `Lancer.bat` (même Python, Ctrl+C pour arrêter) ou `python -X utf8 serveur.py`. Tout le
calcul se fait sur ce PC.

**PC Windows ARM64 (Snapdragon X), voie recommandée depuis le 2026-11-19 : WSL 2.** Smart App Control refuse par
intermittence des fichiers non signés du Python ARM64 de Windows, et même du homr x64 (`shapely._geos`). Il ne
s'applique pas à Linux : `wsl --install -d Ubuntu --web-download` (administrateur, une fois), puis
`python -X utf8 essais/installe_wsl.py` (Python 3.12 et paquets aux versions de référence dans Ubuntu, homr, copie
des voix ; ~5 min). L'appli y envoie d'elle-même la synthèse des voix (×1,3 sur un chant) et la seconde lecture des
scans (homr) ; `CHORUS_WSL=0` l'écarte. Bancs : `essais\wsl.cmd -X utf8 essais/<banc>.py` (scans compris : opencv
existe en Linux ARM64). Rapport : rapport interne.

Ancienne voie : l'appli tourne en x64 émulé (opencv, nécessaire aux scans, n'existe pas en
ARM64), mais la synthèse des voix part d'elle-même dans un Python ARM64 natif s'il est installé :
`python -X utf8 essais/installe_arm64.py` (dossier `.venv-arm64`, ~180 Mo de roues PyPI ; voir l'en-tête du script).
Même calcul à l'arrondi près, environ deux fois plus vite, sur tous les cœurs (chantier H,
rapport interne). `CHORUS_SYNTHESE_EXTERNE=0` le désactive. Ce Python a aussi la carte
graphique (DirectML, `onnxruntime-windowsml`), laissée de côté par défaut car plus lente que les 12 cœurs pour la
synthèse ; `CHORUS_CARTE_MODELES=acoustique` l'essaie, avec retour au processeur si elle échoue. Rien ne change sur
un PC x64. Options : `--port N`, `--sans-navigateur`,
`--duree-max S` (arrêt automatique après S secondes), `--essai` (route `POST /api/arret`, pour les bancs).

## Les 4 étapes

1. **Partition** : dépose un `.mscz` (le plus fiable), un MusicXML (`.musicxml`, `.mxl`), un PDF, ou une photo / image
   de partition. Un PDF numérique (MuseScore 2/3/4, Finale, Sibelius, Dorico, LilyPond) est lu exactement, sans
   reconnaissance d'image (`moteur/vectoriel.py`) ; un scan, ou un PDF trop peu fiable ainsi, passe par la
   reconnaissance optique.
2. **Vérification** :
   - pupitres par portée : un, ou deux pour une partition serrée (S/A en haut, T/B en bas : la voix hampes en haut
     va au pupitre du haut, ce qui dit lequel est divisé quand il y a trois notes) ; divisions de chaque pupitre ;
     paroles reprises d'une autre portée quand une portée n'en a pas ;
   - couplets superposés : les enchaîner (toute la pièce chantée une fois par couplet) ;
   - **parties** (messe, recueil) : une partition qui enchaîne plusieurs pièces (Kyrie, Gloria, Sanctus…, souvent
     au milieu d'une page) est coupée aux titres de pièce trouvés en tête de système (`moteur/parties.py`) ; chaque
     partie devient un projet à part, rangé sous la partition entière, avec ses pupitres, ses réglages et ses pistes.
     Le découpage se change à la main dans la partition entière (nom et première mesure de chaque partie) ;
   - **corriger la lecture** (onglet), côte à côte : l'original à gauche, la partition lue à droite, à la même mise en page et défilement lié.
     Clic sur une note → palette : hauteur, altération, durée, point, note ↔ silence, ajout, suppression, liaison,
     point d'orgue, paroles, chiffrage, armure ; annulation. Raccourcis de MuseScore (↑ ↓, Ctrl+↑ ↓, 2 à 7, `.`, 0,
     Suppr, N, +, L, Ctrl+Z, ← →, Espace pour écouter d'ici). Une version corrigée envoyée sert de point de départ à
     l'édition. **Éditeur de notes** (bouton « ⤢ Éditeur de notes », ouvert par défaut sauf sur un écran de téléphone, retenu dans le navigateur ; « ⤡ Quitter l'éditeur » pour revenir à la page) : l'éditeur
     occupe la fenêtre, barre d'outils, mesure en grand, partition et palette tiennent sans défilement de la page, la
     palette passe à droite au-delà de 1100 px de large. **Vue « Mesure par mesure »** (défaut, bouton de la barre) :
     dès qu'une mesure est choisie (D, « Suivante », clic), seules la mesure d'origine (à gauche) et la même mesure lue (à
     droite) restent, en grand, la note choisie entourée, les outils à droite ; Échap ou « ✕ Fermer » ramène la partition
     entière. Place inconnue sur l'original : la ligne la plus proche. **Vue « Partition entière »** : l'original et la
     lecture entiers, la mesure choisie encadrée des deux côtés, défilement lié mesure par mesure. Clic : la note sous le pointeur, sinon la plus proche dans un
     rayon de 16 à 28 px (anneau bleu pointillé au survol, anneau rouge sur la note choisie, qui reste visible par
     défilement automatique). **Glisser** une note vers le haut ou le bas change sa hauteur : elle bouge en direct dans
     la partition et dans la mesure en grand, une bulle donne la note visée et on l'entend ; la correction part au
     relâchement. ↑ ↓ font de même, plusieurs appuis rapides ne font qu'une correction. **Ajouter** : bouton
     « ＋ Ajouter une note » de la barre, groupe « Ajouter » de la palette, N après, I avant, Maj+N dans l'accord (sans
     note choisie : après la dernière note de la mesure choisie) ; la nouvelle note reprend hauteur et durée et devient
     la note choisie. Suppr supprime et choisit la note d'avant dans la même voix. Les corrections partent une à une
     dans l'ordre ; la mesure en grand est redessinée avant la partition entière ;
   - **mesures douteuses** (`moteur/doute.py`, chantier T) : chaque mesure de chaque portée reçoit un indice de doute
     (compte des temps faux, désaccord entre Audiveris et homr, notes perdues par un lecteur, moins de notes ensemble
     que d'habitude, silence quand les autres voix chantent, note loin de la tessiture, mot coupé, page mal lue…). Les
     portées douteuses sont en orange (plus foncé : très douteuses). La barre « ⚠ N mesures à relire » mène de l'une à
     l'autre (« Suivante ▶ » ou **D**, **Maj+D** pour revenir) ; « Montrer » choisit les plus douteuses, les douteuses
     (défaut) ou toutes les suspectes. Pour la mesure choisie, un panneau montre l'extrait de la page du scan (la
     mesure encadrée, avec ses voisines du même système, d'après le livre d'Audiveris), la lecture des mêmes mesures
     en grand (un clic y choisit une note), les raisons du doute et le compte des temps de chaque voix, mis à jour à
     chaque correction (« ✓ 4 temps », « 3 temps : il en manque 1 », aussi dans la palette). **M** ou « ▶ Écouter » joue la mesure au piano, la voix douteuse au premier plan et les autres en
     retrait (`web/ecoute.js`); **J** ou « ✓ Juste » retire son doute et passe à la suivante. Une mesure corrigée
     perd ses autres raisons de doute, sauf un compte des temps faux. Chaque correction, et « Juste », s'annule d'un
     seul Ctrl+Z. Les syllabes d'une note supprimée ou changée en silence passent à sa voisine sans syllabe ;
   - **paroles d'un passage** (bouton « ✎ Paroles… » ou touche P) : on choisit une voix (nommée par son pupitre) et
     des mesures (par défaut le système de la note choisie ; « Passage suivant / précédent » avance d'un système).
     Chaque couplet présent a sa zone de texte, préremplie avec les paroles lues en une ligne, comme imprimée :
     « Ky-ri-e e-lei-son », « _ » = note sans nouvelle syllabe (mélisme), « Chris- _ -te », « -te » au début = suite
     du mot d'avant ; « + couplet » en ajoute un. L'aperçu montre les syllabes par mesure, surligne les notes et
     compte, voix par voix : « 2 syllabes de trop », « 3 notes sans syllabe ». « Poser aussi sur » copie le même
     texte sur d'autres voix. « Poser » (Ctrl+Entrée) remplace les paroles du passage seulement : les syllabes en
     trop sont laissées de côté, les notes en trop restent sans paroles ; une seule étape d'annulation. La case
     « bouche fermée », à côté de chaque couplet (et d'une note seule dans la palette), fait fredonner toutes les notes
     du passage, « m » : elles sont écrites « (m) » sur la partition, et la case est déjà cochée là où un PDF le demande ;
   - **pistes séparées** : ce que chantera chaque piste, avec écoute de contrôle.
3. **Réglages** : voix, timbre, octave et volume par piste (avec écoute d'un extrait), langues et prononciation
   (latin romain / allemand / français / restitué, anglais US / UK, r roulé, accents), tempos (par paliers ou
   progressifs : ritardando, accelerando ; les « rit. » écrits sont proposés d'office), version lente,
   points d'orgue, qualité, vibrato, respirations, métronome, piano guide, stéréo, fichiers voulus.
   À côté du tempo : le haut de la partition d'origine, l'endroit de l'original où est écrit chaque changement, les
   « rit. » et « a tempo » lus, et la partition entière à ouvrir par-dessus (partition déposée en PDF ou en image).
4. **Pistes** : génération avec progression, puis :
   - **Répéter** (`web/repetition.js`) : la partition suit le son : mesure en cours surlignée, trait rouge à l'endroit chanté ;
     cliquer une mesure y va. Écouter un des enregistrements (MP3) de la liste, version lente comprise, fait suivre la
     partition de la même façon ; « Revenir aux voix réglables » rend la main au mélange. « Ma voix » et trois équilibres (ma voix devant, tout le chœur, sans ma voix), ou un volume par voix sous « Régler
     chaque voix ». Tempo réglable après coup, en pulsations par minute, de la moitié au double de celui des pistes, sans changer la
     hauteur ni rien régénérer (les changements de tempo du chant suivent en proportion ; les MP3 à télécharger, eux, gardent le leur). Boucle : bouton, listes « de la mesure … à la mesure … »
     ou deux clics sur la partition ; décompte facultatif avant de partir et avant chaque tour. Clavier : Espace, ← →
     (mesure), B (boucle), + et − (tempo). Les choix sont retenus par chant dans le navigateur. Des pistes faites avant
     le lecteur demandent une fois « Préparer le lecteur » (rien n'est rechanté si les réglages n'ont pas changé). Il joue
     la vitesse normale : avec des versions lentes seulement, il n'est pas proposé ;
   - écoute et téléchargement (MP3 un par un ou zip).

**Instruments.** Une portée d'instrument (piano, orgue, trompette…) n'est pas chantée : elle est jouée au piano, moins fort
que les voix, dans le tutti, dans « Votre ligne + le chœur » et dans le lecteur (« Instruments (piano) »), jamais dans
« seule ». Introduction comprise. Niveau ou silence : Réglages, Mixage ; portée par portée : étape 2,
« Pupitres et divisions », un seul choix « Chantée / Au piano / Muette » (déjà réglé pour les instruments reconnus).

Une ligne déjà chantée avec les mêmes réglages n'est pas recalculée : changer seulement le mixage est immédiat.

## Lecture exacte des PDF numériques

Chaque symbole d'un PDF de logiciel de musique est un caractère d'une police musicale : il est ramené à la norme
SMuFL (polices SMuFL, polices « Sonata » de Finale et Sibelius quel que soit l'encodage, police de MuseScore 2,
noms de glyphes LilyPond / Emmentaler). Portées, hampes, barres, ligatures sont lues par leur géométrie (en
interlignes). Chaque mesure est contrôlée : la lecture n'est retenue que si au moins 85 % des mesures tombent juste,
sinon on passe à la reconnaissance optique. Sur les 321 PDF numériques de la base de la chorale : 237 lus à 98 % ou
plus, 6 entre 90 et 98 % (`../essais/eval_vect.py`, puis `../essais/diff_eval.py` pour repérer les reculs par rapport
à la référence `eval_vect_avant.json`). Seul ce qui est réellement imprimé est lu : les notes et tracés masqués ou
hors de la découpe d'une page placée (mise en page InDesign) sont écartés. Paroles : chaque note prend la syllabe la plus proche, couplet
par couplet (italiques compris) ; sur une note de récitation (psalmodie), toutes les syllabes jusqu'à la note
suivante sont chantées, la note étant partagée également entre elles. Pas encore : la musique dessinée en contours
(traitée par reconnaissance optique), les pièces sans barres de mesure.

## Reconnaissance optique (scans)

Audiveris 5.11 est embarqué dans `outils/audiveris` (avec son Java) ; les langues de reconnaissance des paroles
(français, latin, anglais, allemand, italien, espagnol) sont dans `%APPDATA%\AudiverisLtd\audiveris\config\tessdata`.
Chaque page est d'abord nettoyée (`moteur/nettoyage.py` : redressée, ramenée à 300 dpi, fond égalisé, binarisée),
puis tout le document est reconnu d'un bloc. Une page qui fait échouer Audiveris est écartée et signalée.
Compte 15 à 30 secondes par page. La reconnaissance n'est jamais parfaite : c'est le rôle de la vue côte à côte.

**Relecture IA des paroles (facultative, désactivée par défaut, usage personnel seulement)** : avec
`CHORUS_RELECTURE_IA=1` dans l'environnement du serveur et Claude Code installé et connecté à l'abonnement
claude.ai, les lignes de paroles douteuses d'un scan (mot inconnu du lexique, mot coupé) sont relues par Claude
(`claude -p`, Haiku par défaut, `CHORUS_RELECTURE_MODELE` pour en changer), système par système. Chaque ligne
revient avec une syllabe par note ; elle est refusée si le nombre ne colle pas, si elle réécrit presque toute la
ligne ou si elle ressemble plus à un autre couplet. Réponses en cache dans `livraisons/F/cache`. Compte environ
une minute par page et une part du quota de l'abonnement. Journal : `omr/relecture_ia.json`. L'abonnement ne
peut pas servir à une appli publique. Mesure : rapport interne.

## Ce qui est lu

Notes, accords, deux voix par portée, liaisons, rythmes exacts (pointées, doubles pointées, triolets, n-olets),
silences de toutes durées, anacrouse, changements de mesure et de tempo, reprises et 1re/2e fins (développées,
avec le bon couplet à chaque passage), points d'orgue, paroles (syllabes, mélismes, élisions). Depuis un PDF :
pas de reprises, et seuls les tempos chiffrés.

## Contenu

- `moteur/lecture.py` : lecture des formats vers un modèle commun.
- `moteur/lignes.py` : pupitres et divisions, partition de contrôle.
- `moteur/voix_paroles.py` : à quelle voix va chaque texte d'un PDF (étiquettes « T.{ », « A&T: », rythme).
- `moteur/parties.py` : parties d'une messe ou d'un recueil (titres, découpage).
- `moteur/paroles.py` : prononciation (règles pour le latin, dictionnaire CMU pour l'anglais, espeak-ng sinon).
- `moteur/chant.py` : voix DiffSinger (ONNX, processeur), carte des temps.
- `moteur/mixage.py` : MP3, décompte, piano guide ; pour le lecteur de répétition, une voix par MP3 et `repere.json` (instants des
  mesures et des notes), dans `pistes/lecteur/`, hors du zip.
- `moteur/edition.py` : corrections note par note dans le MusicXML lu ; `moteur/doute.py` : mesures douteuses et place
  des mesures sur le scan ; `moteur/nettoyage.py` : préparation des scans.
- `moteur/projet.py` : enchaînement et cache ; `serveur.py` : API locale ; `web/` : interface (`signalsmith-stretch.js` : ralenti,
  licence MIT).
- `moteur/garde.py` : garde-fous au dépôt et messages d'erreur pour un choriste.
- `projets/` : une partition déposée par dossier (source, réglages, pistes).
- `Lancer.vbs`, `Arreter.vbs`, `Creer-raccourci.vbs`, `chorus.ico` : lancement sans fenêtre, arrêt, raccourcis.

## Fichiers refusés

Chaque fichier déposé est examiné avant la lecture (`moteur/garde.py`) ; un fichier qui ne peut pas donner une
partition est refusé tout de suite, avec un message simple qui dit quoi faire : fichier vide, abîmé ou incomplet, PDF
protégé par un mot de passe, à pages blanches, de plus de 150 pages (30 pour un scan ou pour un PDF qui doit passer par la reconnaissance optique), image de plus de 80 millions de
pixels ou de moins de 300 pixels de côté, fichier mal nommé (un PNG appelé `.pdf`), plus de 100 Mo. Les lectures
passent l'une après l'autre ; une lecture coupée par la fermeture de l'appli est signalée. Banc :
`python -X utf8 essais/robustesse.py` depuis la racine (fichiers d'essai et résultats dans `livraisons/b6/`).

Tests : `python -X utf8 ../essais/fabrique_test.py` crée deux partitions pièges (rythmes, SATB serré) ;
`../essais/faux_scan.py` fabrique un scan dégradé ; `../essais/test_omr.py` mesure la reconnaissance optique contre la vraie partition.

Voix : Albus Korde from LUNAI Project et Llane Crow from LUNAI Project (https://lunaiproject.github.io), usage non commercial, crédits
à mentionner (ajoutés dans le zip des pistes).
Piano : Salamander Grand Piano, Alexander Holm (https://github.com/sfzinstruments/SalamanderGrandPiano), CC BY 3.0, sons modifiés
(`moteur/piano.npz`, refait par `essais/fabrique_piano.py`).

## Réglages propres à une machine

`appli/reglages_locaux.txt` (facultatif, hors git) : une ligne `NOM=valeur` par variable d'environnement, lue par
`serveur.py` au lancement (une variable déjà définie l'emporte). Exemple, pour lire les scans avec l'aide de Claude
(abonnement de l'utilisateur, usage personnel, ~1 % de la fenêtre de 5 h par page ; chantiers S et U) :

    CHORUS_LECTURE_IA=mixte

Relancer l'appli (Arreter.vbs puis Lancer.vbs) pour qu'un changement prenne effet. Les bancs d'essai ne lisent pas
ce fichier.
