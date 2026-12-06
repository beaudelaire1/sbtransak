# Plan d’implémentation — page d’accueil SB Transak Guyane

## 1. Objectif

Créer une page d’accueil de démonstration, à l’adresse `/`, qui présente clairement les deux activités de SB Transak Guyane : la vente de véhicules neufs et d’occasion, et la recherche ou commande de pièces automobiles. Elle doit inspirer confiance, guider le visiteur vers la bonne démarche et fonctionner sur mobile comme sur ordinateur.

La page s’intègre au projet décrit dans [`plan.md`](./plan.md) : Django, templates rendus côté serveur, Tailwind CSS 4, HTMX pour les interactions qui le justifient et Alpine.js uniquement pour les comportements d’interface locaux. Ce périmètre couvre l’accueil et ses composants. Il ne comprend pas la réalisation des catalogues, des commandes, du CRM ni d’un paiement.

## 2. Parcours et contenu

Ordre de lecture proposé, du haut vers le bas :

1. **Bandeau de contact discret** : zone desservie et raccourci d’appel, uniquement après validation des coordonnées et des modalités de contact. Omettre le bandeau si ces informations ne sont pas confirmées.
2. **En-tête** : mot-symbole SB Transak Guyane, liens Véhicules, Pièces, À propos et Contact ; bouton d’action « Nous contacter ». Le menu mobile reste accessible au clavier.
3. **Présentation principale** : titre « Votre prochain véhicule en Guyane commence ici », phrase d’appui « Véhicules neufs et d’occasion, pièces automobiles », puis deux actions visibles : « Découvrir les véhicules » et « Trouver une pièce ».
4. **Accès rapide à la recherche** : deux formulaires distincts seulement lorsque les vues et résultats serveur existent. Dans la maquette statique, les actions renvoient aux sections locales et à la page de contact ; aucun faux formulaire de recherche n’est activé.
5. **Sélection de véhicules** : quelques véhicules publiés, avec photo, modèle, année, kilométrage et prix uniquement si ces données sont renseignées et validées. En l’absence de fiches validées, afficher un état vide explicite. Le visuel de la Mercedes CLA vient de la page de référence Garageleroyer fournie par le client et porte la mention « visuel d’illustration » ; ce n’est pas une annonce SB Transak.
6. **Pièces automobiles** : explication courte de la recherche de pièces et bouton vers le contact. Ne pas afficher un catalogue fictif ni promettre une disponibilité instantanée.
7. **Promotions** : afficher ce bloc seulement lorsqu’une promotion active et vérifiée existe ; sinon l’omettre.
8. **Présentation et réassurance** : quelques lignes sur l’activité en Guyane, sans ajouter de garantie, délai, financement ou service qui n’a pas été confirmé.
9. **Contact** : la page d’accueil propose un accès vers `contact.html`, qui porte le formulaire. Aucun formulaire n’est intégré à l’accueil. Utiliser les numéros et adresses de `card.jpg` seulement après confirmation qu’ils sont toujours les coordonnées publiques à afficher.
10. **Pied de page** : accès aux sections véhicules et pièces, à la page de contact et, lorsque les pages existent, aux mentions légales, à la confidentialité et aux CGV.

Pour une première démonstration sans catalogue raccordé, les liens véhicules et pièces pointent vers des sections locales avec un état vide ou une instruction de demande. Le contact est une page séparée. Ne pas afficher de lien actif vers une page inexistante. Les recherches ne doivent être activées que lorsque leurs vues et résultats sont raccordés.

## 3. Identité visuelle

`card.jpg` sert de référence pour le noir, l’or et l’univers automobile / transport international. La carte est dense et contient déjà du texte de contact : ne pas l’étirer en arrière-plan du site ni la traiter comme une photo de véhicule. Si aucun logo propre n’est fourni, créer un mot-symbole texte lisible « SB TRANSAK GUYANE » ; garder l’image comme référence ou visuel secondaire après validation de son affichage.

Palette de départ proposée, à centraliser en variables CSS/Tailwind :

| Rôle | Couleur | Usage |
|---|---|---|
| Noir profond | `#07080A` | En-tête, hero, footer |
| Anthracite | `#17191D` | Panneaux sur fond sombre |
| Or principal | `#D6A53A` | CTA sur fond sombre, repères graphiques |
| Or foncé | `#805B0A` | Texte et icônes or sur fond clair |
| Blanc cassé | `#F6F7FB` | Fond principal et sections alternées |
| Blanc | `#FFFFFF` | Cartes et champs |
| Gris texte | `#64748B` | Texte secondaire |
| Vert | `#178247` | États positifs seulement |
| Rouge | `#B93832` | Alertes ou promotions vérifiées, avec parcimonie |

Sur fond or, utiliser du texte noir ; sur fond clair, utiliser l’or foncé pour le texte. Éviter les petits textes jaune clair sur blanc. Vérifier les contrastes, la visibilité du focus et les états des boutons. Reprendre Space Grotesk pour les titres et Inter pour le texte, conformément au plan général. Utiliser les effets lumineux de la carte avec retenue : pas de texte décoratif illisible, de clignotement ou d’animation imposée.

