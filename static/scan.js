import {CameraScanner} from "./scan-camera.js?v=4";

const app = document.querySelector("#scan-app");
const $ = (id) => document.getElementById(id);
const serial = app.dataset.serial === "1";
const fields = $("scan-book");
const isbnInput = $("isbn");
const shelf = $("shelf");
const status = $("scan-status");
const csrf = document.querySelector("#isbn-form [name=csrfmiddlewaretoken]").value;
const zeroId = "00000000-0000-0000-0000-000000000000";
let current, audio, recentBarcode, lastBarcodeAt, sessionId;
let fetching = false, sending = false;
let queueReady = false, recording = false, sendAgain = false;
let recoverOperation = null;

function note(text, tone = "") {
  status.textContent = text;
  status.className = "notice " + tone;
}

function storeValue(store, key, fallback) {
  try { return store.getItem(key) ?? fallback; }
  catch { return fallback; }
}

function remember(store, key, value) {
  try { store.setItem(key, value); }
  catch { /* optional preference */ }
}

const storedSession = storeValue(sessionStorage, "library-scanning-session", "");
sessionId = storedSession || crypto.randomUUID();
remember(sessionStorage, "library-scanning-session", sessionId);
const retainedShelf = storeValue(localStorage, "library-scan-shelf", "");
if (Array.from(shelf.options).some((option) => option.value === retainedShelf)) shelf.value = retainedShelf;
shelf.addEventListener("change", () => remember(localStorage, "library-scan-shelf", shelf.value));

const database = new Promise((resolve, reject) => {
  const request = indexedDB.open("kutuphanem-scan", 1);
  request.onupgradeneeded = () => {
    request.result.createObjectStore("queue", {keyPath: "operation"});
    request.result.createObjectStore("recent", {keyPath: "operation"});
  };
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});

async function useStore(name, mode, callback) {
  const connection = await database;
  return new Promise((resolve, reject) => {
    const transaction = connection.transaction(name, mode);
    const request = callback(transaction.objectStore(name));
    transaction.oncomplete = () => resolve(request.result);
    transaction.onabort = () => reject(transaction.error ?? new Error("Taslak kaydedilemedi."));
    transaction.onerror = () => reject(transaction.error);
  });
}

const all = (name) => useStore(name, "readonly", (store) => store.getAll());
const put = (name, value) => useStore(name, "readwrite", (store) => store.put(value));
const drop = (name, key) => useStore(name, "readwrite", (store) => store.delete(key));

async function confirmed(item, result) {
  if (!queueReady) return;
  const connection = await database;
  return new Promise((resolve, reject) => {
    const transaction = connection.transaction(["queue", "recent"], "readwrite");
    transaction.objectStore("queue").delete(item.operation);
    if (result.copy) {
      transaction.objectStore("recent").put({...result, session: item.session, time: Date.now()});
    }
    transaction.oncomplete = resolve;
    transaction.onabort = () => reject(transaction.error);
  });
}

function make(tag, content) {
  const element = document.createElement(tag);
  element.textContent = content;
  return element;
}

async function updateLists() {
  if (!queueReady) return;
  const [queue, history] = await Promise.all([all("queue"), all("recent")]);
  queue.sort((first, second) => first.time - second.time);
  const recent = history.filter((item) => item.session === sessionId).sort((first, second) => second.time - first.time);
  $("scan-count").textContent = recent.length;
  $("queue-count").textContent = queue.length;
  $("retry-queue").hidden = !queue.some((item) => !item.rejected);
  const blocked = queue.filter((item) => item.rejected);
  if (blocked.length === 0) $("blocked-list").replaceChildren();
  else $("blocked-list").replaceChildren(...blocked.map((item) => {
    const entry = make("li", "");
    const text = make("span", item.isbn + " · " + item.rejected);
    const button = make("button", "İncele");
    button.className = "quiet";
    button.type = "button";
    button.addEventListener("click", () => recover(item));
    entry.append(text, button);
    return entry;
  }));
  $("scan-recent").replaceChildren(...recent.slice(0, 8).map((item) => {
    const entry = make("li", "");
    const link = make("a", item.title);
    link.href = item.url;
    const button = make("button", "Geri al");
    button.className = "quiet";
    button.type = "button";
    button.addEventListener("click", () => undo(item));
    entry.append(link, button);
    return entry;
  }));
}

