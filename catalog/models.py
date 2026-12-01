import uuid

from django.db import models
from django.db.models import Q
from django.utils import timezone

from .text import order_key, search_text, turkish_lower


class Named(models.Model):
    name = models.CharField("Ad", max_length=160)
    name_key = models.CharField(max_length=200, editable=False)

    class Meta:
        abstract = True
        ordering = ["name_key", "pk"]

    def save(self, *args, **kwargs):
        self.name_key = turkish_lower(self.name.strip())
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Author(Named):
    class Meta(Named.Meta):
        constraints = [models.UniqueConstraint(fields=["name_key"], name="author_unique_name")]


class Category(Named):
    class Meta(Named.Meta):
        verbose_name_plural = "Kategoriler"
        constraints = [models.UniqueConstraint(fields=["name_key"], name="category_unique_name")]


class Cabinet(Named):
    class Meta(Named.Meta):
        constraints = [models.UniqueConstraint(fields=["name_key"], name="cabinet_unique_name")]


class Shelf(Named):
    cabinet = models.ForeignKey(Cabinet, on_delete=models.PROTECT, related_name="shelves",
                                verbose_name="Dolap")

    class Meta(Named.Meta):
        ordering = ["cabinet__name_key", "name_key", "pk"]
        constraints = [models.UniqueConstraint(
            fields=["cabinet", "name_key"], name="shelf_unique_name_per_cabinet",
        )]

    def __str__(self):
        return f"{self.cabinet} / {self.name}"


class Book(models.Model):
    title = models.CharField("Kitap adı", max_length=300)
    subtitle = models.CharField("Alt başlık", max_length=300, blank=True)
    isbn13 = models.CharField("ISBN-13", max_length=13, null=True, blank=True, unique=True)
    isbn10 = models.CharField("ISBN-10", max_length=10, blank=True, db_index=True)
    authors = models.ManyToManyField(Author, through="BookAuthor", related_name="books")
    categories = models.ManyToManyField(Category, related_name="books")
    publisher = models.CharField("Yayınevi", max_length=160, blank=True)
    publication_date = models.DateField("Yayın tarihi", blank=True, null=True)
    publication_year = models.PositiveSmallIntegerField("Yayın yılı", db_index=True, blank=True, null=True)
    edition = models.CharField("Baskı", max_length=80, blank=True)
    pages = models.PositiveIntegerField("Sayfa sayısı", blank=True, null=True)
    language = models.CharField("Dil", max_length=60, blank=True, db_index=True)
    description = models.TextField("Açıklama", blank=True, max_length=16000)
    cover_key = models.CharField(max_length=64, blank=True)
    sources = models.JSONField(default=dict, blank=True)
    title_order = models.CharField(max_length=2500, db_index=True, editable=False)
    publisher_key = models.CharField(max_length=320, blank=True, editable=False)
    author_order = models.CharField(max_length=1600, db_index=True, editable=False, blank=True)
    search_index = models.TextField(blank=True, editable=False)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title_order", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(pages__isnull=True) | Q(pages__gt=0),
                                   name="book_positive_pages"),
            models.CheckConstraint(condition=Q(publication_year__isnull=True)
                                   | Q(publication_year__range=(1, 9999)), name="book_valid_year"),
        ]

    def save(self, *args, **kwargs):
        self.title_order = order_key(self.title)
        self.publisher_key = search_text(self.publisher)
        if self.publication_date:
            self.publication_year = self.publication_date.year
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class BookAuthor(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="author_links")
    author = models.ForeignKey(Author, on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["book", "author"], name="book_author_unique"),
            models.UniqueConstraint(fields=["book", "position"], name="book_author_position_unique"),
        ]


class Copy(models.Model):
    class Reading(models.TextChoices):
        UNREAD = "unread", "Okunmadı"
        READING = "reading", "Okunuyor"
        READ = "read", "Okundu"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    book = models.ForeignKey(Book, on_delete=models.PROTECT, related_name="copies")
    shelf = models.ForeignKey(Shelf, null=True, blank=True, on_delete=models.PROTECT,
                              related_name="copies", verbose_name="Raf")
    reading = models.CharField("Okunma durumu", max_length=10, choices=Reading.choices,
                               default=Reading.UNREAD, db_index=True)
    notes = models.TextField("Kişisel notlar", blank=True, max_length=8000)
    created_at = models.DateTimeField("Eklenme tarihi", default=timezone.now, db_index=True)
    archived_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        indexes = [models.Index(fields=["archived_at", "-created_at"], name="copy_archive_created")]

    def __str__(self):
        return f"{self.book} · {str(self.pk)[:8]}"


class Loan(models.Model):
    copy = models.ForeignKey(Copy, on_delete=models.PROTECT, related_name="loans")
    borrower = models.CharField("Ödünç alan", max_length=160)
    lent_on = models.DateField("Verilme tarihi", default=timezone.localdate)
    due_on = models.DateField("Beklenen iade tarihi", blank=True, null=True, db_index=True)
    returned_on = models.DateField("İade tarihi", blank=True, null=True, db_index=True)
    notes = models.TextField("Not", blank=True, max_length=8000)

    class Meta:
        ordering = ["-lent_on", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["copy"], condition=Q(returned_on__isnull=True),
                                    name="loan_one_active_per_copy"),
            models.CheckConstraint(condition=Q(due_on__isnull=True) | Q(due_on__gte=models.F("lent_on")),
                                   name="loan_due_after_lent"),
            models.CheckConstraint(condition=Q(returned_on__isnull=True) | Q(returned_on__gte=models.F("lent_on")),
                                   name="loan_return_after_lent"),
        ]


class Pending(models.Model):
    isbn13 = models.CharField(max_length=13, unique=True)
    shelf = models.ForeignKey(Shelf, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(default=timezone.now)


class ScanOperation(models.Model):
    id = models.UUIDField(primary_key=True)
    request_hash = models.CharField(max_length=64)
    kind = models.CharField(max_length=12)
    copy = models.ForeignKey(Copy, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(default=timezone.now)


class LookupCache(models.Model):
    isbn13 = models.CharField(max_length=13)
    provider = models.CharField(max_length=16)
    payload = models.JSONField(default=dict)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["isbn13", "provider"], name="isbn_cache_source")]


class LibraryPreferences(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    open_library = models.BooleanField("Open Library", default=False)
    google_books = models.BooleanField("Google Books", default=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name="one_library_preferences")]
