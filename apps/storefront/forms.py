from django import forms

from apps.core.integrations import human_verifier
from apps.parties.api import normalize_phone

CONSENT_TEXT = "J'accepte que SB Transak Guyane utilise ces informations pour répondre à ma demande."


class HumanCheckMixin:
    """Vérification Turnstile si elle est configurée (champ `cf-turnstile-response` posé par le widget)."""

    HUMAN_CHECK_ERROR = "La vérification anti-robot a échoué. Merci de la refaire avant d'envoyer."

    def setup_human_check(self, remote_ip: str | None) -> None:
        self.human_verifier = human_verifier()
        self.remote_ip = remote_ip

    @property
    def turnstile_site_key(self) -> str:
        verifier = getattr(self, "human_verifier", None)
        return verifier.site_key if verifier is not None and verifier.enabled else ""

    def check_human(self) -> None:
        verifier = getattr(self, "human_verifier", None)
        if verifier is None or not verifier.enabled or not self.is_bound:
            return
        token = str(self.data.get("cf-turnstile-response", ""))
        if not verifier.verify(token, self.remote_ip):
            raise forms.ValidationError(self.HUMAN_CHECK_ERROR, code="human_check")


class ContactForm(HumanCheckMixin, forms.Form):
    SUBJECTS = [
        ("vehicule", "Une recherche de véhicule"),
        ("piece", "Une pièce détachée"),
        ("transport", "Le transport d'un véhicule"),
        ("acompte", "Les modalités d'un acompte"),
        ("autre", "Autre demande"),
    ]

    first_name = forms.CharField(label="Prénom", max_length=100)
    last_name = forms.CharField(label="Nom", max_length=100)
    phone = forms.CharField(label="Téléphone", max_length=30)
    email = forms.EmailField(label="E-mail", help_text="Pour recevoir l'accusé de réception.", required=False)
    subject = forms.ChoiceField(label="Votre demande concerne", choices=[("", "Choisir un sujet"), *SUBJECTS])
    message = forms.CharField(
        label="Votre message", max_length=3000, widget=forms.Textarea(attrs={"rows": 5})
    )
    consent = forms.BooleanField(label=CONSENT_TEXT)
    # Champ piège : invisible pour un visiteur, rempli par les robots.
    website = forms.CharField(
        required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"})
    )

    def __init__(self, *args, remote_ip: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_human_check(remote_ip)

    def clean(self):
        data = super().clean()
        if not self.errors:  # jeton à usage unique : vérifié seulement quand le reste est valide
            self.check_human()
        return data

    def clean_phone(self) -> str:
        try:
            return normalize_phone(self.cleaned_data["phone"])
        except ValueError as exc:
            raise forms.ValidationError("Indiquez un numéro de téléphone valide.") from exc

    def is_spam(self) -> bool:
        return bool(self.cleaned_data.get("website"))

    def subject_label(self) -> str:
        return dict(self.SUBJECTS).get(self.cleaned_data["subject"], "Demande")


class InquiryForm(HumanCheckMixin, forms.Form):
    """Formulaire `/demande/` : renseignement, devis, réservation, rappel (CRM-01, D-01)."""

    KINDS = [
        ("INFORMATION", "Un renseignement"),
        ("QUOTE_REQUEST", "Un devis"),
        ("RESERVATION_REQUEST", "Réserver ce véhicule"),
        ("CALLBACK", "Être rappelé"),
    ]

    kind = forms.ChoiceField(label="Vous souhaitez", choices=KINDS, widget=forms.RadioSelect)
    first_name = forms.CharField(label="Prénom", max_length=100)
    last_name = forms.CharField(label="Nom", max_length=100)
    phone = forms.CharField(label="Téléphone", max_length=30)
    email = forms.EmailField(label="E-mail", required=False, help_text="Pour recevoir l'accusé de réception.")
    message = forms.CharField(
        label="Votre message", max_length=3000, required=False, widget=forms.Textarea(attrs={"rows": 4})
    )
    consent = forms.BooleanField(label=CONSENT_TEXT)
    website = forms.CharField(
        required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"})
    )

    def __init__(self, *args, allow_reservation: bool = False, remote_ip: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_human_check(remote_ip)
        if not allow_reservation:
            self.fields["kind"].choices = [c for c in self.KINDS if c[0] != "RESERVATION_REQUEST"]

    clean_phone = ContactForm.clean_phone

    def clean(self):
        data = super().clean()
        if data.get("kind") != "CALLBACK" and not (data.get("message") or "").strip():
            self.add_error("message", "Précisez votre demande en quelques mots.")
        if not self.errors:
            self.check_human()
        return data

    def is_spam(self) -> bool:
        return bool(self.cleaned_data.get("website"))
