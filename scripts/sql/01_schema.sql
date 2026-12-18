
SET client_min_messages = warning;

-- =====================================================================
-- STOCK-IA : schéma PostgreSQL, dérivé de stock.db (SQLite)
-- =====================================================================

CREATE TABLE magasin (
    id                            UUID PRIMARY KEY,
    code                          TEXT NOT NULL UNIQUE,
    zone_anon                     TEXT NOT NULL,
    delai_transfert_interne_jours INTEGER NOT NULL DEFAULT 0 CHECK (delai_transfert_interne_jours >= 0),
    cout_expedition_estime        NUMERIC(10,2) NOT NULL DEFAULT 0 CHECK (cout_expedition_estime >= 0)
);
ALTER TABLE magasin OWNER TO stockia;

CREATE TABLE pieces (
    id                UUID PRIMARY KEY,
    code              TEXT NOT NULL UNIQUE,
    id_equivalence    TEXT,
    fabricant_anon    TEXT,
    type_fabricant    TEXT CHECK (type_fabricant IN ('OEM', 'EQUIPEMENTIER')),
    ids_vehicule_comp TEXT
);
ALTER TABLE pieces OWNER TO stockia;

CREATE TABLE stock_mag (
    id_mag          UUID NOT NULL REFERENCES magasin(id) ON DELETE CASCADE,
    id_piece        UUID NOT NULL REFERENCES pieces(id)  ON DELETE CASCADE,
    designation     TEXT NOT NULL,
    designation_normalisee TEXT,
    nature_libelle  TEXT CHECK (nature_libelle IN ('REEL', 'GENERIQUE', 'RENVOI', 'EQUIVALENT')),
    date_extraction DATE NOT NULL DEFAULT CURRENT_DATE,
    categorie       TEXT CHECK (categorie IN ('AUTO', 'MOTO')),
    stock_physique  INTEGER NOT NULL DEFAULT 0 CHECK (stock_physique >= 0),
    stock_reserve   INTEGER NOT NULL DEFAULT 0 CHECK (stock_reserve >= 0),
    seuil_min       INTEGER NOT NULL DEFAULT 0 CHECK (seuil_min >= 0),
    pmp_euro        NUMERIC(10,2) NOT NULL DEFAULT 0 CHECK (pmp_euro >= 0),
    PRIMARY KEY (id_mag, id_piece),
    CHECK (stock_reserve <= stock_physique)
);
ALTER TABLE stock_mag OWNER TO stockia;

CREATE TABLE mouvement_stock (
    id_mouvement   UUID PRIMARY KEY,
    code_source    TEXT UNIQUE,
    id_mag         UUID NOT NULL REFERENCES magasin(id) ON DELETE CASCADE,
    id_piece       UUID NOT NULL REFERENCES pieces(id)  ON DELETE CASCADE,
    mouvement_type TEXT NOT NULL CHECK (mouvement_type IN ('Entrée', 'Sortie')),
    quantite       INTEGER NOT NULL CHECK (quantite > 0),
    date_mvt       DATE NOT NULL,
    exercice       INTEGER NOT NULL DEFAULT 0
);
ALTER TABLE mouvement_stock OWNER TO stockia;

CREATE TABLE fournisseur (
    id_fournisseur TEXT PRIMARY KEY,
    nom            TEXT
);
ALTER TABLE fournisseur OWNER TO stockia;

CREATE TABLE catalogue (
    id_fournisseur        TEXT NOT NULL REFERENCES fournisseur(id_fournisseur) ON DELETE CASCADE,
    id_piece              UUID NOT NULL REFERENCES pieces(id) ON DELETE CASCADE,
    prix_unitaire_ht      NUMERIC(10,2) NOT NULL CHECK (prix_unitaire_ht >= 0),
    delai_livraison_jours INTEGER NOT NULL DEFAULT 0 CHECK (delai_livraison_jours >= 0),
    quantite_min_commande INTEGER NOT NULL DEFAULT 1 CHECK (quantite_min_commande > 0),
    disponibilite         TEXT NOT NULL DEFAULT 'EN_STOCK'
                          CHECK (disponibilite IN ('EN_STOCK', 'STOCK_FAIBLE', 'SUR_COMMANDE')),
    PRIMARY KEY (id_fournisseur, id_piece)
);
ALTER TABLE catalogue OWNER TO stockia;

-- « user » est un mot réservé en PostgreSQL : le nom reste entre guillemets.
CREATE TABLE "user" (
    id            UUID PRIMARY KEY,
    role          TEXT NOT NULL CHECK (role IN ('RESP', 'GEST_MAG')),
    firstname     TEXT NOT NULL,
    lastname      TEXT NOT NULL,
    email         TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    id_magasin    UUID REFERENCES magasin(id) ON DELETE SET NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE "user" OWNER TO stockia;
CREATE UNIQUE INDEX idx_user_email ON "user" (lower(email));
CREATE INDEX idx_user_magasin ON "user" (id_magasin);

-- Index utiles aux requêtes métier
CREATE INDEX idx_pieces_equivalence ON pieces (id_equivalence);
CREATE INDEX idx_stock_piece        ON stock_mag (id_piece);
CREATE INDEX idx_mvt_piece_date     ON mouvement_stock (id_piece, date_mvt);
CREATE INDEX idx_mvt_date           ON mouvement_stock (date_mvt);
CREATE INDEX idx_mvt_exercice       ON mouvement_stock (exercice);
CREATE INDEX idx_catalogue_piece    ON catalogue (id_piece);
