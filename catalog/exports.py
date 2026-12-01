import csv
import tempfile

from django.http import FileResponse, StreamingHttpResponse
from django.utils import timezone
from xlsxwriter import Workbook

COLUMNS = [
    "Kopya kimliği", "Kitap", "Alt başlık", "Yazarlar", "ISBN-13", "ISBN-10", "Yayınevi",
    "Yayın tarihi", "Yayın yılı", "Baskı", "Sayfa", "Dil", "Kategoriler", "Dolap", "Raf",
    "Okunma durumu", "Ödünç durumu", "Eklenme tarihi", "Kişisel not",
]


def rows(copies):
    yield COLUMNS
    for copy in copies.iterator(chunk_size=200):
        book, shelf = copy.book, copy.shelf
        yield [
            str(copy.pk), book.title, book.subtitle,
            ", ".join(link.author.name for link in book.author_links.all()),
            book.isbn13 or "", book.isbn10, book.publisher,
            book.publication_date.isoformat() if book.publication_date else "",
            book.publication_year or "", book.edition, book.pages or "", book.language,
            ", ".join(category.name for category in book.categories.all()),
            shelf.cabinet.name if shelf else "", shelf.name if shelf else "",
            copy.get_reading_display(),
            "Gecikmiş" if copy.overdue else "Ödünçte" if copy.on_loan else "Kütüphanede",
            timezone.localtime(copy.created_at).strftime("%Y-%m-%d %H:%M"), copy.notes,
        ]


class Echo:
    def write(self, value):
        return value


def csv_safe(value):
    if isinstance(value, str):
        lead = value.lstrip()
        if value.startswith(("\t", "\r", "\n")) or lead.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
            return "'" + value
    return value


def csv_response(copies):
    def stream():
        yield "\ufeff"
        writer = csv.writer(Echo(), quoting=csv.QUOTE_ALL)
        for row in rows(copies):
            yield writer.writerow([csv_safe(value) for value in row])

    response = StreamingHttpResponse(stream(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="kutuphane.csv"'
    return response


def xlsx_response(copies):
    output = tempfile.TemporaryFile()
    try:
        with Workbook(output, {"constant_memory": True, "strings_to_formulas": False, "strings_to_urls": False}) as workbook:
            sheet = workbook.add_worksheet("Kütüphane")
            header = workbook.add_format({"bold": True, "bg_color": "#E3EFE8", "font_color": "#163F34"})
            sheet.freeze_panes(1, 2)
            sheet.set_column(0, 0, 37)
            sheet.set_column(1, 3, 30)
            sheet.set_column(4, len(COLUMNS) - 1, 20)
            last_row = 0
            for index, row in enumerate(rows(copies)):
                last_row = index
                for column, value in enumerate(row):
                    if isinstance(value, int):
                        sheet.write_number(index, column, value)
                    else:
                        sheet.write_string(index, column, value, header if index == 0 else None)
            sheet.autofilter(0, 0, last_row, len(COLUMNS) - 1)
        output.seek(0)
        return FileResponse(output, as_attachment=True, filename="kutuphane.xlsx", content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ))
    except BaseException:
        output.close()
        raise
