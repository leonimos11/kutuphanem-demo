"""Adapt browser-local HTTP and persistence to the original Django application."""

import contextlib
import importlib
import io
import json
import mimetypes
import os
import secrets
import sqlite3
import sys
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
HOME = Path("/library-data")
STATE = Path("/persist/library.zip")
COOKIES = HOME / "browser-cookies.json"


def state_files():
    for path in HOME.rglob("*"):
        if path.is_file() and not path.is_symlink() and path.suffix != ".lock":
            yield path


def save_state():
    with ZipFile(STATE, "w", ZIP_DEFLATED) as archive:
        archive.writestr("active-generation", os.readlink(HOME / "live"))
        for path in state_files():
            archive.write(path, path.relative_to(HOME).as_posix())


def load_state():
    if not STATE.exists():
        return
    with ZipFile(STATE) as archive:
        active = archive.read("active-generation").decode()
        for member in archive.namelist():
            if member != "active-generation":
                archive.extract(member, HOME)
        (HOME / "live").symlink_to(active, target_is_directory=True)


class BrowserVisitorMiddleware:
    """The public demo has a private database in each browser and no accounts."""

    def __init__(self, get_response):
        from django.contrib.auth import get_user_model

        self.get_response = get_response
        self.visitor = get_user_model()(username="Demo")

    def __call__(self, request):
        from django.shortcuts import redirect
        from django.urls import reverse

        if request.path in (reverse("login"), reverse("setup"), reverse("logout")):
            return redirect("dashboard")
        request.user = self.visitor
        request.browser_demo = True
        return self.get_response(request)


def configure(host, script_name):
    global application
    HOME.mkdir(exist_ok=True)
    load_state()
    config = HOME / "config.json"
    if not config.exists():
        config.write_text(json.dumps({"secret_key": secrets.token_urlsafe(48)}))
    os.environ.update(
        LIBRARY_MODE="local", LIBRARY_HOME=str(HOME), LIBRARY_CONFIG=str(config),
        DJANGO_SETTINGS_MODULE="kutuphane.settings",
        DJANGO_ALLOW_ASYNC_UNSAFE="true",
    )
    sys.path[:0] = [str(ROOT), str(ROOT / "deps")]
    from django.conf import settings
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application

    settings.ALLOWED_HOSTS = [host]
    settings.DEBUG_PROPAGATE_EXCEPTIONS = True
    settings.STATIC_URL = script_name + "/statik/"
    settings.MIDDLEWARE = [
        "bridge.BrowserVisitorMiddleware" if item == "django.contrib.auth.middleware.AuthenticationMiddleware"
        else item
        for item in settings.MIDDLEWARE if item != "kutuphane.middleware.MaintenanceGate"
    ]

    with contextlib.closing(sqlite3.connect(":memory:")) as database:
        try:
            database.execute("CREATE VIRTUAL TABLE probe USING fts5(value, tokenize='trigram')")
        except sqlite3.OperationalError:
            settings.BROWSER_FTS = False
            migration = importlib.import_module("catalog.migrations.0002_book_search")
            migration.Migration.operations = []

    application = get_wsgi_application()
    from operations import storage

    # Requests, backups and file writes run in a single serial service worker.
    storage.file_lock = lambda *args, **kwargs: contextlib.nullcontext()
    storage.init_storage()
    call_command("migrate", interactive=False, verbosity=0)
    if not STATE.exists():
        seed_collection()
        storage.backup(daily=True)
        save_state()


