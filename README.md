# Chorus ex machina

Pistes de répétition chantées, avec les paroles, pour une chorale : une piste par pupitre et par division, à partir
d'une partition (PDF, scan, MuseScore, MusicXML). Les voix sont de synthèse.

## Lancer l'appli

Python 3.12, sous Windows.

```powershell
pip install -r requirements.txt
```

```powershell
python -X utf8 appli/serveur.py
```

Puis ouvrir http://127.0.0.1:8642. Détails : [appli/LISEZ-MOI.md](appli/LISEZ-MOI.md).

Les voix DiffSinger ne sont pas dans ce dépôt : les placer dans `outil/voix/albus` et `outil/voix/llane`. La lecture
des scans demande en plus Audiveris et homr.

## Dossiers

- `appli/` : l'appli web locale et son moteur.
- `navigateur/` : prototype où tout le calcul se fait dans le navigateur.
- `essais/` : bancs de mesure. La base de partitions qui a servi à les régler n'est pas publiée : les listes de
  fichiers sont vides, et certains bancs demandent vos propres données.
- `entrainement/` : entraînement des modèles de lecture.
- `tests/` : `python -X utf8 -m pytest tests`.

## Voix

Albus Korde from LUNAI Project et Llane Crow from LUNAI Project (https://lunaiproject.github.io).

Les voix sont sous licence [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) : usage **non
commercial** seulement, avec ces mentions si vous partagez des pistes.

## Licence

Le code est sous [GNU AGPL, version 3 ou ultérieure](LICENSE). Cette licence ne couvre pas les voix ni les modèles
tiers, qui gardent la leur : voir [NOTICE.md](NOTICE.md).
