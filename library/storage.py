from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateBookStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=settings.PRIVATE_BOOKS_ROOT)

    def url(self, name):
        raise ValueError("Book PDFs must be served through the authorized download view.")


private_book_storage = PrivateBookStorage()
