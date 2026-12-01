"use strict";

const storageKey = "kutuphanem-demo-v1";
const samples = [
  { title: "Küçük Prens", author: "Antoine de Saint-Exupéry", shelf: "Klasikler", read: true },
  { title: "Kürk Mantolu Madonna", author: "Sabahattin Ali", shelf: "Türk edebiyatı", lent: true },
  { title: "Dönüşüm", author: "Franz Kafka", shelf: "Klasikler", read: true },
  { title: "Bir Bilim Adamının Romanı", author: "Oğuz Atay", shelf: "Türk edebiyatı" },
  { title: "Denizler Altında Yirmi Bin Fersah", author: "Jules Verne", shelf: "Macera" },
  { title: "Sefiller", author: "Victor Hugo", shelf: "Klasikler" },
];
const byId = (id) => document.getElementById(id);
const search = byId("search");
const shelfFilter = byId("shelf-filter");
const statusFilter = byId("status-filter");
const editor = byId("editor");
const form = byId("book-form");
const fields = form.elements;
let editing = null;
let books = loadBooks();

function sampleBooks() {
  return samples.map((book, index) => ({
    id: String(index), isbn: "", read: false, lent: false, ...book,
  }));
}

function loadBooks() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (Array.isArray(saved) && saved.every(isBook)) return saved;
  } catch {
    // The sample catalog also works when browser storage is unavailable.
  }
  return sampleBooks();
}

function isBook(book) {
  return book && ["id", "title", "author", "isbn", "shelf"].every(
    (key) => typeof book[key] === "string"
  ) && ["read", "lent"].every((key) => typeof book[key] === "boolean");
}

function persist(message) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(books));
    byId("notice").textContent = message;
  } catch {
    byId("notice").textContent = "Tarayıcı deposu kullanılamıyor. Değişiklik bu oturumda geçerli.";
  }
  render();
}

function render() {
  const selectedShelf = shelfFilter.value;
  const shelves = [...new Set(books.map((book) => book.shelf).filter(Boolean))]
    .sort((left, right) => left.localeCompare(right, "tr"));

  shelfFilter.replaceChildren(new Option("Tümü", ""), ...shelves.map((shelf) => new Option(shelf)));
  shelfFilter.value = shelves.includes(selectedShelf) ? selectedShelf : "";
  byId("shelf-names").replaceChildren(...shelves.map((shelf) => new Option(shelf)));

  byId("total").textContent = books.length;
  byId("read").textContent = books.filter((book) => book.read).length;
  byId("lent").textContent = books.filter((book) => book.lent).length;

  const query = search.value.trim().toLocaleLowerCase("tr");
  const status = statusFilter.value;
  const visible = books.filter((book) => {
    const searchable = [book.title, book.author, book.isbn].join(" ").toLocaleLowerCase("tr");
    return searchable.includes(query) && (!shelfFilter.value || book.shelf === shelfFilter.value)
      && (!status || (status === "unread" ? !book.read : book[status]));
  });

  byId("books").replaceChildren(...visible.map(createCard));
  byId("empty").hidden = visible.length > 0;
  byId("result-count").textContent = visible.length + " kitap";
}

function createCard(book, index) {
  const card = byId("book-card").content.firstElementChild.cloneNode(true);
  const tone = ["tone-a", "tone-b", "tone-c", "tone-d"][index % 4];
  card.querySelector(".cover-design").classList.add(tone);
  card.querySelector(".cover-design span").textContent = book.title;
  card.querySelector(".card-meta strong").textContent = book.title;
  card.querySelector(".card-meta small").textContent = [book.author, book.isbn].filter(Boolean).join(" · ");
  card.querySelector(".card-footer small").textContent = [
    book.shelf || "Raf belirtilmedi", book.read ? "Okundu" : "Okunmadı", book.lent ? "Ödünçte" : "",
  ].filter(Boolean).join(" · ");
  const edit = card.querySelector("button");
  edit.setAttribute("aria-label", book.title + " kitabını düzenle");
  edit.addEventListener("click", () => openEditor(book));
  return card;
}

function openEditor(book = null) {
  editing = book;
  form.reset();
  byId("editor-title").textContent = book ? "Kitabı düzenle" : "Kitap ekle";
  byId("remove").hidden = !book;
  for (const key of ["title", "author", "isbn", "shelf"]) fields[key].value = book?.[key] ?? "";
  fields.read.checked = book?.read ?? false;
  fields.lent.checked = book?.lent ?? false;
  editor.showModal();
  fields.title.focus();
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const title = fields.title.value.trim();
  if (!title) {
    fields.title.setCustomValidity("Kitap başlığını girin.");
    fields.title.reportValidity();
    return;
  }
  const book = {
    id: editing?.id ?? crypto.randomUUID(),
    title,
    author: fields.author.value.trim(),
    isbn: fields.isbn.value.trim(),
    shelf: fields.shelf.value.trim(),
    read: fields.read.checked,
    lent: fields.lent.checked,
  };
  books = editing ? books.map((item) => item.id === editing.id ? book : item) : [book, ...books];
  editor.close();
  if (!editing) {
    search.value = shelfFilter.value = statusFilter.value = "";
  }
  persist("Kitap kaydedildi.");
  byId("add").focus();
});

fields.title.addEventListener("input", () => fields.title.setCustomValidity(""));
editor.addEventListener("close", () => fields.title.setCustomValidity(""));
byId("add").addEventListener("click", () => openEditor());
byId("cancel").addEventListener("click", () => editor.close());
byId("remove").addEventListener("click", () => {
  if (!editing || !confirm("Bu kitabı demo koleksiyonundan silmek istiyor musun?")) return;
  books = books.filter((book) => book.id !== editing.id);
  editor.close();
  persist("Kitap silindi.");
  byId("add").focus();
});
byId("reset").addEventListener("click", () => {
  if (!confirm("Tarayıcıdaki değişiklikleri silip örnek koleksiyona dönmek istiyor musun?")) return;
  books = sampleBooks();
  search.value = shelfFilter.value = statusFilter.value = "";
  persist("Örnek koleksiyon geri yüklendi.");
});
search.addEventListener("input", render);
[shelfFilter, statusFilter].forEach((element) => element.addEventListener("change", render));
render();
