"""Façade publique du module `autodata` (référentiel automobile)."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from apps.autodata.domain.choices import BodyType, FeatureFamily, FuelType, Gearbox, Transmission
from apps.autodata.models import Feature, Make, VehicleConfiguration, VehicleModel
from apps.autodata.services.reference import save_configuration, save_feature, save_make, save_model


@dataclass(frozen=True, slots=True)
class MakeView:
    id: UUID
    name: str
    slug: str


@dataclass(frozen=True, slots=True)
class ModelView:
    id: UUID
    make_id: UUID
    make_name: str
    name: str
    slug: str

    @property
    def full_name(self) -> str:
        return f"{self.make_name} {self.name}"


@dataclass(frozen=True, slots=True)
class ConfigurationView:
    id: UUID
    model_id: UUID
    make_name: str
    model_name: str
    label: str
    year_from: int
    year_to: int | None
    engine_code: str
    fuel_type: str
    fuel_label: str
    engine_capacity_cc: int | None
    power_kw: int | None
    power_hp: int | None
    body_type: str
    source: str

    @property
    def years(self) -> str:
        return f"{self.year_from}–{self.year_to}" if self.year_to else f"depuis {self.year_from}"

    @property
    def full_label(self) -> str:
        return f"{self.make_name} {self.model_name} {self.label} ({self.years})"


@dataclass(frozen=True, slots=True)
class FeatureView:
    id: UUID
    family: str
    family_label: str
    name: str
    slug: str


def _make(m: Make) -> MakeView:
    return MakeView(id=m.pk, name=m.name, slug=m.slug)


def _model(m: VehicleModel) -> ModelView:
    return ModelView(id=m.pk, make_id=m.make_id, make_name=m.make.name, name=m.name, slug=m.slug)


def _conf(c: VehicleConfiguration) -> ConfigurationView:
    return ConfigurationView(
        id=c.pk,
        model_id=c.model_id,
        make_name=c.model.make.name,
        model_name=c.model.name,
        label=c.label,
        year_from=c.year_from,
        year_to=c.year_to,
        engine_code=c.engine_code,
        fuel_type=c.fuel_type,
        fuel_label=c.get_fuel_type_display(),
        engine_capacity_cc=c.engine_capacity_cc,
        power_kw=c.power_kw,
        power_hp=c.power_hp,
        body_type=c.body_type,
        source=c.source,
    )


def _feature(f: Feature) -> FeatureView:
    return FeatureView(
        id=f.pk, family=f.family, family_label=f.get_family_display(), name=f.name, slug=f.slug
    )


def makes() -> list[MakeView]:
    return [_make(m) for m in Make.objects.all()]


def get_make(make_id: UUID) -> MakeView:
    return _make(Make.objects.get(pk=make_id))


def make_by_slug(slug: str) -> MakeView | None:
    m = Make.objects.filter(slug=slug).first()
    return _make(m) if m else None


def models_for(make_id: UUID) -> list[ModelView]:
    return [_model(m) for m in VehicleModel.objects.filter(make_id=make_id).select_related("make")]


def all_models() -> list[ModelView]:
    return [_model(m) for m in VehicleModel.objects.select_related("make")]


def get_model(model_id: UUID) -> ModelView:
    return _model(VehicleModel.objects.select_related("make").get(pk=model_id))


def models_by_ids(ids) -> dict[UUID, ModelView]:
    return {m.pk: _model(m) for m in VehicleModel.objects.filter(pk__in=list(ids)).select_related("make")}


def years_for_model(model_id: UUID) -> list[int]:
    """Années couvertes par au moins une configuration (sélecteur de véhicule, PRT-07)."""
    from apps.core import time

    current = time.business_year()
    years: set[int] = set()
    for c in VehicleConfiguration.objects.filter(model_id=model_id).only("year_from", "year_to"):
        years.update(range(c.year_from, (c.year_to or current) + 1))
    return sorted(years, reverse=True)


def configurations_for(model_id: UUID, year: int | None = None) -> list[ConfigurationView]:
    qs = VehicleConfiguration.objects.filter(model_id=model_id).select_related("model__make")
    if year:
        qs = qs.filter(year_from__lte=year).exclude(year_to__lt=year)
    return [_conf(c) for c in qs]


def get_configuration(configuration_id: UUID) -> ConfigurationView:
    return _conf(VehicleConfiguration.objects.select_related("model__make").get(pk=configuration_id))


def configurations_by_ids(ids) -> dict[UUID, ConfigurationView]:
    qs = VehicleConfiguration.objects.filter(pk__in=list(ids)).select_related("model__make")
    return {c.pk: _conf(c) for c in qs}


def all_configurations() -> list[ConfigurationView]:
    return [_conf(c) for c in VehicleConfiguration.objects.select_related("model__make")]


def features() -> list[FeatureView]:
    return [_feature(f) for f in Feature.objects.all()]


def features_by_ids(ids) -> list[FeatureView]:
    return [_feature(f) for f in Feature.objects.filter(pk__in=list(ids))]


__all__ = [
    "BodyType",
    "ConfigurationView",
    "FeatureFamily",
    "FeatureView",
    "FuelType",
    "Gearbox",
    "MakeView",
    "ModelView",
    "Transmission",
    "all_configurations",
    "all_models",
    "configurations_by_ids",
    "configurations_for",
    "features",
    "features_by_ids",
    "get_configuration",
    "get_make",
    "get_model",
    "make_by_slug",
    "makes",
    "models_by_ids",
    "models_for",
    "save_configuration",
    "save_feature",
    "save_make",
    "save_model",
    "years_for_model",
]
