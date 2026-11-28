from django import forms
from django.contrib.auth import get_user_model

from accounts.forms import BootstrapFormMixin
from accounts.permissions import READER_GROUP

from .isbn import is_valid_isbn, normalize_isbn
from .models import Author, Book, Category

User = get_user_model()


class AuthorForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Author
        fields = ("first_name", "last_name", "biography")
        widgets = {"biography": forms.Textarea(attrs={"rows": 4})}


class CategoryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ("name", "description")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class BookForm(BootstrapFormMixin, forms.ModelForm):
    """Ajout / modification d'un livre. La quantité disponible est calculée automatiquement."""

    class Meta:
        model = Book
        fields = (
            "title", "authors", "category", "isbn", "publication_date", "publisher",
            "resource_type", "quantity", "description", "cover", "cover_url", "preview_link",
        )
        widgets = {
            "publication_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "description": forms.Textarea(attrs={"rows": 4}),
            "authors": forms.SelectMultiple(attrs={"size": 6}),
        }
        help_texts = {"authors": "Maintenez Ctrl (ou Cmd) pour en sélectionner plusieurs."}

    def clean_isbn(self):
        return normalize_isbn(self.cleaned_data.get("isbn")) or None

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity < 1:
            raise forms.ValidationError("La quantité doit être d'au moins 1.")
        if self.instance.pk:
            borrowed = self.instance.loans.active().count()
            if quantity < borrowed:
                raise forms.ValidationError(
                    f"{borrowed} exemplaire(s) sont actuellement empruntés : la quantité ne peut pas être inférieure."
                )
        return quantity

    def save(self, commit=True):
        book = super().save(commit=False)
        borrowed = book.loans.active().count() if book.pk else 0
        book.available_quantity = book.quantity - borrowed
        if commit:
            book.save()
            self.save_m2m()
        return book


class ReaderChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, user):
        return f"{user.get_full_name() or user.username} ({user.username})"


class LoanForm(BootstrapFormMixin, forms.Form):
    reader = ReaderChoiceField(queryset=User.objects.none(), label="Adhérent")
    book = forms.ModelChoiceField(queryset=Book.objects.none(), label="Livre disponible")
    days = forms.IntegerField(label="Durée du prêt (jours)", min_value=1, max_value=60, initial=14)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reader"].queryset = User.objects.filter(
            groups__name=READER_GROUP, is_active=True
        ).order_by("last_name", "username")
        self.fields["book"].queryset = Book.objects.filter(available_quantity__gt=0).order_by("title")


class ImportSearchForm(BootstrapFormMixin, forms.Form):
    SOURCES = [("google", "Google Books"), ("openlibrary", "Open Library")]
    TYPES = [("keyword", "Mot-clé"), ("title", "Titre"), ("author", "Auteur"), ("isbn", "ISBN")]

    query = forms.CharField(label="Recherche", max_length=200)
    search_type = forms.ChoiceField(label="Rechercher par", choices=TYPES, initial="keyword")
    source = forms.ChoiceField(label="Source", choices=SOURCES, initial="google")


class ImportBookForm(BootstrapFormMixin, forms.Form):
    """Formulaire de confirmation : le bibliothécaire peut corriger avant l'import."""

    title = forms.CharField(label="Titre", max_length=255)
    authors = forms.CharField(label="Auteurs", required=False, help_text="Séparés par des virgules.")
    description = forms.CharField(label="Description", required=False, widget=forms.Textarea(attrs={"rows": 4}))
    isbn = forms.CharField(label="ISBN", required=False, max_length=17)
    publication_date = forms.DateField(
        label="Date de publication", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    publisher = forms.CharField(label="Éditeur", required=False, max_length=200)
    category = forms.CharField(label="Catégorie", required=False, max_length=100)
    cover_url = forms.URLField(label="URL de la couverture", required=False, max_length=500)
    preview_link = forms.URLField(label="Lien d'aperçu", required=False, max_length=500)
    resource_type = forms.ChoiceField(label="Type de ressource", choices=Book.ResourceType.choices)
    quantity = forms.IntegerField(label="Quantité", min_value=1, initial=1)

    def clean_isbn(self):
        isbn = normalize_isbn(self.cleaned_data.get("isbn"))
        if isbn and not is_valid_isbn(isbn):
            raise forms.ValidationError("ISBN invalide.")
        return isbn

    def clean_authors(self):
        names = [" ".join(n.split()) for n in self.cleaned_data.get("authors", "").split(",")]
        return [n for n in names if n]
