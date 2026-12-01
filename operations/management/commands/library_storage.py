from pathlib import Path
import sqlite3

from django.core.management.base import BaseCommand, CommandError

from operations import storage


class Command(BaseCommand):
    help = "Depolamayı, yedeklemeyi ve geri yüklemeyi yönetir."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["init", "backup", "daily", "verify", "import", "restore"])
        parser.add_argument("value", nargs="?")

    def handle(self, action, value, **options):
        try:
            if action == "init":
                storage.init_storage()
                return
            if action in {"backup", "daily"}:
                result = storage.backup(daily=action == "daily")
            else:
                if not value:
                    raise CommandError("Bir yedek kimliği veya arşiv yolu gerekli.")
                if action == "verify":
                    result = storage.verify_backup(value)
                elif action == "import":
                    result = storage.import_bundle(Path(value))
                else:
                    result = storage.restore(value)
            self.stdout.write(result["id"])
        except (storage.BackupError, sqlite3.Error, OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
