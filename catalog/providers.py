import json
import re
import ssl
import sys
import threading
import time
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

from .isbn import normalize_isbn
from .models import LibraryPreferences, LookupCache

MAX_RESPONSE = 1024 * 1024
OPEN_BOOKS = "https://openlibrary.org/api/books"
GOOGLE_BOOKS = "https://www.googleapis.com/books/v1/volumes"
_open_rate_lock = threading.Lock()
_next_open_request = 0.0


class ProviderUnavailable(Exception):
    pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@lru_cache(maxsize=1)
def _tls_context():
    context = ssl.create_default_context()
    # Python.org's macOS build can have an empty default CA directory.
    system_cas = Path("/etc/ssl/cert.pem")
    if sys.platform == "darwin" and system_cas.is_file():
        context.load_verify_locations(cafile=str(system_cas))
    return context


def _opener():
    return build_opener(NoRedirects(), HTTPSHandler(context=_tls_context()))


def _fetch(url, query, agent="KisiselKutuphane/1.0"):
    request = Request(f"{url}?{urlencode(query)}", headers={
        "Accept": "application/json", "User-Agent": agent,
    })
    try:
        with _opener().open(request, timeout=5) as response:
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise ProviderUnavailable
            return json.loads(body)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, RecursionError) as exc:
        raise ProviderUnavailable from exc


def _matching(isbn, identifiers):
    for value in identifiers:
        try:
            if isinstance(value, str) and normalize_isbn(value)[0] == isbn:
                return True
        except ValidationError:
            continue
    return False


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _year(value):
    if isinstance(value, str):
        match = re.search(r"\b([1-9][0-9]{3})\b", value)
        if match:
            return int(match[1])
    return None


def _pages(value):
    return value if type(value) is int and 0 < value <= 2_147_483_647 else None


def _list_of_names(values):
    return [name for value in (values or [])[:20]
            if (name := _text(value.get("name") if isinstance(value, dict) else value, 160))]


def open_library(isbn):
    global _next_open_request
    with _open_rate_lock:
        now = time.monotonic()
        if now < _next_open_request:
            raise ProviderUnavailable
        _next_open_request = now + 1.05
    agent = "KisiselKutuphane/1.0"
    if settings.OPEN_LIBRARY_CONTACT:
        agent += f" ({settings.OPEN_LIBRARY_CONTACT})"
    key = f"ISBN:{isbn}"
    payload = _fetch(OPEN_BOOKS, {"bibkeys": key, "format": "json", "jscmd": "data"}, agent)
    record = payload.get(key)
    if not record:
        return {}
    ids = record.get("identifiers", {})
    if not _matching(isbn, [*ids.get("isbn_10", []), *ids.get("isbn_13", [])]):
        return {}
    year = _year(record.get("publish_date"))
    authors = _list_of_names(record.get("authors"))
    publishers = _list_of_names(record.get("publishers"))
    result = {
        "title": _text(record.get("title"), 300),
        "subtitle": _text(record.get("subtitle"), 300),
        "authors": authors,
        "publisher": publishers[0] if publishers else "",
        "publication_year": year,
        "edition": _text(record.get("edition_name"), 80),
        "pages": _pages(record.get("number_of_pages")),
        "categories": _list_of_names(record.get("subjects"))[:8],
        "language": "",
    }
    cover = record.get("cover") or {}
    medium = cover.get("medium", "")
    cover_match = re.fullmatch(r"https?://covers\.openlibrary\.org/b/id/([0-9]{1,16})-M\.jpg", medium)
    if cover_match:
        result["cover_id"] = cover_match.group(1)
    return result if result["title"] else {}


def google_books(isbn):
    if not settings.GOOGLE_BOOKS_KEY:
        return {}
    payload = _fetch(GOOGLE_BOOKS, {
        "q": f"isbn:{isbn}", "printType": "books",
        "maxResults": 8, "key": settings.GOOGLE_BOOKS_KEY,
    })
    for item in payload.get("items", []):
        record = item.get("volumeInfo", {})
        ids = [value.get("identifier") for value in record.get("industryIdentifiers", [])
               if value.get("type") in {"ISBN_10", "ISBN_13"}]
        if not _matching(isbn, ids):
            continue
        date = _text(record.get("publishedDate"), 10)
        return {
            "title": _text(record.get("title"), 300),
            "subtitle": _text(record.get("subtitle"), 300),
            "authors": _list_of_names(record.get("authors")),
            "publisher": _text(record.get("publisher"), 160),
            "publication_year": _year(date),
            "publication_date": date if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date) else "",
            "pages": _pages(record.get("pageCount")),
            "description": _text(record.get("description"), 4000),
            "categories": _list_of_names(record.get("categories"))[:8],
            "language": _text(record.get("language"), 60),
        }
    return {}


def lookup(isbn):
    if not settings.EXTERNAL_ISBN_APPROVED:
        return {"status": "disabled"}
    preferences = LibraryPreferences.objects.filter(pk=1).first()
    if not preferences:
        return {"status": "disabled"}
    enabled = []
    if preferences.open_library:
        enabled.append(("Open Library", "open_library", open_library))
    if preferences.google_books and settings.GOOGLE_BOOKS_KEY:
        enabled.append(("Google Books", "google_books", google_books))
    if not enabled:
        return {"status": "disabled"}
    had_error = False
    now = timezone.now()
    for label, key, fetch in enabled:
        previous = (LookupCache.objects.filter(isbn13=isbn, provider=key, expires_at__gt=now).first()
                    if key == "open_library" else None)
        try:
            data = previous.payload if previous else fetch(isbn)
        except (ProviderUnavailable, TypeError, AttributeError, KeyError, ValueError):
            had_error = True
            continue
        if key == "open_library" and not previous:
            LookupCache.objects.update_or_create(isbn13=isbn, provider=key, defaults={
                "payload": data, "expires_at": now + (timedelta(days=7) if data else timedelta(hours=4)),
            })
        if data:
            return {"status": "found", "provider": label, "data": data, "preview_only": key == "google_books"}
    return {"status": "unavailable" if had_error else "missing"}


def open_library_cover(isbn, cover_id):
    if not settings.EXTERNAL_ISBN_APPROVED:
        return None
    if not LibraryPreferences.objects.filter(pk=1, open_library=True).exists():
        return None
    cached = LookupCache.objects.filter(isbn13=isbn, provider="open_library",
                                        expires_at__gt=timezone.now()).first()
    if not cached or cached.payload.get("cover_id") != cover_id:
        return None
    request = Request(f"https://covers.openlibrary.org/b/id/{cover_id}-M.jpg?default=false", headers={
        "Accept": "image/jpeg", "User-Agent": "KisiselKutuphane/1.0",
    })
    try:
        with _opener().open(request, timeout=5) as response:
            if response.headers.get_content_type() != "image/jpeg":
                return None
            data = response.read(MAX_RESPONSE + 1)
            return data if data.startswith(b"\xff\xd8\xff") and len(data) <= MAX_RESPONSE else None
    except (HTTPError, URLError, TimeoutError, OSError):
        return None
