from django.db import models

from .base import BaseModel


class StoredFile(BaseModel):
    """Fichier stocké (ARCHITECTURE.md §5.12). Le contenu vit dans le stockage objet."""

    class Bucket(models.TextChoices):
        PUBLIC = "public", "Public"
        PRIVATE = "private", "Privé"

    bucket = models.CharField(max_length=10, choices=Bucket.choices)
    key = models.CharField(max_length=300, unique=True)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    mime_type = models.CharField(max_length=100)
    original_name = models.CharField(max_length=255, blank=True)
    owner_module = models.CharField(max_length=40)

    class Meta:
        verbose_name = "fichier"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(bucket__in=["public", "private"]), name="stored_file_bucket"
            ),
        ]

    def __str__(self) -> str:
        return self.key
