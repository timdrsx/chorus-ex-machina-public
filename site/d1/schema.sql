-- Base D1 du site Chorus ex machina : les totaux du compteur, par jour, et la liste des chants partagés par lien.
-- wrangler d1 execute chorus-compteur --remote --file site/d1/schema.sql
CREATE TABLE IF NOT EXISTS totaux (
  jour TEXT NOT NULL,          -- AAAA-MM-JJ (UTC)
  evenement TEXT NOT NULL,     -- 'visite', 'pistes', ou pour les limites par jour : 'depot' (chants partagés), 'signalement', 'signalement-fichier'
  total INTEGER NOT NULL,
  PRIMARY KEY (jour, evenement)
) WITHOUT ROWID;
-- Chants partagés (functions/partage.js) : de quoi les retrouver, les compter et les effacer ; ni titre, ni adresse IP, ni heure.
CREATE TABLE IF NOT EXISTS partages (
  id TEXT PRIMARY KEY,         -- tiré au hasard, aussi le nom du contenu chiffré dans R2
  octets INTEGER NOT NULL,
  cree TEXT NOT NULL,          -- AAAA-MM-JJ (UTC)
  fin TEXT NOT NULL,           -- dernier jour où le lien marche
  suppression TEXT NOT NULL    -- empreinte SHA-256 du code gardé par le navigateur qui a créé le lien
) WITHOUT ROWID;
-- Problèmes signalés (functions/signale.js), effacés au bout de trois mois ; ni nom, ni adresse IP.
CREATE TABLE IF NOT EXISTS signalements (
  id TEXT PRIMARY KEY,         -- tiré au hasard ; la partition jointe est dans R2 sous « signalement-<id> »
  recu TEXT NOT NULL,          -- AAAA-MM-JJTHH:MM (UTC)
  fin TEXT NOT NULL,           -- dernier jour où il est gardé
  etat TEXT NOT NULL,          -- JSON : où en était la personne (site/web/signale.mjs)
  texte TEXT,                  -- ce qu'elle a écrit, si elle l'a voulu
  type TEXT,                   -- extension de la partition jointe, si elle l'a voulu
  octets INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;
