-- Base D1 du site Chorus ex machina : les totaux du compteur, par jour, et la liste des chants partagés par lien.
-- wrangler d1 execute chorus-compteur --remote --file site/d1/schema.sql
CREATE TABLE IF NOT EXISTS totaux (
  jour TEXT NOT NULL,          -- AAAA-MM-JJ (UTC)
  evenement TEXT NOT NULL,     -- 'visite', 'pistes' ou 'depot' (chants partagés, pour la limite par jour)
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
