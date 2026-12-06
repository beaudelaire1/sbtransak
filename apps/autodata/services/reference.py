"""Cas d'usage du référentiel automobile (AUT-01, AUT-02)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.utils.text import slugify

from apps.autodata.models import Feature, Make, VehicleConfiguration, VehicleModel
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case

PERM = "autodata.manage_reference"


def _unique_slug(base: str, qs) -> str:
    slug = slugify(base)[:60] or "x"
    candidate, n = slug, 2
    while qs.filter(slug=candidate).exists():
        candidate, n = f"{slug}-{n}", n + 1
    return candidate


@use_case(permission=PERM, audit="autodata.make.save")
def save_make(ctx: UseCaseContext, *, make_id: UUID | None = None, name: str) -> Make:
    name = name.strip()
    if Make.objects.filter(name__iexact=name).exclude(pk=make_id).exists():
        raise BusinessRuleViolation("duplicate", "Ce constructeur existe déjà.", field="name")
    if make_id:
        make = Make.objects.select_for_update().get(pk=make_id)
        make.name = name
        make.save(update_fields=["name", "updated_at"])
    else:
        make = Make.objects.create(name=name, slug=_unique_slug(name, Make.objects.all()))
    ctx.audit(make, name=name)
    return make


@use_case(permission=PERM, audit="autodata.model.save")
def save_model(
    ctx: UseCaseContext, *, model_id: UUID | None = None, make_id: UUID, name: str
) -> VehicleModel:
    name = name.strip()
    siblings = VehicleModel.objects.filter(make_id=make_id)
    if siblings.filter(name__iexact=name).exclude(pk=model_id).exists():
        raise BusinessRuleViolation("duplicate", "Ce modèle existe déjà pour ce constructeur.", field="name")
    if model_id:
        model = VehicleModel.objects.select_for_update().get(pk=model_id)
        model.name, model.make_id = name, make_id
        model.save(update_fields=["name", "make", "updated_at"])
    else:
        model = VehicleModel.objects.create(make_id=make_id, name=name, slug=_unique_slug(name, siblings))
    ctx.audit(model, name=name, make_id=str(make_id))
    return model


CONFIG_FIELDS = (
    "label", "year_from", "year_to", "engine_code", "fuel_type", "engine_capacity_cc",
    "power_kw", "power_hp", "body_type", "source",
)  # fmt: skip


@use_case(permission=PERM, audit="autodata.configuration.save")
def save_configuration(
    ctx: UseCaseContext, *, configuration_id: UUID | None = None, model_id: UUID, data: dict[str, Any]
) -> VehicleConfiguration:
    values = {k: data.get(k) for k in CONFIG_FIELDS if k in data}
    if values.get("year_to") and values.get("year_from") and values["year_to"] < values["year_from"]:
        raise BusinessRuleViolation("years", "L'année de fin précède l'année de début.", field="year_to")
    if configuration_id:
        conf = VehicleConfiguration.objects.select_for_update().get(pk=configuration_id)
        for k, v in values.items():
            setattr(conf, k, v)
        conf.model_id = model_id
        conf.save()
    else:
        conf = VehicleConfiguration.objects.create(model_id=model_id, **values)
    ctx.audit(conf, **{k: str(v) for k, v in values.items()})
    return conf


@use_case(permission=PERM, audit="autodata.feature.save")
def save_feature(ctx: UseCaseContext, *, feature_id: UUID | None = None, family: str, name: str) -> Feature:
    name = name.strip()
    if Feature.objects.filter(name__iexact=name).exclude(pk=feature_id).exists():
        raise BusinessRuleViolation("duplicate", "Cet équipement existe déjà.", field="name")
    if feature_id:
        feature = Feature.objects.select_for_update().get(pk=feature_id)
        feature.family, feature.name = family, name
        feature.save(update_fields=["family", "name", "updated_at"])
    else:
        feature = Feature.objects.create(
            family=family, name=name, slug=_unique_slug(name, Feature.objects.all())
        )
    ctx.audit(feature, family=family, name=name)
    return feature
