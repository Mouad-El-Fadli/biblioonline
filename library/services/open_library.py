"""Appels à l'API Open Library (source secondaire)."""
import requests

from .exceptions import BookAPIError

API_URL = "https://openlibrary.org/search.json"
TIMEOUT = 10
FIELDS = "key,title,author_name,isbn,first_publish_year,publisher,cover_i,subject"
PARAM_NAMES = {"title": "title", "author": "author", "isbn": "isbn", "keyword": "q"}


def search_open_library(query, search_type="keyword", max_results=12):
    params = {PARAM_NAMES.get(search_type, "q"): query, "limit": max_results, "fields": FIELDS}
    try:
        response = requests.get(
            API_URL, params=params, timeout=TIMEOUT, headers={"User-Agent": "BIBLIO-student-project"}
        )
    except requests.Timeout:
        raise BookAPIError("Open Library ne répond pas (délai dépassé).")
    except requests.RequestException:
        raise BookAPIError("Impossible de contacter Open Library (problème réseau).")

    if response.status_code == 429:
        raise BookAPIError("Limite de requêtes Open Library atteinte, réessayez plus tard.")
    if response.status_code != 200:
        raise BookAPIError(f"Erreur Open Library (code {response.status_code}).")
    try:
        data = response.json()
    except ValueError:
        raise BookAPIError("Réponse invalide d'Open Library.")

    return [extract_doc(doc) for doc in data.get("docs", [])]


def extract_doc(doc):
    cover_id = doc.get("cover_i")
    publishers = doc.get("publisher") or [""]
    return {
        "title": doc.get("title", ""),
        "authors": doc.get("author_name", []),
        "description": "",  # la recherche Open Library ne fournit pas de description
        "isbns": doc.get("isbn", [])[:20],
        "published": str(doc.get("first_publish_year", "") or ""),
        "publisher": publishers[0],
        "categories": doc.get("subject", [])[:1],
        "cover_url": f"https://covers.openlibrary.org/b/id/{cover_id}-M.jpg" if cover_id else "",
        "preview_link": f"https://openlibrary.org{doc['key']}" if doc.get("key") else "",
        "source": "Open Library",
    }
