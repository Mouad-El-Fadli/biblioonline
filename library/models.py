from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.templatetags.static import static
from django.utils import timezone

from .isbn import normalize_isbn, validate_isbn
from .storage import private_book_storage
from .validators import validate_book_pdf


class Author(models.Model):
    first_name = models.CharField("Prénom", max_length=100, blank=True)
    last_name = models.CharField("Nom", max_length=100)
    biography = models.TextField("Biographie", blank=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        constraints = [
            models.UniqueConstraint(fields=["first_name", "last_name"], name="unique_author_name"),
        ]

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def __str__(self):
        return self.full_name


class Category(models.Model):
    name = models.CharField("Nom", max_length=100, unique=True)
    description = models.TextField("Description", blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "catégorie"
        verbose_name_plural = "catégories"

    def __str__(self):
        return self.name


class Book(models.Model):
    class ResourceType(models.TextChoices):
        PHYSICAL = "physical", "Livre physique"
        DIGITAL = "digital", "Ressource numérique"

    class ReviewStatus(models.TextChoices):
        PENDING = "pending", "En attente"
        APPROVED = "approved", "Approuvé"
        REJECTED = "rejected", "Refusé"

    title = models.CharField("Titre", max_length=255)
    description = models.TextField("Description", blank=True)
    isbn = models.CharField("ISBN", max_length=17, unique=True, null=True, blank=True, validators=[validate_isbn])
    publication_date = models.DateField("Date de publication", null=True, blank=True)
    publisher = models.CharField("Éditeur", max_length=200, blank=True)
    resource_type = models.CharField(
        "Type de ressource", max_length=10, choices=ResourceType.choices, default=ResourceType.PHYSICAL
    )
    cover = models.ImageField("Couverture", upload_to="covers/", blank=True)
    cover_url = models.URLField("URL de la couverture", max_length=500, blank=True)
    pdf_file = models.FileField(
        "Fichier PDF",
        upload_to="book_pdfs/",
        storage=private_book_storage,
        blank=True,
        validators=[validate_book_pdf],
    )
    quantity = models.PositiveIntegerField("Quantité totale", default=1)
    available_quantity = models.PositiveIntegerField("Quantité disponible", default=1)
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="books", verbose_name="Catégorie"
    )
    authors = models.ManyToManyField(Author, blank=True, related_name="books", verbose_name="Auteurs")
    preview_link = models.URLField("Lien d'aperçu", max_length=500, blank=True)
    review_status = models.CharField(
        "Statut de validation",
        max_length=10,
        choices=ReviewStatus.choices,
        default=ReviewStatus.APPROVED,
        db_index=True,
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_books",
        verbose_name="Soumis par",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_books",
        verbose_name="Validé par",
    )
    reviewed_at = models.DateTimeField("Date de validation", null=True, blank=True)
    rejection_reason = models.TextField("Motif du refus", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["title"]
        indexes = [
            models.Index(fields=["title"], name="book_title_idx"),
            models.Index(fields=["available_quantity"], name="book_available_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(available_quantity__lte=F("quantity")), name="available_lte_quantity"
            ),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        if self.available_quantity > self.quantity:
            raise ValidationError("La quantité disponible ne peut pas dépasser la quantité totale.")

    def save(self, *args, **kwargs):
        self.isbn = normalize_isbn(self.isbn) or None  # '' -> None (évite les doublons de chaîne vide)
        super().save(*args, **kwargs)

    @property
    def is_available(self):
        return self.available_quantity > 0

    @property
    def author_names(self):
        return ", ".join(author.full_name for author in self.authors.all())

    @property
    def cover_src(self):
        """Image locale si elle existe, sinon l'URL externe, sinon une image par défaut."""
        if self.cover:
            return self.cover.url
        return self.cover_url or static("images/cover-placeholder.svg")


class LoanQuerySet(models.QuerySet):
    def active(self):
        """Prêts non retournés."""
        return self.filter(return_date__isnull=True)

    def overdue(self):
        """Prêts en retard : échéance dépassée et livre non retourné."""
        return self.active().filter(due_date__lt=timezone.localdate())


class Loan(models.Model):
    class Status(models.TextChoices):
        ONGOING = "ongoing", "En cours"
        RETURNED = "returned", "Retourné"
        LATE = "late", "En retard"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="loans", verbose_name="Lecteur"
    )
    book = models.ForeignKey(Book, on_delete=models.PROTECT, related_name="loans", verbose_name="Livre")
    borrow_date = models.DateField("Date d'emprunt", default=timezone.localdate)
    due_date = models.DateField("Date d'échéance")
    return_date = models.DateField("Date de retour", null=True, blank=True)
    status = models.CharField("Statut", max_length=10, choices=Status.choices, default=Status.ONGOING)
    stock_released = models.BooleanField("Exemplaire remis en stock", default=False)

    objects = LoanQuerySet.as_manager()

    class Meta:
        ordering = ["-borrow_date", "-id"]
        verbose_name = "emprunt"
        indexes = [
            models.Index(fields=["status"], name="loan_status_idx"),
            models.Index(fields=["due_date"], name="loan_due_date_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(due_date__gte=F("borrow_date")), name="due_after_borrow"),
            # Un lecteur ne peut pas avoir deux prêts actifs du même livre
            models.UniqueConstraint(
                fields=["user", "book"],
                condition=Q(return_date__isnull=True),
                name="one_active_loan_per_user_and_book",
            ),
        ]

    def __str__(self):
        return f"{self.book} → {self.user}"

    def clean(self):
        if self.due_date and self.borrow_date and self.due_date < self.borrow_date:
            raise ValidationError("L'échéance ne peut pas précéder la date d'emprunt.")
        if self.return_date and self.borrow_date and self.return_date < self.borrow_date:
            raise ValidationError("La date de retour ne peut pas précéder la date d'emprunt.")

    @property
    def current_status(self):
        """Statut calculé en temps réel (toujours exact, même si la base n'a pas été mise à jour)."""
        if self.return_date:
            return self.Status.RETURNED
        if self.due_date < timezone.localdate():
            return self.Status.LATE
        return self.Status.ONGOING

    @property
    def status_label(self):
        return self.current_status.label

    @property
    def badge_class(self):
        return {
            self.Status.RETURNED: "badge-returned",
            self.Status.LATE: "badge-late",
            self.Status.ONGOING: "badge-ongoing",
        }[self.current_status]

    @property
    def days_late(self):
        if self.current_status == self.Status.LATE:
            return (timezone.localdate() - self.due_date).days
        return 0
