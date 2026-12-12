"""États d'un verrou de décision et catalogue D-01 à D-21 (SPEC.md §4)."""

from django.db import models

from apps.core.fsm import StateMachine, transition


class GateStatus(models.TextChoices):
    PENDING = "PENDING", "En attente"
    DECIDED = "DECIDED", "Tranchée"


GATE_MACHINE = StateMachine(
    states=tuple(GateStatus.values),
    transitions=(
        transition(
            [GateStatus.PENDING, GateStatus.DECIDED],
            GateStatus.DECIDED,
            permission="core.decide_gate",
            name="decide",
        ),
        transition(GateStatus.DECIDED, GateStatus.PENDING, permission="core.decide_gate", name="reopen"),
    ),
)

# (code, sujet, question, comportement par défaut) — copie de SPEC.md §4.
GATES: tuple[tuple[str, str, str, str], ...] = (
    (
        "D-01",
        "Commande en ligne",
        "La validation en ligne engage-t-elle le client (vente à distance) ou n'est-ce qu'une demande ?",
        "Pièces : commande soumise, à confirmer par un commercial. "
        "Véhicules : demande de réservation uniquement.",
    ),
    (
        "D-02",
        "Durée des allocations",
        "Durée d'une allocation en ligne et d'une réservation de véhicule",
        "Allocation en ligne : 48 h. Réservation de véhicule : fixée à la main par le commercial, "
        "7 jours au plus. Paramétrable.",
    ),
    (
        "D-03",
        "Vente sur commande",
        "Vendre une pièce non détenue en stock ?",
        "Interdit. Une ligne ne peut pas dépasser la quantité disponible.",
    ),
    ("D-04", "Paiement en ligne", "Prestataire et modalités", "Désactivé."),
    (
        "D-05",
        "Moyens de paiement sur place",
        "Espèces, carte, virement, chèque, autres",
        "Moyens activables dans les paramètres. Aucun n'est actif par défaut.",
    ),
    ("D-06", "Exécution", "Retrait, livraison locale, expédition", "Retrait seul."),
    (
        "D-07",
        "Frais de livraison",
        "Calcul et conditions",
        "Aucun frais tant que la livraison est désactivée.",
    ),
    (
        "D-08",
        "Acompte véhicule",
        "Montant fixe, pourcentage ou décision commerciale",
        "Saisi par le commercial, sans minimum.",
    ),
    (
        "D-09",
        "Financement",
        "Solution de financement proposée ?",
        "Aucune. Pas de mention de crédit sur le site.",
    ),
    (
        "D-10",
        "Garanties commerciales",
        "Durées et conditions par type de produit",
        "Champs facultatifs sur la fiche. Les garanties légales s'affichent toujours.",
    ),
    (
        "D-11",
        "Fiscalité",
        "Régime, taux, mentions",
        "TVA réglée dans Paramètres › TVA.",
    ),
    (
        "D-12",
        "Facturation et caisse",
        "Formats de numérotation, conditions de paiement, obligation de logiciel de caisse certifié",
        "Préfixes réglés dans Paramètres › Entreprise (FAC, AV).",
    ),
    ("D-13", "Compatibilités", "Source des données", "Saisie manuelle, statut « non vérifiée » par défaut."),
    ("D-14", "Disponibilité fournisseurs", "Mode de récupération", "Saisie manuelle des offres."),
    ("D-15", "Équipe", "Nombre et profils des collaborateurs", "Rôles du §2."),
    (
        "D-16",
        "Registre",
        "Papier alimenté par export, ou registre numérique conforme ISO 14641-1",
        "Export PDF quotidien à reporter sur le registre papier coté et paraphé.",
    ),
    (
        "D-17",
        "Reprises, dépôt-vente",
        "Activités pratiquées ?",
        "Reprise possible comme achat direct. Pas de dépôt-vente.",
    ),
    (
        "D-18",
        "Démontage de véhicules",
        "SB Transak démonte-t-il des véhicules ?",
        "Non géré. Le VIN du véhicule donneur PEUT être saisi sur une pièce.",
    ),
    (
        "D-19",
        "Tarifs professionnels",
        "Grille de prix ou remises dédiées",
        "Prix unique. Remise manuelle sur devis.",
    ),
    ("D-20", "Clients hors Guyane", "Vente et expédition hors du territoire", "Non géré."),
    (
        "D-21",
        "Reprise de données",
        "Données existantes à importer",
        "Import CSV des pièces et des clients au lot 1, si fichiers fournis.",
    ),
)


# Décisions prises par la direction elle-même et réglées dans les paramètres (DECISIONS.md, « Facturation sans
# verrou D-11 / D-12 ») : aucune fonction n'attend leur décision, l'écran les présente comme réglées.
SETTINGS_DRIVEN_GATES: dict[str, str] = {
    code: default for code, _subject, _question, default in GATES if code in ("D-11", "D-12")
}
