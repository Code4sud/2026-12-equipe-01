# Audit unslop — STOCK-IA

Audit visuel de la version 6, le 17 décembre 2026. Audit initial avant modification, puis mise en œuvre après validation explicite de la direction par l’utilisateur.

Méthode : unslop, créé par Damir Sokolovsky (@heydamir), sous licence CC BY 4.0 : https://github.com/heydamir/unslop. Instructions : https://github.com/heydamir/unslop/blob/main/skills/unslop/SKILL.md.

## Constats et corrections proposées

- Fond général et panneaux : dégradé et nombreuses teintes menthe. Passer à un fond gris très légèrement teinté et des surfaces blanches ; conserver le turquoise pour les données et les actions.
- Tableaux, filtres, sources et cartes : nombreux textes de 8 à 11 px, faibles contrastes. Utiliser une échelle 12/14/16 px, avec trois couleurs de texte et un contraste vérifié.
- Navigation, filtres, boutons, badges et cartes : arrondis en pilule omniprésents. Distinguer contrôles 8–10 px, cartes 12–16 px et fenêtres 16–20 px.
- Titres et sur-titres : slogans génériques, capitales espacées et répétition du contexte. Nommer les pages et leur périmètre directement, en casse phrase.
- KPI et assistant : pictogrammes décoratifs et étoile pour l’IA. Retirer les décorations inutiles et harmoniser les pictogrammes fonctionnels sur le jeu SVG de navigation.
- Navigation et cartes : espacements et hauteurs irréguliers. Appliquer une grille de 4 px et des lignes de navigation compactes.
- Chiffres des stocks : harmoniser l’alignement et utiliser des chiffres tabulaires.
- Graphiques : conserver les données existantes et leur rôle informatif ; accentuer la série utile et garder une grille neutre.

## Direction validée

1. Produit : aider les responsables de magasin et gestionnaires centraux à trouver et redistribuer les pièces du réseau.
2. Caractère : précis, calme, opérationnel.
3. Univers : magasin de pièces et fiche logistique ; fonds clairs neutres, encre pétrole, accent turquoise existant.
4. Moments : recommandation de la cascade et visualisation des stocks/besoins, où la couleur porte un sens métier.
5. Signature : codes MAG_01 → MAG_03 et références de pièces présentés comme des repères logistiques cohérents.

Conserver le nom STOCK-IA, les six pages, leur ordre, toutes les données et fonctionnalités, le changement de rôle et l’assistant déplaçable. Ne pas ajouter de données, images générées ou fonctions métier.

## Suite après validation

Passes : espacement ; couleur et contraste ; icônes ; textes ; typographie ; proportions ; détails ; graphiques ; états et mouvement utile. Revoir les rendus et vérifier les interactions existantes.

## Bilan des neuf passes

1. Espacement : rythme de 4 px, navigation compacte de 40 px, panneaux de 24 px et bords de page de 32 px. Espacements cohérents entre cartes, formulaires et tableaux.
2. Couleur : surfaces blanches et gris très peu teintés, suppression des dégradés, de la transparence décorative et des ombres colorées. Trois rôles de texte (#192522, #46534c, #66716c) ; accent #075c53. Contrastes calculés sur la surface secondaire #f1f4f2 : 14,27:1, 7,29:1 et 4,58:1 ; accent 7,12:1. Les états critiques et positifs gardent une couleur sémantique.
3. Icônes : suppression des pictogrammes décoratifs des KPI et des étoiles IA ; pictogrammes SVG fonctionnels à trait de 1,5, issus du même langage graphique que la navigation. Les exemples de recherche sont des libellés simples.
4. Textes : titres par page (tableau de bord, recherche, alertes, prévisions, dormants), casse phrase, libellés directs et placeholders courts. Les informations de démo, sources et limites restent présentes.
5. Typographie : DM Sans, poids 400/500, nombres tabulaires, références en monospace dans les tableaux. Texte courant 13–14 px, légendes 12 px ; codes et métadonnées secondaires à 11 px minimum. Suppression du tracking sur les petits textes.
6. Mise en page : application fluide avec barre latérale 256 px ; mêmes pages et ordre des sections. KPI compacts, tableaux larges et état du réseau dans un panneau secondaire. Empilement aux petites largeurs.
7. Détails : contrôles de 8 px, cartes de 12 px et panneaux de 16 px ; états de sélection, de survol et de focus visibles. Les codes MAG_01 et références de pièces forment les repères logistiques.
8. Visuels : pas d’image décorative. L’anneau de disponibilité et les graphiques de prévisions conservent leurs données calculées ; la série principale est turquoise sur une grille neutre.
9. Mouvement : transitions explicites de couleur, bordure et opacité à 160 ms, une courbe d’accélération ; aucun effet en boucle. Respect de prefers-reduced-motion et conservation du déplacement de l’assistant.

## Vérifications

- Quatre suites Node : recherche, assistant, dormants et prévisions.
- Navigation navigateur sur les six pages, pour le gestionnaire et les responsables MAG_01/MAG_02/MAG_03.
- Recherche rapide, annulation d’une redistribution et réponses de l’assistant.
- Largeur mobile de 390 px : aucune page ne dépasse la largeur de l’écran ; petits textes visibles de 11 px au minimum.
- Aucun message d’erreur JavaScript observé pendant ces parcours.
- Aucun changement des formules métier, du référentiel fictif ou des droits de vue simulés.

Aucune génération d’image ni vidéo. Méthode et références : unslop par Damir Sokolovsky (@heydamir), https://github.com/heydamir/unslop, CC BY 4.0.
