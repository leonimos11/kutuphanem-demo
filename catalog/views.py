import hashlib
import json
import re
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import exports, providers
from .forms import BookForm, CopyForm, Filters, LoanForm, NameForm, PreferencesForm, ReturnForm
from .isbn import normalize_isbn
from .library import copy_queryset, cover_path, filtered_copies, statistics, update_book
from .models import Book, Cabinet, Copy, LibraryPreferences, Loan, LookupCache, Pending, ScanOperation, Shelf


def dashboard(request):
    context = statistics()
    context["recent"] = copy_queryset().order_by("-created_at")[:6]
    return render(request, "dashboard.html", context)


def stats(request):
    return render(request, "statistics.html", statistics())


def catalog(request):
    filters = Filters(request.GET)
    valid = filters.is_valid()
    copies = filtered_copies(filters.cleaned_data) if valid else Copy.objects.none()
    if request.GET.get("format") in {"csv", "xlsx"} and not request.GET.get("archive"):
        if valid:
            return exports.csv_response(copies) if request.GET["format"] == "csv" else exports.xlsx_response(copies)
    mode = "table" if request.GET.get("view") == "table" else "cards"
    archive = request.GET.get("archive") == "1"
    if archive:
        copies = Copy.objects.filter(archived_at__isnull=False).select_related("book", "shelf__cabinet").order_by("-archived_at")
    page = Paginator(copies, 30).get_page(request.GET.get("page"))
    return render(request, "catalog.html", {"filters": filters, "page": page, "mode": mode, "archive": archive})


def book_detail(request, pk):
    book = get_object_or_404(Book.objects.prefetch_related("author_links__author", "categories"), pk=pk)
    copies = book.copies.select_related("shelf__cabinet").prefetch_related("loans").order_by("archived_at", "-created_at")
    return render(request, "book.html", {"book": book, "copies": copies, "today": timezone.localdate()})


def manual(request, pk=None):
    book = get_object_or_404(Book, pk=pk) if pk else Book()
    pending = None
    pending_key = request.GET.get("pending", "")
    if re.fullmatch(r"[0-9]{13}", pending_key):
        pending = Pending.objects.filter(isbn13=pending_key).first()
    data = request.POST if request.method == "POST" else None
    form = BookForm(data, request.FILES or None, instance=book, initial={"isbn": pending.isbn13} if pending else None)
    copy_form = None if pk else CopyForm(data, initial={"shelf": pending.shelf_id} if pending else None)
    if data is not None and form.is_valid() and (copy_form is None or copy_form.is_valid()):
        try:
            with transaction.atomic():
                if pk:
                    current = Book.objects.get(pk=pk)
                    if current.revision != form.cleaned_data["revision"]:
                        raise ValidationError("Bu kitap başka bir ekranda düzenlendi. Sayfayı yenileyip tekrar deneyin.")
                saved = update_book(form)
                if copy_form is not None:
                    copy = copy_form.save(commit=False)
                    copy.book = saved
                    copy.save()
                if saved.isbn13:
                    Pending.objects.filter(isbn13=saved.isbn13).delete()
            messages.success(request, "Kitap kaydedildi.")
            return redirect("book", pk=saved.pk)
        except ValidationError as exc:
            form.add_error(None, exc)
        except IntegrityError:
            form.add_error("isbn", "Bu ISBN ile bir kitap zaten kayıtlı.")
    return render(request, "manual.html", {"form": form, "copy_form": copy_form, "editing": bool(pk), "book": book})


