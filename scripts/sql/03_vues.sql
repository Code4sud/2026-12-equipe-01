
-- =====================================================================
-- Les 4 vues de suivi, traduites à l'identique depuis SQLite
-- =====================================================================

CREATE VIEW v_mouvement_exercice_courant AS
    SELECT * FROM mouvement_stock WHERE exercice = 2026;

CREATE VIEW v_mouvement_historique AS
    SELECT * FROM mouvement_stock WHERE exercice < 2026;

CREATE VIEW v_reconciliation_exercice AS
    SELECT exercice,
           COUNT(*)                                                                AS nb_mouvements,
           SUM(CASE WHEN mouvement_type = 'Entrée' THEN 1 ELSE 0 END)              AS nb_entrees,
           SUM(CASE WHEN mouvement_type = 'Sortie' THEN 1 ELSE 0 END)              AS nb_sorties,
           COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée' THEN quantite ELSE 0 END), 0)
                                                                                   AS qte_entrees,
           COALESCE(SUM(CASE WHEN mouvement_type = 'Sortie' THEN quantite ELSE 0 END), 0)
                                                                                   AS qte_sorties,
           COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée' THEN quantite ELSE -quantite END), 0)
                                                                                   AS solde,
           CASE WHEN COALESCE(SUM(CASE WHEN mouvement_type = 'Entrée'
                                       THEN quantite ELSE -quantite END), 0) < 0
                THEN 'NON RECONCILIE' ELSE 'ok' END                                AS verdict
    FROM mouvement_stock
    GROUP BY exercice
    ORDER BY exercice;

CREATE VIEW v_reconciliation_stock AS
    SELECT s.id_mag, s.id_piece, m.code AS magasin, p.code AS piece,
           s.stock_physique,
           COALESCE(v.solde, 0)                    AS solde_mouvements,
           s.stock_physique - COALESCE(v.solde, 0) AS ecart,
           COALESCE(v.nb, 0)                       AS nb_mouvements,
           CASE WHEN COALESCE(v.solde, 0) < 0 THEN 1 ELSE 0 END AS solde_negatif
    FROM stock_mag s
    JOIN magasin m ON m.id = s.id_mag
    JOIN pieces  p ON p.id = s.id_piece
    LEFT JOIN (
        SELECT id_mag, id_piece, COUNT(*) AS nb,
               SUM(CASE WHEN mouvement_type = 'Entrée' THEN quantite ELSE -quantite END) AS solde
        FROM mouvement_stock
        GROUP BY id_mag, id_piece
    ) v ON v.id_mag = s.id_mag AND v.id_piece = s.id_piece;

ALTER VIEW v_mouvement_exercice_courant OWNER TO stockia;
ALTER VIEW v_mouvement_historique       OWNER TO stockia;
ALTER VIEW v_reconciliation_exercice    OWNER TO stockia;
ALTER VIEW v_reconciliation_stock       OWNER TO stockia;
