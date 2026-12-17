from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.forms import BootstrapFormMixin
from accounts.permissions import READER_GROUP

from .isbn import is_valid_isbn, normalize_isbn
from .models import Author, Book, Category
from .services.book_importer import get_or_create_author, get_or_create_category

User = get_user_model()


class AuthorForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Author
        fields = ("first_name", "last_name", "biography")
        widgets = {"biography": forms.Textarea(attrs={"rows": 4})}

    def clean_first_name(self):
        return " ".join((self.cleaned_data.get("first_name") or "").split())

    def clean_last_name(self):
        return " ".join((self.cleaned_data.get("last_name") or "").split())

    def clean(self):
        cleaned = super().clean()
        first_name = cleaned.get("first_name", "")
        last_name = cleaned.get("last_name", "")
        if last_name:
            qs = Author.objects.filter(first_name__iexact=first_name, last_name__iexact=last_name)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("Cet auteur existe déjà.")
        return cleaned


class CategoryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ("name", "description")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def clean_name(self):
        name = " ".join((self.cleaned_data.get("name") or "").split())
        qs = Category.objects.filter(name__iexact=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Cette catégorie existe déjà.")
        return name


class BookForm(BootstrapFormMixin, forms.ModelForm):
    """Ajout / modification d'un livre. La quantité disponible est calculée automatiquement."""

    author_names = forms.CharField(
        label="Auteur(s)",
        required=False,
        max_length=500,
        help_text="Saisissez un ou plusieurs noms, séparés par des virgules. Les nouveaux auteurs seront créés.",
    )
    category_name = forms.CharField(
        label="Catégorie",
        required=False,
        max_length=100,
        help_text="Une nouvelle catégorie sera créée si elle n'existe pas déjà.",
    )

    class Meta:
        model = Book
        fields = (
            "title", "isbn", "publication_date", "publisher", "resource_type",
            "quantity", "description", "cover", "cover_url", "preview_link", "pdf_file",
        )
        widgets = {
            "publication_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "description": forms.Textarea(attrs={"rows": 4}),
            "pdf_file": forms.FileInput,
        }
        help_texts = {
            "pdf_file": "PDF uniquement, 20 Mo maximum. Les visiteurs pourront l'ouvrir après approbation."
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(
            [
                "title",
                "author_names",
                "category_name",
                "isbn",
                "publication_date",
                "publisher",
                "resource_type",
                "quantity",
                "description",
                "cover",
                "cover_url",
                "preview_link",
                "pdf_file",
            ]
        )
        if self.instance.pk:
            self.initial.setdefault("author_names", self.instance.author_names)
            self.initial.setdefault(
                "category_name",
                self.instance.category.name if self.instance.category else "",
            )

    def clean_author_names(self):
        names = [name.strip() for name in self.cleaned_data["author_names"].split(",")]
        normalized_names = []
        seen = set()
        for name in names:
            name = " ".join(name.split())
            if name and name.casefold() not in seen:
                normalized_names.append(name)
                seen.add(name.casefold())
        return ", ".join(normalized_names)

    def clean_category_name(self):
        return " ".join(self.cleaned_data["category_name"].split())

    def clean_isbn(self):
        return normalize_isbn(self.cleaned_data.get("isbn")) or None

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity < 1:
            raise forms.ValidationError("La quantité doit être d'au moins 1.")
        if self.instance.pk:
            borrowed = self.instance.loans.active().filter(stock_released=False).count()
            if quantity < borrowed:
                raise forms.ValidationError(
                    f"{borrowed} exemplaire(s) sont actuellement empruntés : la quantité ne peut pas être inférieure."
                )
        return quantity

    def _save_m2m(self):
        super()._save_m2m()
        self.instance.category = get_or_create_category(self.cleaned_data["category_name"])
        self.instance.save(update_fields=["category"])

        authors = [
            get_or_create_author(name)
            for name in self.cleaned_data["author_names"].split(",")
            if name.strip()
        ]
        self.instance.authors.set(authors)

    def _post_clean(self):
        # Recalcule available_quantity avant Book.clean() pour permettre la baisse de quantité.
        if not self.errors:
            borrowed = self.instance.loans.active().filter(stock_released=False).count() if self.instance.pk else 0
            quantity = self.cleaned_data.get("quantity")
            if quantity is not None and quantity >= borrowed:
                self.instance.available_quantity = quantity - borrowed
        super()._post_clean()

    def save(self, commit=True):
        book = super().save(commit=False)
        if not commit:
            borrowed = book.loans.active().filter(stock_released=False).count() if book.pk else 0
            book.available_quantity = book.quantity - borrowed
            return book
        with transaction.atomic():
            if book.pk:
                locked = Book.objects.select_for_update().get(pk=book.pk)
                borrowed = locked.loans.active().filter(stock_released=False).count()
                if book.quantity < borrowed:
                    raise ValidationError(
                        f"{borrowed} exemplaire(s) sont actuellement empruntés : la quantité ne peut pas être inférieure."
                    )
            else:
                borrowed = 0
            book.available_quantity = book.quantity - borrowed
            book.save()
            self._save_m2m()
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
        self.fields["book"].queryset = Book.objects.filter(
            review_status=Book.ReviewStatus.APPROVED,
            available_quantity__gt=0,
        ).order_by("title")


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