def copy_form_view(request, book_pk=None, copy_pk=None):
    copy = get_object_or_404(Copy, pk=copy_pk, archived_at=None) if copy_pk else Copy()
    book = get_object_or_404(Book, pk=book_pk) if not copy_pk else copy.book
    form = CopyForm(request.POST if request.method == "POST" else None, instance=copy)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if copy_pk and not Copy.objects.filter(pk=copy_pk, archived_at=None).exists():
                raise Http404
            copy = form.save(commit=False)
            copy.book = book
            if copy_pk:
                copy.save(update_fields=["reading", "shelf", "notes"])
            else:
                copy.save()
        messages.success(request, "Fiziksel kopya kaydedildi.")
        return redirect("book", pk=book.pk)
    return render(request, "form.html", {"form": form, "title": "Kopyayı düzenle" if copy_pk else "Fiziksel kopya ekle",
                                         "back": reverse("book", args=[book.pk])})


def archive_copy(copy, undo=False):
    if not undo and copy.loans.filter(returned_on=None).exists():
        raise ValidationError("Kopyayı arşivlemeden önce açık ödünç kaydını iade alın.")
    copy.archived_at = None if undo else (copy.archived_at or timezone.now())
    copy.save(update_fields=["archived_at"])


def archive(request, pk):
    copy = get_object_or_404(Copy, pk=pk)
    undo = copy.archived_at is not None
    if request.method == "POST":
        try:
            with transaction.atomic():
                copy.refresh_from_db()
                archive_copy(copy, undo=request.POST.get("action") == "restore")
            messages.success(request, "Kopya işlemi tamamlandı.")
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        return redirect("book", pk=copy.book_id)
    return render(request, "confirm.html", {
        "title": "Kopyayı geri getir" if undo else "Kopyayı arşivle",
        "detail": str(copy), "action": "restore" if undo else "archive",
        "back": reverse("book", args=[copy.book_id]),
    })


def locations(request):
    context = statistics()
    return render(request, "locations.html", context)


def location_form(request, kind, pk=None):
    if kind not in {"dolap", "raf"}:
        raise Http404
    cabinet = kind == "dolap"
    model = Cabinet if cabinet else Shelf
    item = get_object_or_404(model, pk=pk) if pk else model()
    form = NameForm(request.POST if request.method == "POST" else None, initial={"name": item.name})
    if not cabinet:
        from django.forms import ModelChoiceField
        form.fields["cabinet"] = ModelChoiceField(
            label="Dolap", queryset=Cabinet.objects.all(),
            initial=item.cabinet_id or request.GET.get("dolap"), empty_label="Dolap seçin",
        )
    if request.method == "POST" and form.is_valid():
        item.name = form.cleaned_data["name"]
        if not cabinet:
            item.cabinet = form.cleaned_data["cabinet"]
        try:
            item.save()
        except IntegrityError:
            form.add_error("name", "Bu konum adı zaten kullanılıyor.")
        else:
            messages.success(request, "Konum kaydedildi.")
            return redirect("locations")
    return render(request, "form.html", {"form": form, "title": f"{'Dolap' if cabinet else 'Raf'} {'düzenle' if pk else 'ekle'}",
                                         "back": reverse("locations")})


def loans(request):
    entries = Loan.objects.select_related("copy__book", "copy__shelf__cabinet")
    state, today = request.GET.get("durum"), timezone.localdate()
    if state == "geciken":
        entries = entries.filter(returned_on=None, due_on__lt=today)
    elif state == "gecmis":
        entries = entries.filter(returned_on__isnull=False)
    else:
        entries = entries.filter(returned_on=None)
    page = Paginator(entries, 30).get_page(request.GET.get("page"))
    return render(request, "loans.html", {"page": page, "today": today, "state": state})


def give_loan(request, pk):
    copy = get_object_or_404(Copy, pk=pk, archived_at=None)
    form = LoanForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                if not Copy.objects.filter(pk=pk, archived_at=None).exists():
                    raise Http404
                loan = form.save(commit=False)
                loan.copy = copy
                loan.save()
            messages.success(request, "Ödünç kaydı oluşturuldu.")
            return redirect("loans")
        except IntegrityError:
            form.add_error(None, "Bu kopya zaten ödünçte.")
    return render(request, "form.html", {"form": form, "title": "Ödünç ver", "detail": str(copy),
                                         "back": reverse("book", args=[copy.book_id])})


