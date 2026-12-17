from pathlib import Path

from django.core.exceptions import ValidationError

MAX_BOOK_PDF_SIZE = 20 * 1024 * 1024


def validate_book_pdf(upload):
    if Path(upload.name).suffix.lower() != ".pdf":
        raise ValidationError("Le fichier doit être au format PDF.")
    if upload.size > MAX_BOOK_PDF_SIZE:
        raise ValidationError("Le fichier PDF ne doit pas dépasser 20 Mo.")

    position = upload.tell()
    upload.seek(0)
    signature = upload.read(5)
    upload.seek(position)
    if signature != b"%PDF-":
        raise ValidationError("Le fichier sélectionné n'est pas un PDF valide.")
