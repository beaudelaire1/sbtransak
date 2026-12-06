# Base de données

Référence fonctionnelle : SPEC.md §6 (modèle cible) et ARCHITECTURE.md §7 (conventions).
Ce fichier décrit **ce qui existe dans le code** ; il est mis à jour à chaque lot (exigé par plan v1.0 §17).

## Conventions (ARCHITECTURE §7.2 et §7.3)

- PostgreSQL 16, extensions `pg_trgm` et `unaccent`, configuration de recherche `french_unaccent`.
- Clé primaire UUIDv7 (`BaseModel`), `created_at` et `updated_at` sur toutes les tables.
- Verrou optimiste `version` sur les objets modifiés par plusieurs personnes.
- Montants en centimes (entiers), devise EUR ; dates en UTC, affichées à l'heure de Cayenne.
- Contraintes en base pour tout invariant vérifiable (`CheckConstraint`, `UniqueConstraint`, index partiels).
- Chaque table appartient à un seul module ; aucune clé étrangère vers un modèle d'un autre module,
  sauf vers `identity.User` et `parties.Party` (ARCHITECTURE §4.3).
- Historique des statuts : une table `…StatusChange` par machine à états (`transition_to`).

## Tables par module (lot 0)

| Module | Modèle | Rôle | Garde-fous en base |
|---|---|---|---|
| core | `AuditEntry` | Journal d'audit, ajout seul | Déclencheur interdisant UPDATE et DELETE |
| core | `AccessLogEntry` | Consultation de données sensibles | Ajout seul |
| core | `StoredFile` | Fichiers (S3 public ou privé), empreinte SHA-256 | Clé de stockage unique |
| core | `DecisionGate`, `DecisionGateStatusChange` | Verrous D-01 à D-21 et leur historique | Code unique |
| core | `OutboxEvent` | Événements de domaine à distribuer (ADR-005) | Index partiel des événements dus |
| core | `ProcessedEvent` | Idempotence : un gestionnaire traite un événement une fois | Unicité `event` + `handler` |
| core | `NumberSequence` | Numérotation sans trou par clé et période | Unicité `key` + `period`, verrou de ligne |
| core | `BusinessSettings` | Coordonnées de l'entreprise (ligne unique) | Unicité `singleton` |
| identity | `User` | Compte (e-mail unique sans casse) | Index unique sur `lower(email)` |
| identity | `StaffProfile` | Profil collaborateur, plafond de remise | Un profil par utilisateur |
| parties | `Party` | Tiers unique : particulier ou professionnel (ADR-008) | — |
| crm | `Inquiry`, `InquiryStatusChange` | Demandes entrantes et leur cycle (SPEC §7.11) | Statut contrôlé par la machine à états |
| notifications | `EmailMessage` | Journal des e-mails, un par destinataire (NTF-02) | Clé de déduplication unique |
| notifications | `Notification` | Notifications internes (NTF-04) | Clé de déduplication unique, lien interne uniquement, index partiel des non lues |

Tables techniques : `django_tasks_database_*` (file des tâches, ADR-004), `allauth` (`account_*`, `mfa_*`),
`django_session`, `django_cache_table`.

## Migrations (ARCHITECTURE §7.4)

- `makemigrations --check` en CI ; migrations compatibles avec l'image précédente (ajout, puis bascule, puis retrait).
- Les rôles et permissions sont créés par migration de données (`sync_role_permissions`), jamais à la main.
- Sauvegarde vérifiée avant toute migration de production (DEPLOYMENT.md).