def return_loan(request, pk):
    loan = get_object_or_404(Loan.objects.select_related("copy__book"), pk=pk)
    if loan.returned_on:
        return redirect("loans")
    form = ReturnForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        date = form.cleaned_data["returned_on"]
        if not loan.lent_on <= date <= timezone.localdate():
            form.add_error("returned_on", "İade tarihi veriliş tarihi ile bugün arasında olmalı.")
        else:
            Loan.objects.filter(pk=pk, returned_on=None).update(returned_on=date)
            messages.success(request, "İade kaydedildi.")
            return redirect("loans")
    return render(request, "form.html", {"form": form, "title": "Kitabı iade al", "detail": str(loan.copy),
                                         "back": reverse("loans")})


def scan(request):
    return render(request, "scan.html", {
        "serial": request.GET.get("mod") == "seri", "shelves": Shelf.objects.select_related("cabinet"),
    })


def pending(request):
    page = Paginator(Pending.objects.select_related("shelf__cabinet").order_by("-created_at"), 30)
    return render(request, "pending.html", {"page": page.get_page(request.GET.get("page"))})


@require_POST
def remove_pending(request, pk):
    get_object_or_404(Pending, pk=pk).delete()
    messages.success(request, "Bekleme kaydı kaldırıldı.")
    return redirect("pending")


@require_GET
def cover(request, key):
    if not Book.objects.filter(cover_key=key).exists():
        raise Http404
    path = cover_path(key)
    try:
        response = FileResponse(path.open("rb"), content_type="image/webp")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response["Cache-Control"] = "private, max-age=3600"
    return response


def _api_error(message, status=400):
    return JsonResponse({"error": message}, status=status)


@require_POST
def api_lookup(request):
    try:
        payload = json.loads(request.body)
        value = payload["isbn"]
        if not isinstance(value, str) or len(value) > 50:
            raise ValueError
        isbn, isbn10 = normalize_isbn(value)
        if not isbn:
            raise ValueError
    except (ValueError, KeyError, TypeError, ValidationError):
        return _api_error("Geçerli bir kitap ISBN’i girin.")
    book = Book.objects.filter(isbn13=isbn).first()
    result = {"isbn": isbn, "isbn10": isbn10}
    if book:
        result.update(status="local", book={"id": book.id, "title": book.title,
                      "url": reverse("book", args=[book.id]), "copies": book.copies.filter(archived_at=None).count()})
    elif request.META.get("LIBRARY_PHONE_HOTSPOT") == "1":
        result["status"] = "metered"
    else:
        result.update(providers.lookup(isbn))
    return JsonResponse(result)


