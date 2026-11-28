"""Appels à l'API Google Books (source principale)."""
import requests
from django.conf import settings

from .exceptions import BookAPIError

API_URL = "https://www.googleapis.com/books/v1/volumes"
TIMEOUT = 10  # secondes
PREFIXES = {"title": "intitle:", "author": "inauthor:", "isbn": "isbn:"}


def search_google_books(query, search_type="keyword", max_results=12):
    """Retourne une liste de dictionnaires bruts (un par livre trouvé)."""
    params = {
        "q": PREFIXES.get(search_type, "") + query,
        "maxResults": max_results,
        "printType": "books",
    }
    if settings.GOOGLE_BOOKS_API_KEY:
        params["key"] = settings.GOOGLE_BOOKS_API_KEY

    try:
        response = requests.get(API_URL, params=params, timeout=TIMEOUT)
    except requests.Timeout:
        raise BookAPIError("Google Books ne répond pas (délai dépassé).")
    except requests.RequestException:
        raise BookAPIError("Impossible de contacter Google Books (problème réseau).")

    if response.status_code == 429:
        raise BookAPIError("Limite de requêtes Google Books atteinte, réessayez plus tard.")
    if response.status_code != 200:
        raise BookAPIError(f"Erreur Google Books (code {response.status_code}).")
    try:
        data = response.json()
    except ValueError:
        raise BookAPIError("Réponse invalide de Google Books.")

    return [extract_volume(item) for item in data.get("items", [])]


def extract_volume(item):
    """Extrait les informations utiles d'un résultat Google Books."""
    info = item.get("volumeInfo", {})
    identifiers = info.get("industryIdentifiers", [])
    # ISBN-13 en premier, puis ISBN-10
    isbns = [i["identifier"] for i in identifiers if i.get("type") == "ISBN_13"]
    isbns += [i["identifier"] for i in identifiers if i.get("type") == "ISBN_10"]
    images = info.get("imageLinks", {})
    return {
        "title": info.get("title", ""),
        "authors": info.get("authors", []),
        "description": info.get("description", ""),
        "isbns": isbns,
        "published": info.get("publishedDate", ""),
        "publisher": info.get("publisher", ""),
        "categories": info.get("categories", []),
        "cover_url": images.get("thumbnail") or images.get("smallThumbnail", ""),
        "preview_link": info.get("previewLink") or info.get("infoLink", ""),
        "source": "Google Books",
    }
