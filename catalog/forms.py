from django import forms
from django.utils import timezone

from .isbn import normalize_isbn
from .models import Book, Cabinet, Category, Copy, Loan, Shelf
from .text import split_names, turkish_lower


class BookForm(forms.ModelForm):
    isbn = forms.CharField(label="ISBN", max_length=40, required=False)
    authors_text = forms.CharField(label="Yazarlar", max_length=1300, required=False,
                                   help_text="Yazar adlarını virgülle ayırın.")
    categories_text = forms.CharField(label="Kategoriler", max_length=1000, required=False,
                                      help_text="Kategori adlarını virgülle ayırın.")
    cover = forms.FileField(label="Yerel kapak yükle", required=False,
                            widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
    remove_cover = forms.BooleanField(label="Mevcut kapağı kaldır", required=False)
    revision = forms.IntegerField(widget=forms.HiddenInput, required=False, min_value=1)

    class Meta:
        model = Book
        fields = ["title", "subtitle", "isbn", "authors_text", "publisher", "publication_date",
                  "publication_year", "edition", "pages", "language", "categories_text",
                  "description", "cover", "remove_cover", "revision"]
        widgets = {"publication_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "description": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["pages"].min_value = 1
        self.fields["publication_year"].min_value = 1
        self.fields["publication_year"].max_value = 9999
        if self.instance.pk:
            self.initial.update(
                isbn=self.instance.isbn13, revision=self.instance.revision,
                authors_text=", ".join(item.author.name for item in self.instance.author_links.select_related("author")),
                categories_text=", ".join(self.instance.categories.values_list("name", flat=True)),
            )

    def clean_pages(self):
        pages = self.cleaned_data["pages"]
        if pages is not None and not 1 <= pages <= 2_147_483_647:
            raise forms.ValidationError("Geçerli bir sayfa sayısı girin.")
        return pages

    def clean_publication_year(self):
        year = self.cleaned_data["publication_year"]
        if year is not None and not 1 <= year <= 9999:
            raise forms.ValidationError("Yayın yılı 1 ile 9999 arasında olmalı.")
        return year

    def clean_isbn(self):
        canonical, isbn10 = normalize_isbn(self.cleaned_data["isbn"])
        existing = Book.objects.filter(isbn13=canonical).exclude(pk=self.instance.pk) if canonical else Book.objects.none()
        if existing.exists():
            raise forms.ValidationError("Bu ISBN kayıtlı. Kitap detayından fiziksel kopya ekleyin.")
        return canonical, isbn10

    def _names(self, field):
        names = split_names(self.cleaned_data[field])
        if len(names) > 30 or any(len(name) > 160 for name in names):
            raise forms.ValidationError("En fazla 30 ad, her ad için en fazla 160 karakter girin.")
        return list({turkish_lower(name): name for name in names}.values())

    def clean_authors_text(self):
        return self._names("authors_text")

    def clean_categories_text(self):
        return self._names("categories_text")

    def clean(self):
        data = super().clean()
        date, year = data.get("publication_date"), data.get("publication_year")
        if date and year and date.year != year:
            self.add_error("publication_year", "Yıl, yayın tarihiyle eşleşmeli.")
        return data


class CopyForm(forms.ModelForm):
    class Meta:
        model = Copy
        fields = ["shelf", "reading", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["shelf"].queryset = Shelf.objects.select_related("cabinet")
        self.fields["shelf"].empty_label = "Konum atanmamış"


class LoanForm(forms.ModelForm):
    class Meta:
        model = Loan
        fields = ["borrower", "lent_on", "due_on", "notes"]
        widgets = {field: forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
                   for field in ("lent_on", "due_on")}
        widgets["notes"] = forms.Textarea(attrs={"rows": 3})

    def clean_lent_on(self):
        value = self.cleaned_data["lent_on"]
        if value > timezone.localdate():
            raise forms.ValidationError("Verilme tarihi gelecekte olamaz.")
        return value

    def clean(self):
        data = super().clean()
        end, start = data.get("due_on"), data.get("lent_on")
        if end and start and end < start:
            self.add_error("due_on", "Beklenen iade tarihi verilme tarihinden önce olamaz.")
        return data


class ReturnForm(forms.Form):
    returned_on = forms.DateField(label="İade tarihi", initial=timezone.localdate,
                                  widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))


class NameForm(forms.Form):
    name = forms.CharField(label="Ad", max_length=160)


class PreferencesForm(forms.Form):
    open_library = forms.BooleanField(label="Open Library sorguları", required=False)
    google_books = forms.BooleanField(label="Google Books sorguları", required=False)


class Filters(forms.Form):
    q = forms.CharField(label="Arama", max_length=140, required=False)
    publisher = forms.CharField(label="Yayınevi", max_length=160, required=False)
    category = forms.ModelChoiceField(label="Kategori", queryset=Category.objects.all(), required=False)
    year = forms.IntegerField(label="Yayın yılı", min_value=1, max_value=9999, required=False)
    language = forms.CharField(label="Dil", max_length=60, required=False)
    cabinet = forms.ModelChoiceField(label="Dolap", queryset=Cabinet.objects.all(), required=False)
    shelf = forms.ModelChoiceField(label="Raf", queryset=Shelf.objects.select_related("cabinet"), required=False)
    reading = forms.ChoiceField(label="Okunma durumu", choices=[("", "Tümü"), *Copy.Reading.choices], required=False)
    loan = forms.ChoiceField(label="Ödünç durumu", choices=[
        ("", "Tümü"), ("active", "Ödünçte"), ("overdue", "Gecikmiş"), ("available", "Kütüphanede"),
    ], required=False)
    after = forms.DateField(label="Eklenme başlangıcı", required=False,
                           widget=forms.DateInput(attrs={"type": "date"}))
    before = forms.DateField(label="Eklenme bitişi", required=False,
                            widget=forms.DateInput(attrs={"type": "date"}))
    sort = forms.ChoiceField(label="Sıralama", choices=[
        ("title", "Kitap adı"), ("new", "Son eklenen"), ("author", "Yazar"),
        ("published", "Yayın tarihi"),
    ], required=False)

    def clean(self):
        data = super().clean()
        if data.get("after") and data.get("before") and data["after"] > data["before"]:
            self.add_error("before", "Bitiş tarihi başlangıçtan önce olamaz.")
        return data
