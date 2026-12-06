"""Instantanés d'indicateurs (SPEC §6.15, RPT-04)."""

from django.db import models

from apps.core.models.base import BaseModel


class KpiSnapshot(BaseModel):
    """Valeur figée d'un indicateur pour un jour de Cayenne. Unique `(date, metric, dimension)`."""

    date = models.DateField("jour (Cayenne)")
    metric = models.CharField("indicateur", max_length=40)
    dimension = models.JSONField(default=dict, blank=True)
    value = models.DecimalField(max_digits=18, decimal_places=4)

    class Meta:
        ordering = ["-date", "metric"]
        default_permissions = ()
        permissions = [
            ("view_reports", "Consulter les indicateurs d'activité"),
            ("view_financials", "Consulter les indicateurs financiers"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["date", "metric", "dimension"], name="kpi_snapshot_unique"),
        ]
        indexes = [models.Index(fields=["metric", "-date"], name="kpi_metric_date")]

    def __str__(self) -> str:
        return f"{self.date} {self.metric} = {self.value}"


__all__ = ["KpiSnapshot"]
