"""Measure local request latency on disposable data. Run with python -m tests.benchmark."""
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

import django


def run(home):
    os.environ.update(DJANGO_SETTINGS_MODULE="kutuphane.settings", LIBRARY_MODE="development",
                      LIBRARY_HOME=str(home), LIBRARY_CONFIG="")
    django.setup()
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.test import Client, override_settings
    from operations.storage import init_storage
    from catalog.models import Author, Book, BookAuthor, Cabinet, Category, Copy, Shelf
    from catalog.text import order_key, search_text

    init_storage()
    call_command("migrate", interactive=False, verbosity=0)
    user = get_user_model().objects.create_superuser("performans", password="Synthetic-bench-3827!")
    cabinet = Cabinet.objects.create(name="Denetim dolabı")
    shelf = Shelf.objects.create(name="Denetim rafı", cabinet=cabinet)
    author = Author.objects.create(name="İlhan Şen")
    category = Category.objects.create(name="Öykü")
    through = Book.categories.through
    client = Client()
    maximum = 0
    results = {}
    with override_settings(ALLOWED_HOSTS=["testserver"]):
        client.force_login(user)
        for quantity in (2_000, 10_000):
            titles = [f"Işığın Çığlığı {number}" if not number % 15 else f"Koleksiyon Kitabı {number}"
                      for number in range(maximum, quantity)]
            books = Book.objects.bulk_create([
                Book(title=title, title_order=order_key(title), author_order=order_key(author.name),
                     publisher="Çağdaş", publisher_key=search_text("Çağdaş"),
                     search_index=search_text(f"{title} {author.name} Çağdaş"),
                     publication_year=2024, language="Türkçe")
                for title in titles
            ], batch_size=400)
            BookAuthor.objects.bulk_create([BookAuthor(book=book, author=author, position=0) for book in books])
            Copy.objects.bulk_create([Copy(book=book, shelf=shelf) for book in books], batch_size=400)
            through.objects.bulk_create([through(book_id=book.pk, category_id=category.pk) for book in books])
            entries = {}
            for label, path, params in [
                ("filtre", "/kitaplar/", {"q": "isigin cagdas", "cabinet": cabinet.pk,
                                         "category": category.pk, "reading": "unread"}),
                ("tablo_sonraki", "/kitaplar/", {"view": "table", "page": 12, "sort": "new"}),
                ("panel", "/", {}),
            ]:
                client.get(path, params)
                durations = []
                for _ in range(20):
                    started = time.perf_counter()
                    response = client.get(path, params)
                    if response.status_code != 200:
                        raise RuntimeError(f"{label}: {response.status_code}")
                    durations.append((time.perf_counter() - started) * 1000)
                entries[label] = {"median_ms": round(statistics.median(durations), 1),
                                  "p95_ms": round(statistics.quantiles(durations, n=100, method="inclusive")[94], 1)}
            results[quantity] = entries
            maximum = quantity
        results["db_bytes"] = (home / "live" / "library.sqlite3").stat().st_size
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="kutuphane-perf-") as directory:
        run(Path(directory))
