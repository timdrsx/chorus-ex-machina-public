-- Base D1 du compteur de Chorus ex machina : des totaux par jour, rien d'autre.
-- wrangler d1 execute chorus-compteur --remote --file site/d1/schema.sql
CREATE TABLE IF NOT EXISTS totaux (
  jour TEXT NOT NULL,          -- AAAA-MM-JJ (UTC)
  evenement TEXT NOT NULL,     -- 'visite' ou 'pistes'
  total INTEGER NOT NULL,
  PRIMARY KEY (jour, evenement)
) WITHOUT ROWID;
