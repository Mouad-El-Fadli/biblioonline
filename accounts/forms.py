from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm
from django.contrib.auth.models import Group

from .models import Profile
from .permissions import LIBRARIAN_GROUP, READER_GROUP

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


class _BaseAccountCreationForm(BootstrapFormMixin, UserCreationForm):
    """Création d'un compte avec e-mail unique, profil et affectation à un groupe."""

    email = forms.EmailField(label="Adresse e-mail", required=True)
    group_name = READER_GROUP

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def clean_email(self):
        return _clean_unique_email(self)

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            group, _ = Group.objects.get_or_create(name=self.group_name)
            user.groups.add(group)
            Profile.objects.get_or_create(user=user)
        return user


class RegisterForm(_BaseAccountCreationForm):
    """Inscription : crée un utilisateur et l'ajoute au groupe Lecteur."""

    group_name = READER_GROUP


class LibrarianCreateForm(_BaseAccountCreationForm):
    """Création d'un compte Bibliothécaire (sans accès superutilisateur)."""

    group_name = LIBRARIAN_GROUP

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True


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
    """Modification d'un adhérent par l'administrateur."""

    email = forms.EmailField(label="Adresse e-mail", required=True)

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "is_active")
        labels = {"is_active": "Compte actif"}

    def clean_email(self):
        return _clean_unique_email(self)


class LibrarianUpdateForm(ReaderUpdateForm):
    """Modification d'un compte bibliothécaire par un administrateur."""

    def __init__(self, *args, current_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_user = current_user
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True

    def clean_is_active(self):
        is_active = self.cleaned_data["is_active"]
        if self.current_user and self.instance.pk == self.current_user.pk and not is_active:
            raise forms.ValidationError("Vous ne pouvez pas désactiver votre propre compte.")
        return is_active


class AdminUserRoleForm(BootstrapFormMixin, forms.Form):
    ROLE_CHOICES = [
        ("visitor", "Visiteur"),
        ("librarian", "Bibliothécaire"),
        ("admin", "Administrateur"),
    ]

    role = forms.ChoiceField(label="Rôle", choices=ROLE_CHOICES)
