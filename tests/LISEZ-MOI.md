# Tests automatiques

Une suite `pytest` rapide (une dizaine de secondes sans la base, 40 s avec, sur une machine peu chargée) qui
protège les règles du projet (« Règles du lecteur de PDF à ne pas défaire », « Pièges connus »), la prononciation
et le plan de la synthèse.

## Lancer

Depuis la racine du dépôt :

```
python -X utf8 -m pytest tests
```

Sur la machine de l'utilisateur (rien sur C) : `source "/d/Chorus ex machina/bashrc-chorus"` d'abord, et
`--basetemp <dossier>`. `pytest` n'est pas dans `requirements.txt` du moteur :
`pip install pytest` (ou un environnement à part). `-rs` affiche la raison de chaque test sauté.

## Ce qui tourne où

| Tests | Besoin | En ligne (Action GitHub) |
|---|---|---|
| `test_lecteur_*.py` : une règle du lecteur par fichier, sur de petites partitions **gravées à la volée** (`graveur.py`) dont la vérité est connue | rien | oui |
| `test_lignes.py`, `test_pieges.py`, `test_paroles.py`, `test_chant.py` (sauf la vraie voix) | rien (espeak-ng vient de `espeakng-loader`) | oui |
| `test_chant.py::test_une_phrase_chantee_par_une_vraie_voix` (marque `voix`, ~10 s) | une voix dans `outil/voix` | sauté, avec sa raison |
| `test_lecteur_repetition.py` (voix séparées, repère de temps), `test_repetition_js.py` (calculs de `web/repetition.js`) | Deno pour le second | oui, le second sauté sans Deno |
| `test_base.py` (marque `base`) : deux mesures-pièges du **réglage** par règle (33 en tout), ce que fixe la règle figé par empreinte | la base de partitions (dossier `base/`) | sauté, avec sa raison |
| `test_pieges.py::test_partage_conforme_aux_resultats_enregistres` | `essais/eval_vect_avant.json` (hors git) | sauté, avec sa raison |

Marque `branche` : test qui dépend d'un comportement qu'une branche en cours retouche (la raison est dans le test).

## Le graveur

`graveur.py` fabrique un PDF « de logiciel » à partir d'une partition décrite en Python (notes, silences, voix,
paroles, n-olets, reprises, chiffrages, portées nommées ou non) : police musicale fabriquée avec fontTools, texte et
traits posés avec PyMuPDF. Les saveurs de police imitent les encodages réels de la base (SMuFL, Sonata Mac / Windows /
F0xx / « Symbol décalé », MuseScore 2, LilyPond, Sibelius) ; leurs tables sont écrites d'après les polices, pas
recopiées du lecteur. `graveur.attendu(partition)` donne la vérité, `graveur.ecarts(modele, partition)` les
différences avec la lecture. Aucun fichier de partition n'est versionné.

## La suite attrape-t-elle les régressions ?

`python -X utf8 tests/outils/mutations.py` casse exprès chaque règle (une par une, dans une **copie** du moteur, jamais
dans la copie de travail) et vérifie que la suite échoue. Une mutation « survivante » est un trou : ajouter un test.
Quand le code d'une règle change, la mutation correspondante le signale (« texte d'origine trouvé 0 fois ») : la
remettre à jour.

## Les mesures-pièges de la base

`tests/outils/fige_base.py` (~1 h, sur la machine qui a la base) relit les PDF du réglage lus juste, avec et sans
chaque règle, et garde deux mesures touchées par règle dans `base_attendus.py`. Seul ce que la règle fixe est figé :
le rythme (durée de la mesure, attaques, durées, nombre de têtes, silences), la place des syllabes ou, pour le piano
sans nom, la partie de chaque portée ; jamais les hauteurs ni les lettres, qu'une autre correction peut rectifier (le chantier 06 corrige par exemple une clé de sol
octaviée et des lettres accentuées dans des mesures-pièges). Empreintes et résumés en nombres seulement ; fichiers
désignés par l'empreinte de leur chemin (`tests/outils/trouve.py <clé>` donne le chemin). À relancer seulement quand
une correction voulue change une de ces mesures, après l'avoir vérifiée.
