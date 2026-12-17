# Équipe 01 — Hackathon IA Code4Sud × Oreus

Projet de l'équipe 01, réalisé pendant le hackathon (L'Épopée, Marseille, 16-18 décembre 2026). Organisé par Code4Sud avec Oreus, HPE, AMD et iQANTO, avec le soutien de Bpifrance.

## Le projet

STOCK-IA aide les responsables de magasins à rechercher une pièce dans leur stock, puis dans les autres magasins, avant de comparer les fournisseurs. Cette première interface utilise uniquement des données fictives et simule la validation humaine des propositions.

## Lancer le projet

```bash
python3 -m http.server 8000
```

Ouvrez http://localhost:8000. Aucun outil de compilation ni dépendance JavaScript ne sont nécessaires. Vous pouvez aussi ouvrir `index.html` directement. Les polices Google Fonts disposent de polices de repli hors ligne.

### Vues de démonstration

L’application s’ouvre directement, sans inscription ni connexion. Le sélecteur « Vue de démonstration » dans la barre latérale permet de passer du gestionnaire central au responsable de chaque magasin. Le choix est mémorisé localement si le navigateur le permet. Les données et l’assistant s’adaptent au rôle sélectionné. Ce sélecteur ne constitue pas un contrôle d’accès.

### Parcours de démonstration

- Recherche : trois scénarios (mutualisation moto, fournisseur auto, stock local).
- Sources et calculs : détails repliables dans la recommandation. Les scores fournisseurs sont illustratifs.
- Validation : confirmation simulée, aucune commande ni expédition réelle.
- Tableau de bord : références distinctes, pièces disponibles, alertes sous sécurité et ruptures, calculées sur le périmètre sélectionné. Les ruptures font partie des alertes.
- Stocks et alertes : même référentiel fictif partagé avec le tableau de bord (3 références par magasin).
- Navigation : tableau de bord, recherche, stocks, alertes ; stocks dormants avec valorisation et redistribution simulée.
- L’intégration des CSV, du moteur métier et d’Oreus reste à réaliser.

## Publier sur le site du hackathon

1. Complétez `projet.json` (nom, pitch, description, écoles, technologies, liens).
2. Ajoutez vos captures dans `captures/` et listez-les dans `projet.json`.
3. Déposez votre vidéo de démo à la racine du dépôt, sous le nom `video.mp4`, et écrivez `"video": "video.mp4"` dans `projet.json` : elle se lit sur votre fiche. Un enregistrement d'écran de 1 à 3 minutes, en MP4 (H.264), 1080p, de moins de 50 Mo ; GitHub refuse un fichier de plus de 100 Mo.
4. Poussez sur `main` : votre fiche est mise à jour en une à deux minutes. Elle reste cachée au public jusqu'à la révélation des projets (vendredi 18 décembre à 11h30) ; d'ici là, vérifiez-la avec le lien d'aperçu épinglé dans le salon Discord de votre équipe.

Toute la doc : https://belugo.code4sud.fr/doc/

## Démo en ligne

Si votre projet est un site sans serveur, il est publié automatiquement sur GitHub Pages à chaque push :
`https://code4sud.github.io/2026-12-equipe-01/`. Reportez cette adresse dans le champ `demo` de `projet.json`.

## Licence

MIT — voir `LICENSE`.

### Stocks dormants

La page `#dormants` propose les seuils de 6, 12 et 24 mois révolus, avec filtres famille et magasin cédant (gestionnaire central). Le responsable voit les dormants de son propre magasin et peut soumettre une proposition ; le gestionnaire central peut valider les propositions du réseau. Les statuts sont conservés en mémoire pendant la visite et réinitialisés au rechargement.

Le PMP et les dates de dernière sortie sont fictifs, associés au référentiel de stock existant dans `dormants.js`. La valeur immobilisée utilise le stock physique, les redistributions utilisent le stock disponible après réservations et sécurité. Les besoins cibles sont plafonnés à 3 mois de consommation. L’allocation globale traite les stocks les plus anciens d’abord et évite de servir deux fois un même besoin. La valeur redistribuée ne constitue pas une économie et n’inclut pas le transport. Aucune action réelle ni modification de stock.

Vérifier les calculs et les allocations : `node tests/dormants.cjs`.

### Assistant flottant

Le bouton « Assistant IA » ouvre une fenêtre déplaçable par son en-tête (souris ou tactile), disponible sur toutes les vues de l’application. « Recentrer » rétablit sa position, Échap ferme la fenêtre, ↺ efface la conversation. Entrée envoie la question, Maj + Entrée ajoute une ligne. La conversation reste en mémoire et disparaît au rechargement.

Cette version est un assistant déterministe local, sans appel à un modèle externe. Il reconnaît les questions sur les stocks, références, alertes, ruptures, dormants et redistributions. Chaque réponse affiche la date et les sources ainsi qu’un détail repliable des calculs. Le responsable est limité aux données de son magasin ; le gestionnaire central peut préciser MAG_01, MAG_02 ou MAG_03. Les propositions de redistribution mentionnent les partenaires du réseau. Les questions non reconnues sont signalées sans résultat inventé. L’intégration d’Oreus au moteur de calcul reste à réaliser.

Vérifier les réponses et le périmètre des rôles : `node tests/assistant.cjs`.

### Prévisions des besoins

La page `#previsions` affiche des projections cumulées à 1, 3 et 6 mois, une courbe sur six mois, la répartition Auto/Moto et un tableau des besoins par pièce et magasin. Le responsable est limité à son magasin ; le gestionnaire central dispose des filtres réseau/magasin et famille. Les boutons de recherche préremplissent la pièce et le magasin.

Méthode de démonstration : moyenne des six derniers mois synthétiques disponibles (quatre pour le filtre MAG_02), multipliée par l’horizon, arrondie au supérieur. Les historiques absents restent non estimés et ne sont pas assimilés à une consommation nulle. L’indice de fiabilité est une heuristique de profondeur d’historique et d’horizon, expliquée dans la page ; il n’est pas une précision statistique validée. La bande ± 25 % est un scénario de sensibilité illustratif. Le besoin à couvrir inclut le seuil de sécurité, avant mutualisation et sans constituer une commande. Les séries se trouvent dans `forecasts.js` ; aucune donnée métier ni IA externe n’est utilisée.

Vérifier les projections : `node tests/forecasts.cjs`.

### Direction visuelle

La passe de finition utilise la méthode [unslop](https://github.com/heydamir/unslop), créée par Damir Sokolovsky (@heydamir), sous licence CC BY 4.0. Direction retenue : précise, calme et opérationnelle, avec surfaces neutres, accent pétrole/turquoise et repères de magasins. L’audit et le bilan des neuf passes se trouvent dans `design/unslop-audit.md`. Le thème est défini dans `theme.css` ; les fonctionnalités et données de démonstration sont conservées.
