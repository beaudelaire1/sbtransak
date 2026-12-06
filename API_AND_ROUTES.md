# Routes et conventions HTTP

Cible complète : SPEC.md §10. Routes actives (lots 0 à 3) :

| Route | Module | Rôle |
|---|---|---|
| `/` | storefront | Accueil |
| `/contact/` | storefront | Formulaire de contact → `crm.submit_inquiry` (demande `CONTACT`, canal `WEB`) |
| `/connexion/`, `/inscription/`, `/deconnexion/`, `/mot-de-passe-oublie/` | allauth | Authentification |
| `/compte/acces/…` | allauth | E-mails, mot de passe, double authentification (`2fa/`) |
| `/compte/`, `/compte/securite/` | account | Espace client |
| `/compte/notifications/`, `…/tout-lire/` (POST) | account | Notifications du client (ACC, NTF-04) |
| `/gestion/` | backoffice | Tableau de bord par rôle (BO-02) |
| `/gestion/notifications/` | backoffice | Notifications internes ; `…/<id>/lue/` et `…/tout-lire/` en POST, `…/badge/` (fragment, rafraîchi toutes les 60 s et sur l'événement `notifications-changed`) |
| `/gestion/demandes/` | backoffice | Demandes visibles selon le rôle |
| `/gestion/utilisateurs/` | backoffice | Collaborateurs : liste, `inviter/` (POST), fiche `<id>/` (rôles), `<id>/activation/` (POST) — `identity.manage_users` |
| `/gestion/parametres/` | backoffice | Verrous D-01 à D-21 et paramètres de l'entreprise |
| `/gestion/audit/` | backoffice | Journal d'audit, filtres : texte, auteur, période (heure de Cayenne) |
| `/gestion/supervision/` | backoffice | Santé technique, alertes en cours, outbox, tâches, e-mails ; relance d'un événement ou d'un e-mail (POST) — `core.view_operations` |
| `/vehicules/`, `/vehicules/<slug>/` | storefront | Catalogue et fiche véhicule (filtres en GET, fragment htmx `#resultats`, 301 sur ancien slug) |
| `/pieces/`, `/pieces/<slug>/`, `/pieces/selecteur/` | storefront | Catalogue des pièces, fiche, sélecteur de véhicule (mémorisé en session) |
| `/promotions/`, `/recherche/`, `/demande/` | storefront | Promotions, recherche plein texte, demande d'information, de devis, de rappel ou de réservation |
| `/a-propos/`, `/faq/`, `/cgv/`, `/confidentialite/`, `/mentions-legales/`, `/cookies/` | storefront | Pages de contenu ; `?version=<n>` pour une version légale antérieure |
| `/sitemap.xml`, `/robots.txt` | storefront | Référencement |
| `/gestion/vehicules/…`, `/gestion/pieces/…` | backoffice | Fiches, coûts, cycle de préparation, publication, prix, photos, références, compatibilités |
| `/gestion/catalogue/`, `/gestion/referentiel/`, `/gestion/compatibilites/` | backoffice | Catégories, marques, promotions ; référentiel véhicules ; compatibilités à vérifier |
| `/gestion/stock/…` | backoffice | Stock, mouvements, ajustements, seuils, réservations, inventaires |
| `/gestion/demandes/<id>/`, `/gestion/prospects/…`, `/gestion/relances/` | backoffice | CRM : attribution, échanges, conversion, clôture, relances |
| `/gestion/contenus/…` | backoffice | Pages légales versionnées, FAQ, bannières, vitrines |
| `/gestion/achats/` | backoffice | Commandes fournisseurs (`?statut=`), création (POST, y compris depuis les alertes de seuil), fiche `commandes/<id>/`, actions en POST (`ligne`, `envoyer`, `annuler`, `clore`, `receptionner`…), bon de commande `…/pdf/` (URL signée du stockage privé) |
| `/gestion/achats/receptions/…` | backoffice | Réceptions : quantités reçues, identification, frais d'approche (justificatif), aperçu des coûts, validation, retour fournisseur |
| `/gestion/achats/fournisseurs/…`, `/gestion/achats/achats-directs/…`, `/gestion/achats/retours/` | backoffice | Fournisseurs et offres ; rachats à un particulier (PRC-08) ; retours |
| `/gestion/registre/` | backoffice | Registre des objets mobiliers, affiché après motif (GET) ; `<id>/` (identité en POST avec motif), `<id>/rectifier/` (POST), `export/` (PDF, POST avec motif), `consultations/` |
| `/gestion/tiers/` | backoffice | Clients et tiers : recherche, création (`nouveau/`, POST), fiche `<id>/` ; actions POST `modifier`, `adresse`, `retirer-adresse`, `consentement`, `justificatif` (chiffré), `merge` (direction), `devis`, `commande` |
| `/gestion/devis/` | backoffice | Devis (`?statut=`, `?q=`), fiche `<id>/` ; actions POST `entete`, `ligne`, `retirer-ligne`, `envoyer` (version figée, PDF), `reviser`, `accepter` (preuve jointe), `refuser`, `convertir` ; `versions/<id>/pdf/` |
| `/gestion/commandes/` | backoffice | Commandes (`?statut=OPEN` par défaut), fiche `<id>/` ; actions POST `notes`, `ligne`, `retirer-ligne`, `confirmer` (réservation), `annuler`, `preparer` (exécution), `retour`, `facturer`, `acompte`, `reglement` (clé d'idempotence) |
| `/gestion/executions/` | backoffice | Retraits et livraisons ; fiche `<id>/` ; actions POST `prete`, `remettre`, `annuler` |
| `/gestion/retours/` | backoffice | Retours clients ; actions POST `recevoir` (remise en stock, avoir en brouillon), `clore`, `refuser` |
| `/gestion/factures/` | backoffice | Factures, acomptes, avoirs ; fiche `<id>/`, `pdf/` (URL signée) ; actions POST `emettre`, `abandonner`, `avoir` |
| `/gestion/reglements/` | backoffice | Règlements et remboursements ; actions POST `contre-passer`, `rembourser` |
| `/gestion/exports-comptables/` | backoffice | Journal des ventes et des encaissements par période (`?start=&end=&journal=ventes` ou `encaissements`) ; CSV par défaut, `&format=xlsx` pour Excel (montants et dates typés) |
| `/paiement/<jeton>/` | storefront | Page de paiement à la charte (jeton signé, 14 jours) ; POST ouvre la session Stripe Checkout ; `merci/` et `annule/` n'enregistrent rien |
| `/webhooks/stripe/` | storefront | Webhook Stripe (POST, signature HMAC vérifiée, tolérance 5 min, événement brut conservé, idempotent) ; 400 si signature invalide, 503 si non configuré |
| `/panier/` | storefront | Panier (session ou compte) ; POST `ajouter/` (`sku`, `quantity`), `modifier/` (fragment htmx `#cart`) |
| `/commande/` | storefront | Validation (connexion et e-mail vérifié) : CGV, total attendu, clé d'idempotence ; crée la commande soumise |
| `/compte/` | account | Tableau de bord client |
| `/compte/profil/`, `/compte/adresses/`, `/compte/securite/` | account | Profil, alertes et consentements ; adresses (`<id>/`, `<id>/supprimer/`) ; sécurité |
| `/compte/favoris/` | account | Favoris ; POST `modifier/` (`sku`, `action=add` ou `remove`) |
| `/compte/demandes/` | account | Demandes (CRM), dont demandes de réservation |
| `/compte/devis/`, `/compte/devis/<numero>/` | account | Devis envoyés, versions figées, `v<n>.pdf` ; POST : acceptation |
| `/compte/commandes/`, `/compte/commandes/<numero>/` | account | Commandes ; POST `annuler/` (commande soumise) ; `retractation/` |
| `/compte/factures/` | account | Factures, acomptes, avoirs et règlements ; `<numero>.pdf` (URL signée courte) |
| `/compte/notifications/`, `/compte/donnees/` | account | Notifications ; export JSON (`?format=json`) et fermeture du compte |
| `/gestion/commandes/<id>/` | backoffice | Action POST `rejeter` pour une commande en ligne soumise |
| `/gestion/import/` | backoffice | Imports Excel (.xlsx) ou CSV (D-21) : `?type=parts|prices|clients`, `&modele=1` télécharge le modèle (ou les prix actuels) ; simulation puis import réel |
| Listes de la gestion | backoffice | `?…&export=xlsx` sur stock, pièces, véhicules, tiers, commandes, factures, règlements : export Excel des filtres en cours (20 000 lignes au plus) |
| `/gestion/stock/inventaires/<id>/` | backoffice | `?export=xlsx` feuille de comptage ; POST `action=import` réimporte les quantités (tout ou rien) |
| `/gestion/indicateurs/` | backoffice | Indicateurs §9.6 (`?periode=jour|semaine|mois|annee`, ou `perso&debut=&fin=`) ; `&export=tableau` ou `historique` (CSV « ; », BOM ; `&format=xlsx` pour Excel) |
| `/media/public/…` | config | Photos publiques, seulement si `FILE_STORAGE=local` |
| `/healthz`, `/readyz` | core | Santé du processus ; base joignable et migrations appliquées |
| `DJANGO_ADMIN_URL` | admin | Admin Django restreinte |

## Conventions

- Une même URL rend la page complète ou un fragment (`HX-Request`), grâce aux *template partials*
  de Django 6 : `render(request, "gabarit.html#fragment")`.
- Écriture : POST uniquement, jeton CSRF transmis par `hx-headers` sur `<body>`.
- Aucune expression JavaScript dans les attributs htmx ni Alpine (CSP stricte).

| Cas | Code |
|---|---|
| Règle métier violée, formulaire invalide | 422 (fragment) |
| Limite de débit atteinte | 429 |
| Non authentifié en htmx | 401 + `HX-Redirect` vers `/connexion/` |
| Permission refusée | 403 |
| Objet hors périmètre | 404 |
