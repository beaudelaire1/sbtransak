"""Formulaires de gestion du CRM et des contenus (lot 1)."""

from __future__ import annotations

from django import forms

from apps.content import api as content
from apps.crm import api as crm
from apps.identity import api as identity

DATETIME_INPUT = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
DATE_INPUT = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def assignee_choices() -> list[tuple[str, str]]:
    staff = {s.id: s for s in identity.staff_members()}
    return [(str(i), staff[i].full_name or staff[i].email) for i in crm.assignees() if i in staff]


class AssignForm(forms.Form):
    user_id = forms.ChoiceField(label="Attribuer à")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user_id"].choices = assignee_choices()


class InteractionForm(forms.Form):
    kind = forms.ChoiceField(label="Type", choices=crm.InteractionKind.choices)
    content = forms.CharField(label="Compte rendu", widget=forms.Textarea(attrs={"rows": 3}), max_length=4000)
    occurred_at = forms.DateTimeField(
        label="Date", required=False, widget=DATETIME_INPUT, help_text="Laissez vide pour maintenant."
    )


class CloseInquiryForm(forms.Form):
    outcome = forms.ChoiceField(
        label="Issue", choices=[c for c in crm.InquiryOutcome.choices if c[0] != "CONVERTED"]
    )
    note = forms.CharField(label="Note", max_length=300, required=False)


class LeadForm(forms.Form):
    title = forms.CharField(label="Besoin", max_length=160)
    estimated_value = forms.DecimalField(
        label="Valeur estimée (€)", min_value=0, decimal_places=2, max_digits=12, required=False
    )
    assigned_to_id = forms.ChoiceField(label="Responsable", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to_id"].choices = [("", "Moi-même"), *assignee_choices()]


class FollowUpForm(forms.Form):
    due_at = forms.DateTimeField(label="Échéance", widget=DATETIME_INPUT)
    notes = forms.CharField(label="Objet de la relance", max_length=300, required=False)
    assigned_to_id = forms.ChoiceField(label="Responsable", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to_id"].choices = [("", "Responsable du prospect"), *assignee_choices()]


class LegalDraftForm(forms.Form):
    body = forms.CharField(
        label="Texte",
        widget=forms.Textarea(attrs={"rows": 22, "class": "font-mono text-sm"}),
        help_text=(
            "« ## Titre », « ### Sous-titre », « - élément de liste », **gras**. "
            "Une ligne vide sépare les paragraphes."
        ),
    )
    change_summary = forms.CharField(label="Résumé des modifications", max_length=300, required=False)
    effective_from = forms.DateField(label="En vigueur à partir du", required=False, widget=DATE_INPUT)


class FaqForm(forms.Form):
    theme = forms.ChoiceField(label="Thème", choices=content.FaqTheme.choices)
    question = forms.CharField(label="Question", max_length=200)
    answer = forms.CharField(label="Réponse", widget=forms.Textarea(attrs={"rows": 4}))
    position = forms.IntegerField(label="Ordre", min_value=0, initial=0, required=False)
    is_published = forms.BooleanField(label="Publiée", required=False, initial=True)


class BannerForm(forms.Form):
    slot = forms.ChoiceField(label="Emplacement", choices=content.BannerSlot.choices)
    title = forms.CharField(label="Titre", max_length=120)
    text = forms.CharField(label="Texte", max_length=240, required=False)
    link = forms.CharField(
        label="Lien", max_length=300, required=False, help_text="/promotions/ ou https://…"
    )
    starts_at = forms.DateTimeField(label="Début", widget=DATETIME_INPUT)
    ends_at = forms.DateTimeField(label="Fin", widget=DATETIME_INPUT)
    position = forms.IntegerField(label="Ordre", min_value=0, initial=0, required=False)
    image = forms.ImageField(label="Image (facultative)", required=False)


class ShowcaseForm(forms.Form):
    mode = forms.ChoiceField(label="Mode", choices=content.ShowcaseMode.choices, widget=forms.RadioSelect)
    skus = forms.CharField(
        label="Produits (références internes, dans l'ordre)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
