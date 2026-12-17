"""Import de livres : normalisation des données API, détection des doublons, enregistrement."""
import re
from datetime import date

import requests
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.utils.text import slugify

from ..isbn import is_valid_isbn, normalize_isbn
from ..models import Author, Book, Category
from .exceptions import BookAPIError, DuplicateBookError, ImportValidationError
from .google_books import search_google_books
from .open_library import search_open_library

IMAGE_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}
MAX_COVER_SIZE = 3 * 1024 * 1024  # 3 Mo


# ---------------------------------------------------------------- normalisation

def clean_text(value):
    return " ".join(str(value or "").split())


def parse_publication_date(value):
    """'2019', '2019-05' ou '2019-05-12' -> date. Retourne None si illisible."""
    if not value:
        return None
    text = str(value).strip()
    match = re.match(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$", text)
    if match:
        year, month, day = (int(part) if part else 1 for part in match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            return date(year, 1, 1) if 1 <= year <= 9999 else None
    year_match = re.search(r"\b(1\d{3}|20\d{2})\b", text)
    return date(int(year_match.group(1)), 1, 1) if year_match else None


def pick_isbn(candidates):
    """Choisit le premier ISBN valide (ISBN-13 de préférence)."""
    valid = [normalize_isbn(c) for c in candidates or [] if is_valid_isbn(c)]
    for isbn in valid:
        if len(isbn) == 13:
            return isbn
    return valid[0] if valid else ""




def improve_cover_url(url):
    """Demande la version grande de la couverture."""
    url = (url or "").replace("http://", "https://")
    url = url.replace("&edge=curl", "").replace("zoom=1", "zoom=0")  # Google Books
    return url.replace("-M.jpg", "-L.jpg").replace("-S.jpg", "-L.jpg")  # Open Library





def normalize_result(raw):
    """Transforme un résultat brut d'API en dictionnaire homogène (ou None si inutilisable)."""
    title = clean_text(raw.get("title"))
    if not title:
        return None
    authors = []
    for name in raw.get("authors") or []:
        name = clean_text(name)
        if name and name not in authors:
            authors.append(name)
    published = parse_publication_date(raw.get("published"))
    # cover_url = (raw.get("cover_url") or "").replace("http://", "https://")
    cover_url = improve_cover_url(raw.get("cover_url"))
    return {
        "title": title[:255],
        "authors": authors,
        "description": str(raw.get("description") or "").strip(),
        "isbn": pick_isbn(raw.get("isbns")),
        "publication_date": published.isoformat() if published else "",
        "publisher": clean_text(raw.get("publisher"))[:200],
        "categories": [clean_text(c) for c in raw.get("categories") or [] if clean_text(c)],
        "cover_url": cover_url,
        "preview_link": (raw.get("preview_link") or "").replace("http://", "https://"),
        "source": raw.get("source", ""),
    }


def search_books(query, search_type="keyword", source="google"):
    """Cherche des livres sur Internet. Retourne (résultats, messages d'information).

    Si Google Books échoue ou ne trouve rien, Open Library prend le relais.
    Rien n'est enregistré en base pendant la recherche.
    """
    query = query.strip()
    if not query:
        raise BookAPIError("Saisissez un terme de recherche.")
    if search_type == "isbn" and not is_valid_isbn(query):
        raise BookAPIError("ISBN invalide : vérifiez le numéro saisi.")

    notes = []
    if source == "openlibrary":
        raw_results = search_open_library(query, search_type)
    else:
        try:
            raw_results = search_google_books(query, search_type)
            if not raw_results:
                notes.append("Aucun résultat sur Google Books : voici ceux d'Open Library.")
                raw_results = search_open_library(query, search_type)
        except BookAPIError as error:
            notes.append(f"Google Books indisponible ({error}) : voici les résultats d'Open Library.")
            raw_results = search_open_library(query, search_type)

    results = [r for r in (normalize_result(raw) for raw in raw_results) if r]
    return results, notes


# ---------------------------------------------------------------- doublons

def split_author_name(full_name):
    parts = clean_text(full_name).split()
    if len(parts) <= 1:
        return "", (parts[0] if parts else "")[:100]
    return " ".join(parts[:-1])[:100], parts[-1][:100]


def find_duplicate(title, isbn, author_names):
    """Doublon = même ISBN, ou (sans ISBN) même titre + même auteur."""
    if isbn:
        return Book.objects.filter(isbn=isbn).first()
    same_title = Book.objects.filter(title__iexact=title)
    if not author_names:
        return same_title.filter(authors__isnull=True).first()
    for name in author_names:
        first_name, last_name = split_author_name(name)
        match = same_title.filter(
            authors__first_name__iexact=first_name,
            authors__last_name__iexact=last_name,
        ).first()
        if match:
            return match
    return None


def get_or_create_author(full_name):
    first_name, last_name = split_author_name(full_name)
    author = Author.objects.filter(first_name__iexact=first_name, last_name__iexact=last_name).first()
    return author or Author.objects.create(first_name=first_name, last_name=last_name)


def get_or_create_category(name):
    name = clean_text(name)[:100]
    if not name:
        return None
    return Category.objects.filter(name__iexact=name).first() or Category.objects.create(name=name)


# ---------------------------------------------------------------- enregistrement

def download_cover(url, title):
    """Télécharge la couverture pour la garder en local. Retourne (nom, contenu) ou None."""
    if not url or not str(url).startswith(("http://", "https://")):
        return None
    try:
        response = requests.get(url, timeout=10, headers={"User-Agent": "BIBLIO-student-project"})
    except requests.RequestException:
        return None
    content_type = response.headers.get("Content-Type", "").split(";")[0].strip()
    if (
        response.status_code != 200
        or content_type not in IMAGE_EXTENSIONS
        or not (500 < len(response.content) <= MAX_COVER_SIZE)
    ):
        return None
    name = f"{slugify(title)[:50] or 'couverture'}{IMAGE_EXTENSIONS[content_type]}"
    return name, ContentFile(response.content)


def import_book(
    data,
    *,
    submitted_by=None,
    review_status=Book.ReviewStatus.APPROVED,
    reviewed_by=None,
    reviewed_at=None,
):
    """Enregistre un livre confirmé par le bibliothécaire.

    `data` contient : title, authors (liste de noms), description, isbn, publication_date,
    publisher, category (nom), cover_url, preview_link, resource_type, quantity.
    Review metadata is supplied by the view so submissions have the right visibility from creation.
    """
    title = clean_text(data.get("title"))
    if not title:
        raise ImportValidationError("Le titre est obligatoire.")
    isbn = normalize_isbn(data.get("isbn"))
    if isbn and not is_valid_isbn(isbn):
        raise ImportValidationError("ISBN invalide.")
    author_names = [clean_text(n) for n in data.get("authors") or [] if clean_text(n)]

    duplicate = find_duplicate(title, isbn, author_names)
    if duplicate:
        raise DuplicateBookError(duplicate)

    raw_quantity = data.get("quantity", 1)
    if raw_quantity is None or raw_quantity == "":
        quantity = 1
    else:
        try:
            quantity = int(raw_quantity)
        except (TypeError, ValueError):
            raise ImportValidationError("La quantité doit être un entier positif.")
    if quantity < 1:
        raise ImportValidationError("La quantité doit être d'au moins 1.")

    resource_type = data.get("resource_type") or Book.ResourceType.PHYSICAL
    if resource_type not in Book.ResourceType.values:
        raise ImportValidationError("Type de ressource invalide.")

    try:
        with transaction.atomic():
            book = Book.objects.create(
                title=title[:255],
                description=data.get("description", ""),
                isbn=isbn or None,
                publication_date=data.get("publication_date"),
                publisher=clean_text(data.get("publisher"))[:200],
                resource_type=resource_type,
                category=get_or_create_category(data.get("category")),
                cover_url=data.get("cover_url", ""),
                preview_link=data.get("preview_link", ""),
                quantity=quantity,
                available_quantity=quantity,
                submitted_by=submitted_by,
                review_status=review_status,
                reviewed_by=reviewed_by,
                reviewed_at=reviewed_at,
            )
            book.authors.set([get_or_create_author(name) for name in author_names])
    except IntegrityError:
        existing = find_duplicate(title, isbn, author_names)
        if existing:
            raise DuplicateBookError(existing)
        raise

    # La couverture est copiée en local : le catalogue reste complet si l'API est indisponible.
    cover = download_cover(book.cover_url, title)
    if cover:
        book.cover.save(cover[0], cover[1], save=True)
    return book
