from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Tek yönetici oluşturur veya mevcut yöneticinin parolasını değiştirir."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--reset", action="store_true")

    def handle(self, username, reset, **options):
        if not username or len(username) > 150:
            raise CommandError("Kullanıcı adı 1–150 karakter olmalı.")
        users = get_user_model().objects
        existing = users.filter(is_superuser=True).first()
        if existing and (not reset or existing.username != username):
            raise CommandError("Yönetici zaten var. Parola değişikliği için aynı adla --reset kullanın.")
        if reset and not existing:
            raise CommandError("Önce yönetici oluşturun.")
        user = existing or users.model(username=username, is_staff=True, is_superuser=True)
        password = getpass("Yönetici parolası: ")
        if password != getpass("Yönetici parolası (tekrar): "):
            raise CommandError("Parolalar eşleşmedi.")
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        with transaction.atomic():
            if not existing and users.filter(is_superuser=True).exists():
                raise CommandError("Bir yönetici zaten oluşturuldu.")
            user.set_password(password)
            user.save()
            if reset:
                Session.objects.all().delete()
        self.stdout.write(self.style.SUCCESS("Yönetici hesabı hazır."))