@require_POST
def api_record(request):
    try:
        payload = json.loads(request.body)
        identifier = UUID(payload["operation"])
        isbn, _ = normalize_isbn(payload["isbn"])
        kind = payload["kind"]
        if kind not in {"pending", "new", "copy"} or not isbn:
            raise ValueError
        shelf_id = payload.get("shelf") or None
        if shelf_id is not None and (not str(shelf_id).isdigit() or len(str(shelf_id)) > 15):
            raise ValueError
        fields = payload.get("fields", {})
        if not isinstance(fields, dict):
            raise ValueError
        canonical = json.dumps([isbn, kind, str(shelf_id), fields], sort_keys=True)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    except (ValueError, KeyError, TypeError, ValidationError):
        return _api_error("Kayıt isteği doğrulanamadı.")
    try:
        with transaction.atomic():
            previous = ScanOperation.objects.select_related("copy__book").filter(pk=identifier).first()
            if previous:
                if previous.request_hash != digest:
                    return _api_error("Bu işlem kimliği başka bir kayıt için kullanıldı.", 409)
                return _operation_response(previous)
            shelf = Shelf.objects.filter(pk=shelf_id).first() if shelf_id else None
            if shelf_id and not shelf:
                return _api_error("Seçilen raf bulunamadı. Rafı yeniden seçin.")
            book = Book.objects.filter(isbn13=isbn).first()
            copy = None
            if kind == "pending":
                Pending.objects.get_or_create(isbn13=isbn, defaults={"shelf": shelf})
            elif kind == "copy":
                if book is None:
                    return _api_error("Kitap bulunamadı. Yeni kitap olarak kaydedin.", 409)
                copy = Copy.objects.create(book=book, shelf=shelf)
            else:
                if book:
                    return _api_error("Bu ISBN artık kayıtlı. Sorgulayıp fiziksel kopya ekleyin.", 409)
                allowed = [key for key in BookForm.base_fields if key not in {"isbn", "revision", "cover", "remove_cover"}]
                form = BookForm({**{key: fields.get(key, "") for key in allowed}, "isbn": isbn})
                if not form.is_valid():
                    errors = [str(message) for field in form.errors.values() for message in field]
                    return _api_error(" ".join(errors))
                cached = LookupCache.objects.filter(isbn13=isbn, provider="open_library", expires_at__gt=timezone.now()).first()
                source = {"open_library": isbn} if cached and cached.payload and fields.get("source") == "open_library" else None
                book = update_book(form, sources=source)
                copy = Copy.objects.create(book=book, shelf=shelf)
            if kind != "pending":
                Pending.objects.filter(isbn13=isbn).delete()
            operation = ScanOperation.objects.create(pk=identifier, request_hash=digest, kind=kind, copy=copy)
    except (IntegrityError, ValidationError):
        return _api_error("Kayıt tamamlanamadı. ISBN ve alanları kontrol edin.", 409)
    return _operation_response(operation)


def _operation_response(operation):
    result = {"operation": str(operation.pk), "kind": operation.kind}
    if operation.copy:
        result.update(title=operation.copy.book.title, copy=str(operation.copy_id),
                      url=reverse("book", args=[operation.copy.book_id]))
    return JsonResponse(result)


@require_POST
def api_undo(request, pk):
    try:
        with transaction.atomic():
            operation = get_object_or_404(ScanOperation.objects.select_related("copy"), pk=pk)
            if operation.copy is None:
                return _api_error("Bu işlem fiziksel kopya içermiyor.")
            archive_copy(operation.copy)
    except ValidationError as exc:
        return _api_error(exc.messages[0], 409)
    return JsonResponse({"status": "archived"})


def preferences(request):
    current = LibraryPreferences.objects.filter(pk=1).first() or LibraryPreferences()
    form = PreferencesForm(request.POST if request.method == "POST" else None, initial={
        "open_library": current.open_library, "google_books": current.google_books,
    })
    if not settings.EXTERNAL_ISBN_APPROVED:
        for field in form.fields.values():
            field.disabled = True
    if not settings.GOOGLE_BOOKS_KEY:
        form.fields["google_books"].disabled = True
    if request.method == "POST" and form.is_valid() and settings.EXTERNAL_ISBN_APPROVED:
        LibraryPreferences.objects.update_or_create(pk=1, defaults=form.cleaned_data)
        messages.success(request, "Sorgu ayarları kaydedildi.")
        return redirect("preferences")
    return render(request, "preferences.html", {
        "form": form, "approved": settings.EXTERNAL_ISBN_APPROVED, "google_ready": bool(settings.GOOGLE_BOOKS_KEY),
    })


@require_GET
def cover_preview(request, isbn, cover_id):
    from django.http import HttpResponse

    if (request.META.get("LIBRARY_PHONE_HOTSPOT") == "1"
            or not re.fullmatch(r"[0-9]{13}", isbn) or not re.fullmatch(r"[0-9]{1,16}", cover_id)):
        raise Http404
    data = providers.open_library_cover(isbn, cover_id)
    if not data:
        raise Http404
    return HttpResponse(data, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=900"})
