import sqlite3

from django.contrib import messages
from django.http import FileResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import storage


def backups(request):
    return render(request, "backups.html", {
        "history": storage.history(), "last_run": storage.last_run(),
        "external": bool(storage.settings.EXTERNAL_BACKUP_PATH),
    })


@require_POST
def create(request):
    try:
        storage.backup()
        messages.success(request, "Yedek oluşturuldu ve doğrulandı.")
    except storage.BackupError as exc:
        messages.error(request, f"Yedekleme tamamlanamadı. {exc}")
    return redirect("backups")


@require_POST
def verify(request, identifier):
    try:
        storage.verify_backup(identifier)
        messages.success(request, "Veritabanı ve kapak bütünlüğü doğrulandı.")
    except (storage.BackupError, OSError, sqlite3.Error, ValueError):
        messages.error(request, "Yedek doğrulanamadı.")
    return redirect("backups")


def download(request, identifier):
    try:
        file = storage.bundle_backup(identifier)
    except (storage.BackupError, OSError, sqlite3.Error, ValueError):
        messages.error(request, "Yedek indirilemedi.")
        return redirect("backups")
    return FileResponse(file, as_attachment=True, filename=f"kutuphane-{identifier}.zip",
                        content_type="application/zip")


def restore(request, identifier):
    if request.method == "POST":
        browser_demo = getattr(request, "browser_demo", False)
        confirmed = request.POST.get("confirm") == "GERİ YÜKLE"
        if not confirmed or (not browser_demo and not request.user.check_password(request.POST.get("password", ""))):
            error = ("Onay metnini kontrol edin." if browser_demo else
                     "Yönetici parolasını ve onay metnini kontrol edin.")
            return render(request, "restore.html", {"identifier": identifier, "error": error}, status=400)
        try:
            storage.restore(identifier, maintenance_locked=True)
        except (storage.BackupError, OSError, sqlite3.Error, ValueError) as exc:
            return render(request, "restore.html", {"identifier": identifier,
                          "error": f"Geri yükleme tamamlanamadı. {exc}"}, status=409)
        if browser_demo:
            return redirect("backups")
        response = redirect(reverse("login") + "?restore=1")
        response.delete_cookie(storage.settings.SESSION_COOKIE_NAME, samesite="Strict")
        return response
    return render(request, "restore.html", {"identifier": identifier})