async function post(url, body) {
  const response = await fetch(url, {
    method: "POST", credentials: "same-origin", cache: "no-store", redirect: "manual",
    headers: {"Content-Type": "application/json", "X-CSRFToken": csrf},
    body: JSON.stringify(body),
  });
  if (response.type === "opaqueredirect" || response.status === 403) {
    const error = new Error("Oturumunuzu yenileyip bekleyen kayıtları gönderin.");
    error.retry = true;
    throw error;
  }
  if (!response.headers.get("content-type")?.includes("application/json")) {
    const error = new Error("Mac geçici olarak yanıt vermiyor.");
    error.retry = true;
    throw error;
  }
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "İşlem tamamlanamadı.");
    error.rejected = response.status === 400 || response.status === 409;
    throw error;
  }
  return data;
}

async function flush() {
  if (!queueReady) return;
  if (sending) {
    sendAgain = true;
    return;
  }
  sending = true;
  try {
    const queue = (await all("queue")).sort((first, second) => first.time - second.time);
    for (const item of queue.filter((value) => !value.rejected)) {
      try {
        const result = await post(app.dataset.record, item);
        await confirmed(item, result);
        note(result.kind === "pending" ? "Bekleme listesine kaydedildi." : "Mac’e kaydedildi · " + result.title, "success");
        if (result.copy) beep(880);
      } catch (error) {
        if (error.rejected) {
          await put("queue", {...item, rejected: error.message});
          note(error.message, "error");
          beep(270);
        } else {
          note(error.retry ? error.message : "Bağlantı kesildi. Taslak cihazda bekliyor.", "warm");
          break;
        }
      }
    }
    await updateLists();
  } catch {
    note("Cihazdaki kayıt kuyruğu okunamadı. Sayfayı yenileyip tekrar deneyin.", "error");
  } finally {
    sending = false;
    if (sendAgain) {
      sendAgain = false;
      void flush();
    }
  }
}

async function undo(item) {
  if (!window.confirm(item.title + " kopyası arşivlensin mi?")) return;
  try {
    await post(app.dataset.undo.replace(zeroId, item.operation), {});
    await drop("recent", item.operation);
    await updateLists();
    note("Kopya arşive alındı.", "success");
  } catch (error) {
    note(error.message || "Geri alma tamamlanamadı.", "error");
  }
}

function beep(frequency) {
  if (!$("scan-sound")?.checked || audio?.state !== "running") return;
  const now = audio.currentTime;
  const oscillator = audio.createOscillator();
  const gain = audio.createGain();
  oscillator.frequency.value = frequency;
  gain.gain.setValueAtTime(0.05, now);
  gain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
  oscillator.connect(gain).connect(audio.destination);
  oscillator.start(now);
  oscillator.stop(now + 0.16);
}

$("scan-sound")?.addEventListener("change", async (event) => {
  if (!event.target.checked) return;
  try {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) throw new Error();
    audio ??= new Context();
    await audio.resume();
    beep(660);
  } catch { note("Bu tarayıcıda ses etkinleştirilemedi.", "warm"); }
});

function reset() {
  current = null;
  recoverOperation = null;
  fields.reset();
  fields.hidden = true;
  $("known-book").hidden = true;
  $("preview-source").hidden = true;
  $("defer-book").hidden = true;
  $("clear-book").hidden = true;
  isbnInput.value = "";
}

