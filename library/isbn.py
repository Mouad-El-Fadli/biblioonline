"""Outils pour les numéros ISBN (nettoyage et vérification de la clé de contrôle)."""
import re

from django.core.exceptions import ValidationError


def normalize_isbn(value):
    """Supprime espaces et tirets : '978-2-07-036002-4' -> '9782070360024'."""
    if not value:
        return ""
    return re.sub(r"[\s-]", "", str(value)).upper()


def is_valid_isbn(value):
    isbn = normalize_isbn(value)
    if len(isbn) == 10 and re.fullmatch(r"\d{9}[\dX]", isbn):
        total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(isbn))
        return total % 11 == 0
    if len(isbn) == 13 and isbn.isdigit():
        total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(isbn))
        return total % 10 == 0
    return False


def validate_isbn(value):
    if value and not is_valid_isbn(value):
        raise ValidationError("ISBN invalide (10 ou 13 chiffres avec clé de contrôle correcte).")
