from django.db import models

from .base import BaseModel


class NumberSequence(BaseModel):
    """Numérotation sans trou (M5). Verrouillée dans la transaction qui émet le document."""

    key = models.CharField(max_length=40)
    period = models.CharField(max_length=20)
    next_value = models.PositiveBigIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key", "period"], name="number_sequence_unique"),
            models.CheckConstraint(condition=models.Q(next_value__gte=1), name="number_sequence_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.key}/{self.period} → {self.next_value}"
