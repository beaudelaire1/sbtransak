"""Listes fermées du référentiel automobile, partagées par les véhicules et le site public."""

from django.db import models


class FuelType(models.TextChoices):
    PETROL = "PETROL", "Essence"
    DIESEL = "DIESEL", "Diesel"
    HYBRID = "HYBRID", "Hybride"
    PLUGIN_HYBRID = "PLUGIN_HYBRID", "Hybride rechargeable"
    ELECTRIC = "ELECTRIC", "Électrique"
    LPG = "LPG", "GPL"
    OTHER = "OTHER", "Autre"


class BodyType(models.TextChoices):
    HATCHBACK = "HATCHBACK", "Citadine, compacte"
    SEDAN = "SEDAN", "Berline"
    ESTATE = "ESTATE", "Break"
    SUV = "SUV", "SUV, 4x4"
    PICKUP = "PICKUP", "Pick-up"
    VAN = "VAN", "Utilitaire"
    MPV = "MPV", "Monospace"
    COUPE = "COUPE", "Coupé"
    CONVERTIBLE = "CONVERTIBLE", "Cabriolet"
    OTHER = "OTHER", "Autre"


class Gearbox(models.TextChoices):
    MANUAL = "MANUAL", "Manuelle"
    AUTOMATIC = "AUTOMATIC", "Automatique"


class Transmission(models.TextChoices):
    FWD = "FWD", "Traction"
    RWD = "RWD", "Propulsion"
    AWD = "AWD", "Intégrale (4x4)"


class FeatureFamily(models.TextChoices):
    COMFORT = "COMFORT", "Confort"
    SAFETY = "SAFETY", "Sécurité"
    MULTIMEDIA = "MULTIMEDIA", "Multimédia"
    DRIVING = "DRIVING", "Aide à la conduite"
    EXTERIOR = "EXTERIOR", "Extérieur"
    UTILITY = "UTILITY", "Utilitaire"
