# Règles métier

Référence : SPEC.md §8 (règles), §9 (calculs) et §4 (verrous de décision). Ce fichier liste les règles
**appliquées dans le code**, l'endroit où elles le sont et le test qui les vérifie. Il est complété à chaque lot.

## Principes

- Une règle métier vit dans un cas d'usage (`services/`, décorateur `@use_case`) ou dans `domain/`,
  jamais dans une vue ni un gabarit. Une violation lève `BusinessRuleViolation` (réponse 422).
- Une fonctionnalité qui dépend d'un verrou `D-xx` non tranché est bloquée côté serveur (`core.require_gate`).
- Toute écriture sensible est auditée et produit ses effets différés par l'outbox, après validation.

## Règles en vigueur (lot 0)

| Règle | Source | Mise en œuvre |
|---|---|---|
| Accès à `/gestion/` : compte actif, profil collaborateur actif, double authentification | SPEC IDN, §11 | `backoffice` middleware et décorateurs |
| Session de gestion : 8 h, expiration après 30 min d'inactivité | SPEC §11 | `identity` |
| Une demande entrante rattache le tiers existant par e-mail ou téléphone | CRM-02 | `crm.submit_inquiry` |
| Accusé de réception au client et alerte à l'équipe commerciale à chaque demande | SPEC §12 | `notifications.handlers` |
| Aucun e-mail envoyé dans une transaction ouverte | NTF-01 | outbox + `transaction.on_commit` |
| Un e-mail ou une notification n'est jamais produit deux fois pour le même fait | NTF-02 | clés de déduplication |
| Les liens des notifications internes ne pointent que vers le site | Sécurité | contrainte en base |
| Personne ne retire ses propres droits ni ne désactive son compte | BO, sécurité | `identity.manage_staff` |
| Le dernier `SUPER_ADMIN` actif ne peut être ni rétrogradé ni désactivé | Sécurité | `identity.manage_staff` |
| Seul un superutilisateur attribue le rôle `SUPER_ADMIN` | Sécurité | `identity.manage_staff` |
| Désactiver un collaborateur ferme ses sessions | Sécurité | `identity.manage_staff` |
| Numérotation des documents sans trou, par période | SPEC §8.6, ADR-006 | `core.next_number` |
| Un événement en échec est repris avec un délai croissant, puis mis en quarantaine après 8 essais | ADR-005 | `core.events` |
| Alerte d'exploitation : outbox en retard de plus de 5 min, quarantaine, tâche en échec | ARCHITECTURE §8.5 | `core.operations` (contrôle toutes les 5 min, alerte au plus une fois par heure) |

Les règles de prix, de stock, de commandes, de règlements et de factures (SPEC §8.1 à §8.7)
entrent dans ce tableau avec les lots 2 à 4.
