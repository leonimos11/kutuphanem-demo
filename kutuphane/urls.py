from django.shortcuts import render
from django.urls import path, register_converter

from accounts import views as accounts
from catalog import views as library
from operations import views as ops


class CoverConverter:
    regex = "[0-9a-f]{64}"

    def to_python(self, value):
        return value

    def to_url(self, value):
        return value


register_converter(CoverConverter, "cover")
urlpatterns = [
    path("", library.dashboard, name="dashboard"),
    path("giris/", accounts.sign_in, name="login"),
    path("ilk-kurulum/", accounts.setup, name="setup"),
    path("yerel-api/canli/", accounts.browser_lease, name="browser_lease"),
    path("cikis/", accounts.sign_out, name="logout"),
    path("kitaplar/", library.catalog, name="catalog"),
    path("kitap/<int:pk>/", library.book_detail, name="book"),
    path("kitap/<int:pk>/duzenle/", library.manual, name="edit_book"),
    path("kitap/<int:book_pk>/kopya/", library.copy_form_view, name="add_copy"),
    path("kopya/<uuid:copy_pk>/duzenle/", library.copy_form_view, name="edit_copy"),
    path("kopya/<uuid:pk>/arsiv/", library.archive, name="archive_copy"),
    path("ekle/manuel/", library.manual, name="manual"),
    path("ekle/barkod/", library.scan, name="scan"),
    path("bekleme/", library.pending, name="pending"),
    path("bekleme/<int:pk>/kaldir/", library.remove_pending, name="remove_pending"),
    path("konumlar/", library.locations, name="locations"),
    path("konumlar/<str:kind>/ekle/", library.location_form, name="add_location"),
    path("konumlar/<str:kind>/<int:pk>/", library.location_form, name="edit_location"),
    path("odunc/", library.loans, name="loans"),
    path("odunc/ver/<uuid:pk>/", library.give_loan, name="give_loan"),
    path("odunc/iade/<int:pk>/", library.return_loan, name="return_loan"),
    path("istatistikler/", library.stats, name="statistics"),
    path("ayarlar/", library.preferences, name="preferences"),
    path("kapak/<cover:key>/", library.cover, name="cover"),
    path("kapak-onizleme/<str:isbn>/<str:cover_id>/", library.cover_preview, name="cover_preview"),
    path("yerel-api/isbn/", library.api_lookup, name="api_lookup"),
    path("yerel-api/kayit/", library.api_record, name="api_record"),
    path("yerel-api/geri-al/<uuid:pk>/", library.api_undo, name="api_undo"),
    path("yedekler/", ops.backups, name="backups"),
    path("yedekler/olustur/", ops.create, name="backup_create"),
    path("yedekler/<str:identifier>/dogrula/", ops.verify, name="backup_verify"),
    path("yedekler/<str:identifier>/indir/", ops.download, name="backup_download"),
    path("yedekler/<str:identifier>/geri-yukle/", ops.restore, name="backup_restore"),
]


def handler404(request, exception):
    return render(request, "error.html", {"title": "Sayfa bulunamadı",
                  "detail": "Adres değişmiş veya kayıt kaldırılmış olabilir."}, status=404)


def handler500(request):
    return render(request, "error.html", {"title": "İşlem tamamlanamadı",
                  "detail": "Biraz sonra tekrar deneyin."}, status=500)
