import json
import ssl
import uuid
import zipfile
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from catalog import providers
from catalog.isbn import normalize_isbn
from catalog.models import Book, Cabinet, Copy, LibraryPreferences, Loan, Pending, Shelf

ISBN = "9780140328721"
TEST_PASSWORD = "QA-library-tests-only-38"


class LibraryTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser("denetim", password=TEST_PASSWORD)
        cls.cabinet = Cabinet.objects.create(name="Dolap Ç")
        cls.shelf = Shelf.objects.create(cabinet=cls.cabinet, name="Raf İ")

    def setUp(self):
        self.client.force_login(self.admin)

    def manual_book(self, **updates):
        data = {"title": "Işığın Çığlığı", "subtitle": "Öyküler", "authors_text": "İlhan Şen",
                "publisher": "Çağdaş", "publication_year": 2025, "language": "Türkçe",
                "categories_text": "Öykü", "reading": "unread", "shelf": self.shelf.pk, **updates}
        response = self.client.post(reverse("manual"), data)
        self.assertEqual(response.status_code, 302, response.content[:1200])
        return Book.objects.latest("pk")

    def api(self, name, data, *args):
        return self.client.post(reverse(name, args=args), json.dumps(data), content_type="application/json")

    def test_isbn_checks(self):
        self.assertEqual(normalize_isbn("0-14-032872-6"), (ISBN, "0140328726"))
        self.assertEqual(normalize_isbn("0-8044-2957-X"), ("9780804429573", "080442957X"))
        for invalid in ("9780140328722", "9790230672971", "4006381333931", "00000", "９７８０１４０３２８７２１"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValidationError):
                    normalize_isbn(invalid)

    def test_authentication_logout_and_csrf(self):
        visitor = Client(enforce_csrf_checks=True)
        self.assertEqual(visitor.get(reverse("catalog")).status_code, 302)
        self.assertEqual(visitor.get(reverse("login")).status_code, 200)
        self.assertEqual(visitor.post(reverse("login"), {"username": "denetim", "password": TEST_PASSWORD}).status_code, 403)
        response = visitor.post(reverse("login"), {
            "username": "denetim", "password": TEST_PASSWORD,
            "csrfmiddlewaretoken": visitor.cookies["csrftoken"].value,
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.cookies["kutuphane_session"]["httponly"])
        self.assertEqual(response.cookies["kutuphane_session"]["samesite"], "Strict")
        self.assertEqual(visitor.get(reverse("logout")).status_code, 405)
        self.assertEqual(visitor.post(reverse("logout"), {
            "csrfmiddlewaretoken": visitor.cookies["csrftoken"].value,
        }).status_code, 302)
        self.assertEqual(visitor.get(reverse("backups")).status_code, 302)

    def test_rate_limit(self):
        visitor = Client()
        for _ in range(7):
            self.assertEqual(visitor.post(reverse("login"), {
                "username": "denetim", "password": "incorrect",
            }).status_code, 200)
        self.assertEqual(visitor.post(reverse("login"), {
            "username": "denetim", "password": TEST_PASSWORD,
        }).status_code, 429)

    def test_manual_edit_archive_and_turkish_search(self):
        book = self.manual_book()
        response = self.client.get(reverse("catalog"), {"q": "isigin cagdas", "cabinet": self.cabinet.pk, "year": 2025})
        self.assertContains(response, book.title)
        self.assertContains(self.client.get(reverse("catalog"), {"q": "İlhan", "view": "table"}), book.title)
        self.assertNotContains(self.client.get(reverse("catalog"), {"q": "Şen", "publisher": "Başka"}), book.title)
        edited = self.client.post(reverse("edit_book", args=[book.pk]), {
            "title": "Öğle Vakti", "authors_text": "İlhan Şen", "revision": book.revision,
        })
        self.assertEqual(edited.status_code, 302)
        stale = self.client.post(reverse("edit_book", args=[book.pk]), {
            "title": "Eski düzenleme", "revision": book.revision,
        })
        self.assertContains(stale, "başka bir ekranda")
        self.assertContains(self.client.get(reverse("catalog"), {"q": "ogle"}), "Öğle Vakti")
        self.assertNotContains(self.client.get(reverse("catalog"), {"q": "isigin"}), "Öğle Vakti")
        copy = book.copies.get()
        archive = reverse("archive_copy", args=[copy.pk])
        self.assertContains(self.client.get(archive), "Onayla")
        self.client.post(archive, {"action": "archive"})
        self.assertNotContains(self.client.get(reverse("catalog")), "Öğle Vakti")
        self.assertContains(self.client.get(reverse("catalog"), {"archive": 1}), "Öğle Vakti")
        self.client.post(archive, {"action": "restore"})
        self.assertContains(self.client.get(reverse("catalog")), "Öğle Vakti")

    def test_refresh_and_navigation_templates(self):
        book = self.manual_book()
        required = ["dashboard", "statistics", "catalog", "scan", "pending", "locations",
                    "loans", "preferences", "backups", "manual"]
        for name in required:
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertContains(self.client.get(reverse("book", args=[book.pk])), book.title)

    def test_lending_return_and_history(self):
        copy = self.manual_book().copies.get()
        lend = reverse("give_loan", args=[copy.pk])
        yesterday = timezone.localdate() - timedelta(days=1)
        before = yesterday - timedelta(days=1)
        data = {"borrower": "Çağla", "lent_on": before, "due_on": yesterday, "notes": "Deneme"}
        self.assertEqual(self.client.post(lend, data).status_code, 302)
        self.assertContains(self.client.post(lend, data), "Bu kopya zaten ödünçte")
        self.assertContains(self.client.get(reverse("loans"), {"durum": "geciken"}), "Çağla")
        archive = reverse("archive_copy", args=[copy.pk])
        self.client.post(archive, {"action": "archive"})
        copy.refresh_from_db()
        self.assertIsNone(copy.archived_at)
        loan = Loan.objects.get()
        self.assertEqual(self.client.post(reverse("return_loan", args=[loan.pk]),
                                         {"returned_on": timezone.localdate()}).status_code, 302)
        self.assertContains(self.client.get(reverse("loans"), {"durum": "gecmis"}), "Çağla")
        self.assertEqual(Loan.objects.count(), 1)

    def test_locations(self):
        first = self.client.post(reverse("add_location", args=["dolap"]), {"name": "Giriş"})
        self.assertEqual(first.status_code, 302)
        cabinet = Cabinet.objects.get(name="Giriş")
        second = self.client.post(reverse("add_location", args=["raf"]), {
            "name": "Üst raf", "cabinet": cabinet.pk,
        })
        self.assertEqual(second.status_code, 302)
        shelf = Shelf.objects.get(name="Üst raf")
        self.assertEqual(self.client.post(reverse("edit_location", args=["raf", shelf.pk]), {
            "name": "Alt raf", "cabinet": self.cabinet.pk,
        }).status_code, 302)
        self.manual_book(shelf=shelf.pk)
        page = self.client.get(reverse("locations"))
        self.assertContains(page, "Alt raf")
        self.assertContains(page, "1 kitap")

    def test_scan_duplicate_retries_and_multiple_copies(self):
        self.assertEqual(self.api("api_lookup", {"isbn": "bad"}).status_code, 400)
        self.assertEqual(self.api("api_lookup", {"isbn": ISBN}).json()["status"], "disabled")
        first = {"operation": str(uuid.uuid4()), "isbn": ISBN, "kind": "new",
                 "shelf": self.shelf.pk, "fields": {"title": "Barkodlu kitap"}}
        original = self.api("api_record", first)
        self.assertEqual(original.status_code, 200, original.content)
        replay = self.api("api_record", first)
        self.assertEqual(replay.json()["copy"], original.json()["copy"])
        self.assertEqual(self.api("api_record", {**first, "shelf": None}).status_code, 409)
        self.assertEqual(Copy.objects.count(), 1)
        result = self.api("api_lookup", {"isbn": "0140328726"}).json()
        self.assertEqual(result["status"], "local")
        second = {**first, "operation": str(uuid.uuid4()), "kind": "copy", "fields": {}}
        self.assertEqual(self.api("api_record", second).status_code, 200)
        self.assertEqual(Book.objects.count(), 1)
        self.assertEqual(Copy.objects.filter(shelf=self.shelf).count(), 2)
        self.assertEqual(self.api("api_undo", {}, second["operation"]).status_code, 200)
        self.assertEqual(Copy.objects.filter(archived_at=None).count(), 1)

    @override_settings(EXTERNAL_ISBN_APPROVED=True, GOOGLE_BOOKS_KEY="test-only-key")
    def test_provider_errors_pending_and_google_preview_only(self):
        LibraryPreferences.objects.create(open_library=True, google_books=True)
        with patch("catalog.providers.open_library", side_effect=providers.ProviderUnavailable), patch(
            "catalog.providers.google_books", side_effect=[providers.ProviderUnavailable, {"title": "Google sonucu"}],
        ):
            self.assertEqual(self.api("api_lookup", {"isbn": ISBN}).json()["status"], "unavailable")
            queue = {"operation": str(uuid.uuid4()), "isbn": ISBN, "kind": "pending", "shelf": self.shelf.pk}
            self.assertEqual(self.api("api_record", queue).status_code, 200)
            self.assertEqual(Pending.objects.get().shelf, self.shelf)
            preview = self.api("api_lookup", {"isbn": ISBN}).json()
            self.assertTrue(preview["preview_only"])
            self.assertEqual(preview["data"]["title"], "Google sonucu")
        book = self.manual_book(isbn=ISBN)
        self.assertFalse(Pending.objects.exists())
        self.assertEqual(book.sources, {})

    @override_settings(EXTERNAL_ISBN_APPROVED=True)
    def test_open_library_cache_uses_exact_book(self):
        LibraryPreferences.objects.create(open_library=True)
        with patch("catalog.providers.open_library", return_value={"title": "Kaynak kitap"}) as source:
            for _ in range(2):
                self.assertEqual(self.api("api_lookup", {"isbn": ISBN}).json()["status"], "found")
            source.assert_called_once_with(ISBN)
        details = {"operation": str(uuid.uuid4()), "isbn": ISBN, "kind": "new",
                   "fields": {"title": "Düzeltilen kitap", "source": "open_library"}}
        self.assertEqual(self.api("api_record", details).status_code, 200)
        self.assertEqual(self.api("api_lookup", {"isbn": ISBN}).json()["book"]["title"], "Düzeltilen kitap")

    def test_hotspot_does_not_make_external_isbn_or_cover_requests(self):
        with patch("catalog.views.providers.lookup") as lookup, patch("catalog.views.providers.open_library_cover") as cover:
            result = self.client.post(reverse("api_lookup"), json.dumps({"isbn": "9780140328721"}),
                                      content_type="application/json", LIBRARY_PHONE_HOTSPOT="1")
            self.assertEqual(result.json()["status"], "metered")
            preview = self.client.get(reverse("cover_preview", args=["9780140328721", "123"]),
                                      LIBRARY_PHONE_HOTSPOT="1")
            self.assertEqual(preview.status_code, 404)
        lookup.assert_not_called()
        cover.assert_not_called()

    def test_csv_and_workbook_text_cells(self):
        self.manual_book(notes="=3+4", title="Şiir ve Öykü")
        csv = b"".join(self.client.get(reverse("catalog"), {"format": "csv", "q": "siir"}).streaming_content)
        self.assertTrue(csv.startswith(b"\xef\xbb\xbf"))
        self.assertIn("Şiir ve Öykü", csv.decode("utf-8"))
        self.assertIn("'=3+4", csv.decode("utf-8"))
        book = b"".join(self.client.get(reverse("catalog"), {"format": "xlsx"}).streaming_content)
        with zipfile.ZipFile(BytesIO(book)) as workbook:
            sheet = workbook.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("Şiir ve Öykü", sheet)
        self.assertIn("=3+4", sheet)
        self.assertNotIn("<f>", sheet)

    def test_cover_requires_authentication(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=Path(directory)):
            image = BytesIO()
            Image.new("RGB", (100, 200), "#2e5c4c").save(image, "PNG")
            book = self.manual_book(cover=SimpleUploadedFile("kapak.png", image.getvalue(), "image/png"))
            uri = reverse("cover", args=[book.cover_key])
            self.assertEqual(Client().get(uri).status_code, 302)
            response = self.client.get(uri)
            self.assertEqual(response.headers["Content-Type"], "image/webp")
            self.assertTrue(b"".join(response.streaming_content).startswith(b"RIFF"))
            response.close()


class InitialSetupTest(TestCase):
    @override_settings(LOCAL_BROWSER=True)
    def test_only_loopback_can_create_the_first_administrator(self):
        visitor = Client(enforce_csrf_checks=True)
        self.assertEqual(visitor.get(reverse("setup"), REMOTE_ADDR="192.0.2.50").status_code, 404)
        self.assertEqual(visitor.get(reverse("login")).url, reverse("setup"))
        visitor.get(reverse("setup"))
        setup = {"username": "ilk", "password": TEST_PASSWORD, "repeated": TEST_PASSWORD,
                 "csrfmiddlewaretoken": visitor.cookies["csrftoken"].value}
        self.assertEqual(visitor.post(reverse("setup"), setup).url, reverse("dashboard"))
        self.assertEqual(visitor.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(Client().get(reverse("setup")).url, reverse("login"))
        self.assertEqual(get_user_model().objects.filter(is_superuser=True).count(), 1)


class ProviderTLSTest(SimpleTestCase):
    def test_tls_still_verifies_with_macos_certificate_bundle(self):
        providers._tls_context.cache_clear()
        self.addCleanup(providers._tls_context.cache_clear)
        actual_context = ssl.create_default_context()
        with patch.object(providers.sys, "platform", "darwin"), patch(
            "catalog.providers.Path",
        ) as bundle, patch("catalog.providers.ssl.create_default_context", return_value=actual_context):
            bundle.return_value.is_file.return_value = True
            bundle.return_value.__str__.return_value = "/etc/ssl/cert.pem"
            with patch.object(actual_context, "load_verify_locations") as load:
                context = providers._tls_context()
                load.assert_called_once_with(cafile="/etc/ssl/cert.pem")
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