def seed_collection():
    from catalog.text import order_key, search_text, turkish_lower
    from catalog.models import Author, Book, BookAuthor, Cabinet, Category, Copy, Loan, Shelf

    case = Cabinet.objects.create(name="Okuma dolabı")
    other = Cabinet.objects.create(name="Salon kitaplığı")
    classics = Shelf.objects.create(cabinet=case, name="Klasikler")
    literature = Shelf.objects.create(cabinet=case, name="Türk edebiyatı")
    adventure = Shelf.objects.create(cabinet=other, name="Macera")
    samples = (
        ("Küçük Prens", "Antoine de Saint-Exupéry", classics, "read", "9780156012195"),
        ("Kürk Mantolu Madonna", "Sabahattin Ali", literature, "unread", None),
        ("Dönüşüm", "Franz Kafka", classics, "read", None),
        ("Bir Bilim Adamının Romanı", "Oğuz Atay", literature, "reading", None),
        ("Denizler Altında Yirmi Bin Fersah", "Jules Verne", adventure, "unread", None),
        ("Sefiller", "Victor Hugo", classics, "unread", None),
    )
    for title, writer, shelf, reading, isbn in samples:
        book = Book.objects.create(title=title, isbn13=isbn)
        author, _ = Author.objects.get_or_create(name_key=turkish_lower(writer), defaults={"name": writer})
        BookAuthor.objects.create(book=book, author=author, position=0)
        category, _ = Category.objects.get_or_create(name_key=shelf.name_key, defaults={"name": shelf.name})
        book.categories.add(category)
        book.author_order = order_key(writer)
        book.search_index = search_text(" ".join((title, writer, isbn or "")))
        book.save()
        copy = Copy.objects.create(book=book, shelf=shelf, reading=reading)
        if title == "Kürk Mantolu Madonna":
            Loan.objects.create(copy=copy, borrower="Örnek okuyucu")


def serve_static(path):
    static = ROOT / "static"
    asset = (static / path.removeprefix("/statik/")).resolve()
    if not asset.is_relative_to(static) or not asset.is_file():
        return 404, [], b"", False
    kind = {".js": "application/javascript", ".wasm": "application/wasm"}
    content_type = kind.get(asset.suffix, mimetypes.guess_type(asset.name)[0] or "application/octet-stream")
    return 200, [("Content-Type", content_type)], asset.read_bytes(), False


def serve(method, scheme, host, port, script_name, path, query, headers_json, body):
    path = unquote(path)
    if path.startswith("/statik/"):
        return serve_static(path)
    headers = json.loads(headers_json)
    original = COOKIES.read_text() if COOKIES.exists() else "{}"
    cookies = json.loads(original)
    raw_body = bytes(body.to_py())
    environ = {
        "REQUEST_METHOD": method, "SCRIPT_NAME": script_name,
        "PATH_INFO": path.encode("utf-8").decode("latin1"), "QUERY_STRING": query,
        "SERVER_NAME": host, "SERVER_PORT": port, "SERVER_PROTOCOL": "HTTP/1.1",
        "REMOTE_ADDR": "127.0.0.1", "HTTP_HOST": headers.pop("x-browser-demo-host"),
        "CONTENT_TYPE": headers.pop("content-type", ""), "CONTENT_LENGTH": str(len(raw_body)),
        "HTTP_COOKIE": "; ".join(f"{name}={value}" for name, value in cookies.items()),
        "wsgi.version": (1, 0), "wsgi.url_scheme": scheme, "wsgi.input": io.BytesIO(raw_body),
        "wsgi.errors": sys.stderr, "wsgi.multithread": False,
        "wsgi.multiprocess": False, "wsgi.run_once": False,
    }
    for name, value in headers.items():
        if name not in {"cookie", "host", "authorization"}:
            environ["HTTP_" + name.upper().replace("-", "_")] = value
    output = []

    def start_response(status, headers):
        output.extend((int(status.split()[0]), headers))

    response = application(environ, start_response)
    try:
        document = b"".join(response)
    finally:
        response.close()
    outgoing = []
    for name, value in output[1]:
        if name.lower() == "set-cookie":
            updated = SimpleCookie(value)
            for key, cookie in updated.items():
                if cookie["max-age"] == "0":
                    cookies.pop(key, None)
                else:
                    cookies[key] = cookie.coded_value
        else:
            outgoing.append((name, value))
    changed = method not in {"GET", "HEAD", "OPTIONS"} or cookies != json.loads(original)
    if changed:
        COOKIES.write_text(json.dumps(cookies))
        save_state()
    return output[0], outgoing, document, changed
