import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from django.conf import settings


class DiskStorageTest(TestCase):
    def test_daily_backup_real_cover_and_restoration(self):
        with TemporaryDirectory(prefix="kutuphane-backup-test-") as location:
            env = {
                **os.environ, "LIBRARY_HOME": location, "LIBRARY_MODE": "development",
                "LIBRARY_CONFIG": "", "DJANGO_SETTINGS_MODULE": "kutuphane.settings",
            }

            def cli(*args, success=True):
                result = subprocess.run(
                    [sys.executable, str(settings.BASE_DIR / "manage.py"), *args],
                    env=env, capture_output=True, text=True, check=False, timeout=20,
                )
                self.assertEqual(result.returncode, 0 if success else 1, result.stdout + result.stderr)
                return result.stdout.strip()

            cli("library_storage", "init")
            cli("migrate", "--noinput", "--verbosity=0")
            cli("shell", "-c", """
from io import BytesIO
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from catalog.library import store_cover
from catalog.models import Book, Copy
image = BytesIO()
Image.new("RGB", (100, 200), "#375e50").save(image, "PNG")
key = store_cover(SimpleUploadedFile("kapak.png", image.getvalue()))
Copy.objects.create(book=Book.objects.create(title="Yedekli kitap", cover_key=key))
""")
            daily = cli("library_storage", "daily")
            self.assertEqual(cli("library_storage", "daily"), daily)
            self.assertEqual(cli("library_storage", "verify", daily), daily)
            cli("shell", "-c", """
from pathlib import Path
from django.conf import settings
from operations.storage import bundle_backup
from shutil import copyfileobj
with bundle_backup(%r) as exported, (settings.DATA_HOME / "harici-aktarim.zip").open("wb") as out:
    copyfileobj(exported, out)
""" % daily)

            cli("shell", "-c", """
from catalog.models import Book, Copy
Copy.objects.create(book=Book.objects.create(title="Sonradan eklenen"))
""")
            safety = cli("library_storage", "restore", daily)
            self.assertNotEqual(daily, safety)
            self.assertEqual(cli("library_storage", "verify", safety), safety)
            cli("shell", "-c", """
from catalog.models import Book, Copy
from catalog.library import cover_path
book = Book.objects.get(title="Yedekli kitap")
assert cover_path(book.cover_key).is_file()
assert Copy.objects.count() == 1
assert not Book.objects.filter(title="Sonradan eklenen").exists()
""")
            local_snapshot = Path(location) / "backups" / "snapshots" / daily
            database = local_snapshot / "library.sqlite3"
            with database.open("ab") as file:
                file.write(b"damaged")
            cli("library_storage", "verify", daily, success=False)
            cli("library_storage", "restore", daily, success=False)
            cli("shell", "-c", "from catalog.models import Copy; assert Copy.objects.count() == 1")

            (local_snapshot / "manifest.json").unlink()
            database.unlink()
            local_snapshot.rmdir()
            imported = cli("library_storage", "import", str(Path(location) / "harici-aktarim.zip"))
            self.assertEqual(imported, daily)
            self.assertEqual(cli("library_storage", "verify", daily), daily)
