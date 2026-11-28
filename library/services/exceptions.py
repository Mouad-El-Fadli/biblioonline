class BookAPIError(Exception):
    """Erreur lors de l'appel à une API externe (réseau, quota, réponse invalide...)."""


class ImportValidationError(Exception):
    """Les données à importer sont invalides."""


class DuplicateBookError(Exception):
    """Le livre existe déjà dans le catalogue."""

    def __init__(self, book):
        self.book = book
        super().__init__(f"Le livre « {book.title} » existe déjà dans le catalogue.")
