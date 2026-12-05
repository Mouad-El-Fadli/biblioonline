from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm
from django.contrib.auth.models import Group

from .models import Profile
from .permissions import READER_GROUP

User = get_user_model()


class BootstrapFormMixin:
    """Ajoute automatiquement les classes CSS Bootstrap à tous les champs."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                css = "form-select"
            else:
                css = "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css}".strip()


class LoginForm(BootstrapFormMixin, AuthenticationForm):
    pass


class BootstrapPasswordChangeForm(BootstrapFormMixin, PasswordChangeForm):
    pass


class RegisterForm(BootstrapFormMixin, UserCreationForm):
    """Inscription : crée un utilisateur et l'ajoute au groupe Lecteur."""

    email = forms.EmailField(label="Adresse e-mail", required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte existe déjà avec cette adresse e-mail.")
        return email

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            reader_group, _ = Group.objects.get_or_create(name=READER_GROUP)
            user.groups.add(reader_group)
            Profile.objects.get_or_create(user=user)
        return user


def _clean_unique_email(form):
    email = form.cleaned_data["email"].strip().lower()
    qs = User.objects.filter(email__iexact=email)
    if form.instance.pk:
        qs = qs.exclude(pk=form.instance.pk)
    if qs.exists():
        raise forms.ValidationError("Un compte existe déjà avec cette adresse e-mail.")
    return email


class UserUpdateForm(BootstrapFormMixin, forms.ModelForm):
    email = forms.EmailField(label="Adresse e-mail", required=True)

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")

    def clean_email(self):
        return _clean_unique_email(self)


class ProfileForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Profile
        fields = ("phone", "address")


class ReaderUpdateForm(BootstrapFormMixin, forms.ModelForm):
    """Modification d'un adhérent par le bibliothécaire."""

    email = forms.EmailField(label="Adresse e-mail", required=True)

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "is_active")
        labels = {"is_active": "Compte actif"}

    def clean_email(self):
        return _clean_unique_email(self)
