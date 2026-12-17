"""Règles métier des emprunts (toutes les validations sont faites côté serveur)."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from ..models import Book, Loan

DEFAULT_LOAN_DAYS = 14


class LoanError(Exception):
    """Opération d'emprunt ou de retour refusée (message affichable à l'utilisateur)."""


@transaction.atomic
def borrow_book(user, book, days=DEFAULT_LOAN_DAYS):
    """Enregistre un emprunt et décrémente le stock, de façon atomique.

    select_for_update() verrouille la ligne du livre : deux emprunts simultanés
    du dernier exemplaire ne peuvent pas réussir tous les deux.
    """
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        raise LoanError("Cet adhérent ne peut pas emprunter de livre.")
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 60:
        raise LoanError("La durée du prêt doit être comprise entre 1 et 60 jours.")
    try:
        book = Book.objects.select_for_update().get(pk=book.pk)
    except Book.DoesNotExist:
        raise LoanError("Livre introuvable.")
    if book.review_status != Book.ReviewStatus.APPROVED:
        raise LoanError("Ce livre n'a pas encore été approuvé.")
    if book.available_quantity <= 0:
        raise LoanError("Ce livre n'est pas disponible.")
    if Loan.objects.active().filter(user=user, book=book).exists():
        raise LoanError("Cet adhérent a déjà emprunté ce livre.")

    today = timezone.localdate()
    loan = Loan.objects.create(
        user=user, book=book, borrow_date=today,
        due_date=today + timedelta(days=days), status=Loan.Status.ONGOING,
    )
    book.available_quantity -= 1
    book.save(update_fields=["available_quantity"])
    return loan


@transaction.atomic
def return_loan(loan_id):
    """Enregistre le retour d'un livre et remet l'exemplaire en stock."""
    try:
        loan = Loan.objects.select_for_update().get(pk=loan_id)
    except Loan.DoesNotExist:
        raise LoanError("Emprunt introuvable.")
    if loan.return_date is not None:
        raise LoanError("Ce livre a déjà été retourné.")

    loan.return_date = timezone.localdate()
    loan.status = Loan.Status.RETURNED
    loan.save(update_fields=["return_date", "status"])

    book = Book.objects.select_for_update().get(pk=loan.book_id)
    book.available_quantity = min(book.available_quantity + 1, book.quantity)
    book.save(update_fields=["available_quantity"])
    return loan


def refresh_overdue_statuses():
    """Passe en "En retard" les prêts dont l'échéance est dépassée. Retourne leur nombre."""
    return Loan.objects.overdue().filter(status=Loan.Status.ONGOING).update(status=Loan.Status.LATE)