function normalized(value) {
  const code = value.replace(/[\s\-‐‑–]/g, "").toUpperCase();
  if (/^[0-9]{9}[0-9X]$/.test(code)) {
    const total = Array.from(code).reduce((sum, letter, index) =>
      sum + (letter === "X" ? 10 : Number(letter)) * (10 - index), 0);
    if (total % 11 === 0) {
      const prefix = "978" + code.slice(0, 9);
      return prefix + check13(prefix);
    }
  }
  if (/^97[89][0-9]{10}$/.test(code) && !code.startsWith("9790") &&
      check13(code.slice(0, 12)) === Number(code[12])) return code;
  return "";
}

function check13(prefix) {
  const total = Array.from(prefix).reduce((sum, digit, index) => sum + Number(digit) * (index % 2 ? 3 : 1), 0);
  return (10 - total % 10) % 10;
}

function applyPreview(data) {
  const container = $("preview-source");
  container.replaceChildren(make("strong", data.provider));
  if (data.preview_only) {
    const details = data.data;
    const authors = details.authors?.join(", ");
    const values = [details.title, details.subtitle, authors, details.publisher,
      details.publication_date || details.publication_year, details.pages ? details.pages + " sayfa" : "",
      details.language, details.categories?.join(", "), details.description].filter(Boolean);
    for (const value of values) container.append(make("p", value));
  } else {
    const cover = data.data.cover_id;
    if (cover) {
      const image = make("img", "");
      image.alt = "Open Library kapak önerisi";
      image.loading = "lazy";
      image.src = "/kapak-onizleme/" + data.isbn + "/" + cover + "/";
      image.addEventListener("error", () => image.remove());
      container.append(image);
    }
    prefill({
      ...data.data, authors_text: data.data.authors?.join(", "),
      categories_text: data.data.categories?.join(", "),
    });
    current.source = "open_library";
  }
  container.hidden = false;
}

function prefill(data) {
  for (const item of fields.elements) {
    if (item.name && data[item.name] !== undefined && data[item.name] !== null) item.value = data[item.name];
  }
}

async function lookup(value, source = "manual") {
  const fromCamera = source === "live";
  const detected = source === "manual" ? "" : "ISBN okundu. ";
  if (fetching) return;
  const isbn = normalized(value);
  if (!isbn) {
    if (!fromCamera) note("Geçerli bir kitap ISBN’i girin.", "error");
    return;
  }
  if (current && current.isbn !== isbn && !window.confirm("Açık taslağı bırakıp yeni ISBN sorgulansın mı?")) return;
  const isRetry = current?.isbn === isbn;
  if (isRetry && (fromCamera || current.status === "local" || current.status === "found")) return;
  const draft = isRetry && !fields.hidden
    ? Object.fromEntries(Array.from(new FormData(fields)).filter(([, value]) => value.trim()))
    : null;
  fetching = true;
  reset();
  isbnInput.value = isbn;
  note(detected + "Kitap sorgulanıyor…");
  try {
    const result = await post(app.dataset.lookup, {isbn});
    current = result;
    $("clear-book").hidden = false;
    if (result.status === "local") {
      $("known-book").hidden = false;
      $("known-link").href = result.book.url;
      note(result.book.title + " · " + result.book.copies + " fiziksel kopya kayıtlı.");
      return;
    }
    fields.hidden = false;
    $("defer-book").hidden = false;
    if (result.status === "found") {
      applyPreview(result);
      note("Bulunan bilgileri kontrol edip kaydedin.");
    } else {
      const info = {disabled: "Harici sorgular kapalı.", missing: "Kitap bilgisi bulunamadı.",
        metered: "Hotspot’ta mobil veri tasarrufu için yalnızca yerel katalog arandı.",
        unavailable: "Kitap kaynağına şu anda ulaşılamıyor."};
      note((info[result.status] || "") + " Bilgileri girin veya bekleme listesine alın.", "warm");
    }
  } catch (error) {
    current = {isbn, status: "unavailable"};
    fields.hidden = false;
    $("defer-book").hidden = false;
    $("clear-book").hidden = false;
    note(detected + (error.retry ? error.message : "Mac’e ulaşılamıyor. Taslağı cihazda saklayabilirsiniz."), "warm");
  } finally {
    if (draft && !fields.hidden) prefill(draft);
    fetching = false;
  }
}