## 4. Données et interactions

- Alimenter les cartes par les sélecteurs Django et les produits publiés, jamais par un tableau codé en dur dans le template.
- Respecter les statuts de publication et de disponibilité définis par le domaine métier ; une demande de renseignement ne vaut pas réservation.
- Préparer les contenus de démonstration dans les modèles et l’administration Django. Vérifier photos, prix, états et disponibilité avant la présentation. Si les données sont fictives, les signaler explicitement comme exemples et ne pas les présenter comme des offres commerciales réelles.
- Prévoir un état vide soigné pour une sélection ou une promotion absente. Ne pas afficher de compteurs ou d’avis inventés.
- Utiliser des requêtes GET pour la recherche publique et HTMX seulement si un résultat partiel réellement connecté améliore le parcours. Toute validation métier reste côté serveur.
- Prévoir les liens `tel:` et `mailto:` uniquement avec les coordonnées validées. Le formulaire de contact, s’il est inclus, doit valider côté serveur et expliquer clairement la suite donnée à la demande.
- Optimiser les photos (formats adaptés, dimensions explicites, chargement différé sous la ligne de flottaison, texte alternatif pertinent) et éviter de charger la carte de visite à sa résolution maximale si elle est présentée.

## 5. Acompte : limite à respecter

Le plan général indique que le montant ou le mode de calcul de l’acompte véhicule, les paiements acceptés et le prestataire de paiement restent à confirmer. L’accueil peut donc présenter une action de contact ou de demande d’information sur les modalités d’acompte, mais ne doit ni afficher de montant, ni encaisser, ni laisser croire qu’un véhicule est réservé. Avant d’ajouter une réservation ou un paiement, faire valider les conditions commerciales, le montant, les règles d’annulation/remboursement, le moyen de paiement et les textes légaux applicables. Cette décision relève d’une phase métier distincte.

## 6. Découpage d’implémentation

### Étape A — Préparer la démonstration

- Confirmer les coordonnées publiques, les textes commerciaux et les éventuels termes à employer pour l’acompte.
- Choisir les véhicules et contenus réellement présentables ; réunir des photos propres et les informations confirmées.
- Vérifier l’existence des routes cibles `/vehicules/`, `/pieces/` et `/contact/`. Pour celles qui ne sont pas prêtes, garder des ancres locales ou retirer l’action dépendante.

### Étape B — Construire la page

- Ajouter la vue d’accueil et la route `/` dans l’application publique prévue par l’architecture Django.
- Créer le template de page et ses composants réutilisables : en-tête, hero, recherche, cartes véhicule, section pièces, contact et pied de page.
- Définir les couleurs, la typographie, les espacements, les états de boutons et les règles responsive dans le système Tailwind existant.
- Relier les sections dynamiques aux sélecteurs de données publiées ; ajouter les états vides.

### Étape C — Préparer l’index de démonstration

- Renseigner les contenus de démonstration via l’administration ou les mécanismes de données du projet, et non dans le HTML.
- Tester manuellement les liens, formulaires, appels et adresses e-mail sur téléphone et ordinateur.
- Vérifier clavier, focus, contrastes, textes alternatifs, absence de liens cassés, affichage des états vides et absence de promesses commerciales non validées.
- Faire relire l’écran par SB Transak Guyane et corriger les coordonnées, le wording et les visuels avant présentation au client.

## 7. Fichiers prévus

À adapter à la structure Django réellement présente lors du développement :

```text
apps/core/views/public.py       # vue d’accueil et sélection des contenus
apps/core/urls.py               # route /
templates/base.html             # structure commune et métadonnées
templates/pages/home.html       # composition de l’accueil
templates/components/home/      # composants d’accueil réutilisables
static/src/input.css            # variables et styles Tailwind, si ce point d’entrée existe
static/images/                  # logo validé et médias optimisés
```

Ne pas créer une nouvelle application si l’architecture existante possède déjà une application publique adaptée. Documenter les écarts dans `ROADMAP.md` ou le document de décision approprié.

## 8. Critères d’acceptation

- `/` répond et présente correctement la marque, les deux activités et un moyen de contact validé.
- Le visiteur comprend en quelques secondes où consulter les véhicules et comment demander une pièce.
- Tous les boutons ont une destination ou une action opérationnelle ; aucun faux parcours de recherche, de réservation ou de paiement n’est visible.
- Les offres affichées viennent de données publiées et vérifiées, ou sont explicitement signalées comme exemples de démonstration.
- La page reste lisible et utilisable sur mobile, au clavier et avec des contrastes adaptés.
- Aucun montant d’acompte, délai, niveau de stock, promotion, garantie ou avantage non confirmé n’est présenté comme un fait.
- Les médias chargent correctement, le contenu principal est compréhensible sans l’image, et les métadonnées de base (titre, description, langue française) sont définies.

## 9. Hors périmètre de cette livraison

Catalogue complet et filtres, fiches produits, création de leads dans le CRM, panier, commande, réservation, calcul ou encaissement d’acompte, paiement, espace client, promotions administrables et pages juridiques. L’accueil peut y faire référence uniquement quand la destination existe et que le contenu métier est validé.
