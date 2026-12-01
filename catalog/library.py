import hashlib
import io
import os
import re
import tempfile
from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Count, Exists, OuterRef, Q
from django.db.models.expressions import RawSQL
from django.db.models.functions import TruncMonth
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Author, Book, BookAuthor, Cabinet, Category, Copy, Loan, Shelf
from .text import order_key, search_text, turkish_lower

COVER_KEY = re.compile(r"[0-9a-f]{64}")


def cover_path(key):
    if not COVER_KEY.fullmatch(key):
        raise ValueError("Geçersiz kapak kimliği.")
    return settings.MEDIA_ROOT / f"{key}.webp"


def store_cover(upload):
    if upload.size > settings.COVER_UPLOAD_MAX_BYTES:
        raise ValidationError("Kapak en fazla 12 MB olabilir.")
    try:
        with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 20_000_000:
                raise ValidationError("Kapak en fazla 20 megapiksel olabilir.")
            image = ImageOps.exif_transpose(image)
            image.thumbnail((760, 1100), Image.Resampling.LANCZOS)
            result = io.BytesIO()
            image.convert("RGB").save(result, "WEBP", quality=80, method=4)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValidationError("Kapak dosyası okunamadı. JPEG, PNG veya WebP kullanın.") from exc
    payload = result.getvalue()
    key = hashlib.sha256(payload).hexdigest()
    path = cover_path(key)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp.write(payload)
            temp.flush()
            os.fsync(temp.fileno())
            temporary_name = temp.name
        try:
            os.replace(temporary_name, path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
    return key


def update_book(form, sources=None):
    book = form.save(commit=False)
    isbn13, book.isbn10 = form.cleaned_data["isbn"]
    book.isbn13 = isbn13 or None
    if form.cleaned_data["cover"]:
        book.cover_key = store_cover(form.cleaned_data["cover"])
    elif form.cleaned_data["remove_cover"]:
        book.cover_key = ""
    if sources:
        book.sources = sources
    if book.pk:
        book.revision += 1
    authors = [
        Author.objects.get_or_create(name_key=turkish_lower(name), defaults={"name": name})[0]
        for name in form.cleaned_data["authors_text"]
    ]
    categories = [
        Category.objects.get_or_create(name_key=turkish_lower(name), defaults={"name": name})[0]
        for name in form.cleaned_data["categories_text"]
    ]
    book.author_order = order_key(authors[0].name) if authors else ""
    book.search_index = search_text(" ".join([
        book.title, book.subtitle, book.isbn13 or "", book.isbn10, book.publisher,
        *[author.name for author in authors],
    ]))
    book.save()
    book.author_links.all().delete()
    BookAuthor.objects.bulk_create([
        BookAuthor(book=book, author=author, position=index)
        for index, author in enumerate(authors)
    ])
    book.categories.set(categories)
    return book


def copy_queryset():
    open_loan = Loan.objects.filter(copy_id=OuterRef("pk"), returned_on=None)
    return Copy.objects.filter(archived_at=None).select_related(
        "book", "shelf__cabinet",
    ).prefetch_related("book__author_links__author", "book__categories").annotate(
        on_loan=Exists(open_loan),
        overdue=Exists(open_loan.filter(due_on__lt=timezone.localdate())),
    )


def filtered_copies(filters):
    copies = copy_queryset()
    if query := search_text(filters.get("q", "")):
        for term in query.split()[:12]:
            if getattr(settings, "BROWSER_FTS", True) and len(term) >= 3 and term.isalnum():
                quoted = '"' + term.replace('"', '""') + '"'
                ids = RawSQL("SELECT rowid FROM catalog_book_fts WHERE catalog_book_fts MATCH %s",
                             (quoted,), output_field=models.BigIntegerField())
                copies = copies.filter(book_id__in=ids)
            else:
                copies = copies.filter(book__search_index__contains=term)
    for field, lookup in (
        ("category", "book__categories"), ("year", "book__publication_year"),
        ("language", "book__language__iexact"), ("cabinet", "shelf__cabinet"),
        ("shelf", "shelf"), ("reading", "reading"),
    ):
        if value := filters.get(field):
            copies = copies.filter(**{lookup: value})
    if publisher := search_text(filters.get("publisher", "")):
        # The normalized publisher index also makes searches insensitive to Turkish diacritics.
        copies = copies.filter(book__publisher_key__contains=publisher)
    if filters.get("loan") == "active":
        copies = copies.filter(on_loan=True)
    elif filters.get("loan") == "available":
        copies = copies.filter(on_loan=False)
    elif filters.get("loan") == "overdue":
        copies = copies.filter(overdue=True)
    if after := filters.get("after"):
        copies = copies.filter(created_at__gte=timezone.make_aware(datetime.combine(after, time.min)))
    if before := filters.get("before"):
        if before.year < 9999 or before.month < 12 or before.day < 31:
            boundary = timezone.make_aware(datetime.combine(before + timedelta(days=1), time.min))
            copies = copies.filter(created_at__lt=boundary)
    choices = {
        "title": ("book__title_order", "id"), "new": ("-created_at", "id"),
        "author": ("book__author_order", "book__title_order", "id"),
        "published": ("-book__publication_year", "-book__publication_date", "book__title_order", "id"),
    }
    return copies.order_by(*choices.get(filters.get("sort"), choices["title"]))


def statistics():
    active = Copy.objects.filter(archived_at=None)
    active_books = Book.objects.filter(copies__archived_at=None, copies__isnull=False)
    open_loans = Loan.objects.filter(returned_on=None)
    counts = active.aggregate(
        copies=Count("pk"), editions=Count("book", distinct=True),
        read=Count("pk", filter=Q(reading=Copy.Reading.READ)),
        unread=Count("pk", filter=Q(reading=Copy.Reading.UNREAD)),
        reading=Count("pk", filter=Q(reading=Copy.Reading.READING)),
    )
    counts.update(
        authors=Author.objects.filter(books__in=active_books).distinct().count(),
        lent=open_loans.count(),
        overdue=open_loans.filter(due_on__lt=timezone.localdate()).count(),
    )
    categories = Category.objects.annotate(total=Count(
        "books__copies", filter=Q(books__copies__archived_at=None), distinct=True,
    )).filter(total__gt=0).order_by("-total", "name_key")
    cabinets = Cabinet.objects.annotate(total=Count(
        "shelves__copies", filter=Q(shelves__copies__archived_at=None),
    ))
    shelves = Shelf.objects.select_related("cabinet").annotate(total=Count(
        "copies", filter=Q(copies__archived_at=None),
    ))
    months = list(active.annotate(month=TruncMonth("created_at")).values("month").annotate(
        total=Count("pk"),
    ).order_by("-month")[:24])[::-1]
    return {"counts": counts, "categories": categories, "cabinets": cabinets, "shelves": shelves,
            "months": months, "unplaced": active.filter(shelf=None).count()}