async function recover(item) {
  if (current && !window.confirm("Açık taramayı bekleyen kayıtla değiştir?")) return;
  reset();
  shelf.value = item.shelf || "";
  await lookup(item.isbn);
  if (current && !fields.hidden) {
    prefill(item.fields);
    current.source = item.fields.source;
  }
  recoverOperation = item.operation;
}

async function record(kind) {
  if (!current || fetching || recording) return;
  recording = true;
  const data = kind === "new" ? Object.fromEntries(new FormData(fields)) : {};
  if (kind === "new" && current.source) data.source = current.source;
  const item = {
    operation: crypto.randomUUID(), kind, isbn: current.isbn, shelf: shelf.value,
    fields: data, session: sessionId, time: Date.now(),
  };
  try {
    if (queueReady) {
      await put("queue", item);
      if (recoverOperation) await drop("queue", recoverOperation);
      reset();
      note("Cihaza alındı. Mac’e gönderiliyor…");
      await updateLists();
      await flush();
    } else {
      const result = await post(app.dataset.record, item);
      reset();
      note(result.copy ? "Mac’e kaydedildi · " + result.title : "Bekleme listesine kaydedildi.", "success");
      if (result.copy) beep(880);
    }
  } catch (error) {
    note(error.message || "Kayıt tamamlanamadı. Bu sayfayı açık tutup tekrar deneyin.", "error");
    beep(270);
    return;
  } finally { recording = false; }
  if (!serial) stopCamera();
}

$("isbn-form").addEventListener("submit", (event) => {
  event.preventDefault();
  lookup(isbnInput.value);
});
fields.addEventListener("submit", (event) => {
  event.preventDefault();
  record("new");
});
$("add-copy").addEventListener("click", () => record("copy"));
$("defer-book").addEventListener("click", () => record("pending"));
$("clear-book").addEventListener("click", () => {
  reset();
  note("Yeni barkodu okutabilir veya ISBN girebilirsiniz.");
});
$("retry-queue").addEventListener("click", flush);
window.addEventListener("online", flush);

function onCodes(codes, live) {
  const isbn = codes.map(normalized).find(Boolean);
  if (!isbn) {
    if (live && Date.now() - lastBarcodeAt > 700) recentBarcode = "";
    return false;
  }
  if (!live) {
    void lookup(isbn, "photo");
    return true;
  }
  const repeated = recentBarcode === isbn;
  recentBarcode = isbn;
  lastBarcodeAt = Date.now();
  if (!repeated) void lookup(isbn, "live");
  return true;
}

const camera = new CameraScanner({
  video: $("preview"), placeholder: $("video-placeholder"), mask: $("video-mask"),
  start: $("start-camera"), stop: $("stop-camera"), controls: $("camera-controls"),
  lens: $("camera-lens"), lensWrap: $("camera-lens-wrap"), zoom: $("camera-zoom"),
  focus: $("camera-focus"), shot: $("camera-shot"), torch: $("camera-torch"), help: $("camera-help"), photo: $("camera-photo"),
}, {workerUrl: app.dataset.worker, busy: () => current || fetching, read: onCodes, note});

function stopCamera() {
  camera.stop();
}

window.addEventListener("pagehide", stopCamera);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) stopCamera();
  else flush();
});

database.then(async () => {
  queueReady = true;
  const history = await all("recent");
  const cutoff = Date.now() - 30 * 86400 * 1000;
  await Promise.all(history.filter((item) => item.time < cutoff).map((item) => drop("recent", item.operation)));
  await updateLists();
  await flush();
}).catch(() => note("Cihazdaki taslak deposu kullanılamıyor. İşlemleri doğrularken Mac bağlantısını açık tutun.", "warm"));
