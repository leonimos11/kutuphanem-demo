export function liveCrop(width, height, viewportWidth, viewportHeight, zoom, wide) {
  const cover = Math.max(viewportWidth / width, viewportHeight / height);
  const visibleWidth = Math.min(width, viewportWidth / cover / zoom);
  const visibleHeight = Math.min(height, viewportHeight / cover / zoom);
  const cropWidth = visibleWidth * (wide ? 1 : 0.96);
  const cropHeight = visibleHeight * (wide ? 1 : 0.70);
  return [(width - cropWidth) / 2, (height - cropHeight) / 2, cropWidth, cropHeight];
}

export function liveRegion(width, height, viewportWidth, viewportHeight, zoom, tick) {
  if (tick % 3 === 2) return [0, 0, width, height];
  return liveCrop(width, height, viewportWidth, viewportHeight, zoom, tick % 3 === 1);
}

export function focusPoint(width, height, viewportWidth, viewportHeight, zoom, x, y) {
  const [left, top, cropWidth, cropHeight] = liveCrop(width, height, viewportWidth, viewportHeight, zoom, true);
  const limit = (value) => Math.max(0, Math.min(1, value));
  return {
    x: (left + limit(x) * cropWidth) / width,
    y: (top + limit(y) * cropHeight) / height,
  };
}

function workerReader(url) {
  const native = new Worker(url);
  let pending;
  let closed = false;

  function finish(error, codes) {
    if (!pending) return;
    const result = pending;
    pending = undefined;
    clearTimeout(result.timer);
    if (error) result.reject(error);
    else result.resolve(codes);
  }

  function close() {
    closed = true;
    native.terminate();
    finish(new Error("Okuyucu durduruldu."));
  }

  native.addEventListener("message", ({data}) => {
    finish(Array.isArray(data.codes) ? null : new Error("Okuma tamamlanamadı."), data.codes);
  });
  native.addEventListener("error", close);
  native.addEventListener("messageerror", close);

  return {
    close,
    read(frame, mode = "photo") {
      return new Promise((resolve, reject) => {
        if (closed || pending) {
          reject(new Error("Okuyucu hazır değil."));
          return;
        }
        pending = {resolve, reject, timer: setTimeout(close, 6000)};
        const {width, height, data} = frame;
        try {
          native.postMessage({width, height, data, mode}, [data.buffer]);
        } catch (error) {
          finish(error);
        }
      });
    },
  };
}

export function cameraCapabilities(track) {
  const caps = track.getCapabilities?.() || {};
  const modes = caps.focusMode || [];
  const zoom = caps.zoom;
  return {
    continuous: modes.includes("continuous"),
    singleShot: modes.includes("single-shot"),
    zoom: Number.isFinite(zoom?.min) && Number.isFinite(zoom?.max) && zoom.max > zoom.min ? zoom : null,
    torch: caps.torch === true || Array.isArray(caps.torch) && caps.torch.includes(true),
  };
}

export function steppedZoom(desired, range) {
  const bounded = Math.max(range.min, Math.min(range.max, desired));
  if (!Number.isFinite(range.step) || range.step <= 0) return bounded;
  const index = Math.floor((bounded - range.min) / range.step + 1e-8);
  return Math.min(range.max, range.min + index * range.step);
}

function photoImage(file) {
  if (typeof createImageBitmap === "function") {
    return createImageBitmap(file).then((image) => ({
      source: image, width: image.width, height: image.height, close: () => image.close(),
    })).catch(() => htmlImage(file));
  }
  return htmlImage(file);
}

function htmlImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => resolve({
      source: image, width: image.naturalWidth, height: image.naturalHeight,
      close: () => URL.revokeObjectURL(url),
    });
    image.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Fotoğraf açılamadı."));
    };
    image.src = url;
  });
}

function cameraErrorMessage(error) {
  switch (error.name) {
    case "NotAllowedError":
    case "SecurityError":
      return "Kamera iznini kontrol edin. İzin penceresi açılmıyorsa sayfayı Safari, Chrome veya Edge’de açın.";
    case "NotFoundError":
      return "Bu cihazda kullanılabilir bir kamera bulunamadı. Fotoğraftan okuyabilir veya ISBN’i elle girebilirsiniz.";
    case "NotReadableError":
    case "AbortError":
      return "Kamerayı kullanan başka bir uygulama varsa kapatıp tekrar deneyin.";
    case "TimeoutError":
      return "Tarayıcı kamera isteğine yanıt vermedi. İzin penceresini kontrol edin veya sayfayı Safari, Chrome ya da Edge’de açın.";
    default:
      return "Kamera açılamadı. Tekrar deneyin veya Fotoğraftan oku seçeneğini kullanın.";
  }
}

export class CameraScanner {
  constructor(elements, {workerUrl, busy, read, note}) {
    this.ui = elements;
    this.workerUrl = workerUrl;
    this.busy = busy;
    this.read = read;
    this.note = note;
    this.canvas = document.createElement("canvas");
    this.picture = this.canvas.getContext("2d", {willReadFrequently: true});
    this.revision = 0;
    this.softZoom = 1;
    this.hardwareZoom = null;
    this.updates = Promise.resolve();
    this.torchOn = false;
    this.help = "";

    elements.start.addEventListener("click", () => this.start());
    elements.stop.addEventListener("click", () => this.stop());
    elements.lens.addEventListener("change", () => this.start(elements.lens.value));
    elements.zoom.addEventListener("change", () => this.changeZoom(Number(elements.zoom.value)));
    elements.focus.addEventListener("click", () => this.focus());
    elements.video.addEventListener("click", (event) => this.focus(event));
    elements.shot.addEventListener("click", () => this.takePicture());
    elements.torch.addEventListener("click", () => this.torch());
    elements.photo.addEventListener("change", () => this.readPhoto());
  }

  setHelp(text) {
    if (this.help === text) return;
    this.help = text;
    this.ui.help.textContent = text;
  }

  frame(source, region, limit) {
    const [x, y, width, height] = region;
    const ratio = Math.min(limit / Math.max(width, height), 1);
    this.canvas.width = Math.max(1, Math.round(width * ratio));
    this.canvas.height = Math.max(1, Math.round(height * ratio));
    this.picture.imageSmoothingEnabled = true;
    this.picture.drawImage(source, x, y, width, height, 0, 0, this.canvas.width, this.canvas.height);
    return this.picture.getImageData(0, 0, this.canvas.width, this.canvas.height);
  }

  apply(track, options, point) {
    const update = this.updates.then(async () => {
      if (track !== this.track) return false;
      try {
        const advanced = [{...this.cameraOptions, ...options}];
        if (point) advanced.push({pointsOfInterest: [point]});
        await track.applyConstraints({...this.baseConstraints, advanced});
        if (track !== this.track) return false;
        Object.assign(this.cameraOptions, options);
        return true;
      } catch {
        return false;
      }
    });
    this.updates = update;
    return update;
  }

  async start(deviceId = "") {
    if (this.photoBusy) return;
    if (!navigator.mediaDevices?.getUserMedia || !this.picture) {
      this.setHelp(window.isSecureContext
        ? "Bu tarayıcı kameraya erişim sunmuyor. Safari, Chrome veya Edge’de açın ya da fotoğraftan okuyun."
        : "Kamera için güvenilir HTTPS gerekir. Fotoğraftan okuyabilir veya ISBN’i elle girebilirsiniz.");
      return;
    }
    this.stop();
    const revision = this.revision;
    this.ui.start.disabled = true;
    this.ui.stop.textContent = "İptal";
    this.ui.stop.hidden = false;
    this.setHelp("Tarayıcı kamera izni bekliyor. İzin sorulursa onaylayın.");
    const selection = deviceId ? {deviceId: {exact: deviceId}} : {facingMode: {ideal: "environment"}};
    this.baseConstraints = {...selection, width: {ideal: 1920}, height: {ideal: 1080},
      frameRate: {ideal: 24}};

    let timer;
    try {
      const requested = navigator.mediaDevices.getUserMedia({audio: false, video: this.baseConstraints}).then((stream) => {
        if (revision !== this.revision) stream.getTracks().forEach((track) => track.stop());
        return stream;
      });
      const deadline = new Promise((_, reject) => {
        timer = setTimeout(() => reject(new DOMException("Kamera isteği zaman aşımına uğradı.", "TimeoutError")), 12000);
      });
      const stream = await Promise.race([requested, deadline]);
      clearTimeout(timer);
      if (revision !== this.revision) return;
      this.setHelp("Kamera açılıyor…");
      this.stream = stream;
      this.track = stream.getVideoTracks()[0];
      this.ui.video.srcObject = stream;
      this.ui.video.hidden = false;
      await this.ui.video.play();
      if (revision !== this.revision) return;

      const track = this.track;
      this.caps = cameraCapabilities(track);
      this.tapFocus = navigator.mediaDevices.getSupportedConstraints?.()?.pointsOfInterest === true ||
        Array.isArray(track.getSettings().pointsOfInterest);
      if (typeof globalThis.ImageCapture?.prototype?.takePhoto === "function") {
        try { this.stillCamera = new ImageCapture(track); }
        catch { this.stillCamera = null; }
      }
      this.cameraOptions = {};
      if (this.caps.continuous) await this.apply(track, {focusMode: "continuous"});
      if (revision !== this.revision) return;
      this.hardwareZoom = this.caps.zoom && Number.isFinite(track.getSettings().zoom) ? this.caps.zoom : null;
      if (this.hardwareZoom) await this.changeZoom(1);
      if (revision !== this.revision) return;
      this.ui.start.hidden = true;
      this.ui.stop.textContent = "Kamerayı kapat";
      this.ui.stop.hidden = false;
      this.ui.placeholder.hidden = true;
      this.ui.mask.hidden = false;
      this.ui.controls.hidden = false;
      this.ui.focus.hidden = !this.caps.singleShot && !this.tapFocus;
      this.ui.shot.hidden = !this.stillCamera;
      this.ui.torch.hidden = !this.caps.torch;
      this.setHelp(this.tapFocus
        ? "Barkodu çerçeveye alın. Odak için önizlemede çizgilere dokunun."
        : "Barkodu yatay tutun ve iki ucunda da boşluk bırakın.");
      this.reader = workerReader(this.workerUrl);
      this.scanStarted = performance.now();
      this.tick = 0;
      this.lastVideoTime = -1;
      this.capture(revision);
      this.listLenses(track, deviceId);
      track.addEventListener("ended", () => {
        if (track === this.track) {
          this.stop();
          this.note("Kamera kapandı. Yeniden açabilir veya fotoğraftan okuyabilirsiniz.", "warm");
        }
      }, {once: true});
    } catch (error) {
      if (revision === this.revision) {
        this.stop();
        this.setHelp(cameraErrorMessage(error));
      }
    } finally {
      clearTimeout(timer);
      if (revision === this.revision) this.ui.start.disabled = false;
    }
  }

  async listLenses(track, requested) {
    try {
      const found = (await navigator.mediaDevices.enumerateDevices()).filter((item) => item.kind === "videoinput");
      if (track !== this.track || found.length < 2) return;
      const selected = track.getSettings().deviceId || requested;
      const label = (item, index) => item.label || "Kamera " + (index + 1);
      const options = found.map((item, index) => new Option(label(item, index), item.deviceId));
      if (!found.some((item) => item.deviceId === selected)) {
        const active = new Option("Etkin kamera", "");
        active.disabled = true;
        options.unshift(active);
      }
      this.ui.lens.replaceChildren(...options);
      this.ui.lens.value = selected || "";
      this.ui.lensWrap.hidden = false;
    } catch { /* Lens switching is optional. */ }
  }

  async changeZoom(requested) {
    const track = this.track;
    if (!track) return;
    const revision = this.revision;
    this.ui.zoom.disabled = true;
    let hardwareRatio = 1;
    if (this.hardwareZoom) {
      const base = Math.max(1, this.hardwareZoom.min);
      const desired = steppedZoom(base * requested, this.hardwareZoom);
      if (Math.abs(track.getSettings().zoom - desired) > 0.005) {
        await this.apply(track, {zoom: desired});
        if (revision !== this.revision) return;
      }
      const actual = track.getSettings().zoom;
      if (Number.isFinite(actual) && actual > 0) hardwareRatio = actual / base;
    }
    if (revision !== this.revision) return;
    this.softZoom = Math.max(1, requested / hardwareRatio);
    this.ui.video.style.transform = this.softZoom > 1 ? `scale(${this.softZoom})` : "";
    this.ui.zoom.disabled = false;
    this.scanStarted = performance.now();
  }

  async focus(event) {
    const track = this.track;
    if (!track || this.ui.focus.disabled || (!this.caps.singleShot && !this.tapFocus)) return;
    this.ui.focus.disabled = true;
    clearTimeout(this.refocusTimer);
    const {video} = this.ui;
    const rect = video.parentElement.getBoundingClientRect();
    const point = this.tapFocus && video.videoWidth && rect.width && rect.height
      ? focusPoint(video.videoWidth, video.videoHeight, rect.width, rect.height, this.softZoom,
        event ? (event.clientX - rect.left) / rect.width : 0.5,
        event ? (event.clientY - rect.top) / rect.height : 0.5)
      : null;
    const mode = this.caps.singleShot ? {focusMode: "single-shot"} : {};
    const applied = await this.apply(track, mode, point);
    if (track !== this.track) return;
    if (applied) {
      this.scanStarted = performance.now();
      this.setHelp("Barkodu bir an sabit tutun. Bulanıksa kitabı biraz uzaklaştırın.");
      if (this.caps.singleShot && this.caps.continuous) {
        this.refocusTimer = setTimeout(() => this.apply(track, {focusMode: "continuous"}, point), 2000);
      }
    } else {
      this.setHelp("Bu lens odak komutunu kabul etmedi. Kitabı biraz uzaklaştırın.");
    }
    this.ui.focus.disabled = false;
  }

  async torch() {
    const track = this.track;
    if (!track || !this.caps.torch) return;
    this.ui.torch.disabled = true;
    if (await this.apply(track, {torch: !this.torchOn}) && track === this.track) {
      this.torchOn = track.getSettings().torch ?? !this.torchOn;
      this.ui.torch.setAttribute("aria-pressed", String(this.torchOn));
    } else if (track === this.track) {
      this.setHelp("Kamera ışığı açılamadı. Barkodu daha aydınlık bir yere tutun.");
    }
    if (track === this.track) this.ui.torch.disabled = false;
  }

  async capture(revision) {
    if (revision !== this.revision) return;
    const {video} = this.ui;
    if (!document.hidden && !this.busy() && !this.shotBusy && video.readyState >= 2 &&
        (video.currentTime === 0 || video.currentTime !== this.lastVideoTime) && video.videoWidth > 0 && video.videoHeight > 0 &&
        video.clientWidth > 0 && video.clientHeight > 0) {
      try {
        this.lastVideoTime = video.currentTime;
        const region = liveRegion(video.videoWidth, video.videoHeight,
          video.clientWidth, video.clientHeight, this.softZoom, this.tick++);
        const codes = await this.reader.read(this.frame(video, region, 1920), "live");
        if (revision !== this.revision) return;
        if (!this.shotBusy) this.read(codes, true);
        if (!this.busy() && !this.shotBusy && performance.now() - this.scanStarted > 6500) {
          this.setHelp(this.stillCamera ? "Canlı okuma zorlanıyorsa Net kareyi oku düğmesine dokunun."
            : "Kitabı biraz uzaklaştırıp netleştirin veya Fotoğraftan oku seçeneğini deneyin.");
        }
      } catch {
        if (revision === this.revision) {
          this.stop();
          this.note("Canlı okuyucu durdu. Kamerayı tekrar açabilir veya fotoğraftan okuyabilirsiniz.", "error");
        }
        return;
      }
    }
    this.next = setTimeout(() => this.capture(revision), 145);
  }

  async scanPhoto(file, active = () => true) {
    let image, reader;
    try {
      image = await photoImage(file);
      if (!active()) return null;
      reader = workerReader(this.workerUrl);
      const codes = await reader.read(this.frame(image.source, [0, 0, image.width, image.height], 2200));
      return active() ? this.read(codes, false) : null;
    } finally {
      reader?.close();
      image?.close();
    }
  }

  async takePicture() {
    if (!this.stillCamera || this.shotBusy || this.busy()) return;
    const revision = this.revision;
    const active = () => revision === this.revision;
    this.shotBusy = true;
    this.ui.shot.disabled = true;
    this.setHelp("Kare alınıyor. Barkodu sabit tutun.");
    let timer;
    try {
      const deadline = new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error("Kare alma zaman aşımı.")), 7500);
      });
      const file = await Promise.race([this.stillCamera.takePhoto(), deadline]);
      if (!active()) return;
      const read = await this.scanPhoto(file, active);
      if (read === false) this.setHelp("Bu kare okunamadı. Barkodu netleştirip tekrar deneyin.");
      else if (read) this.setHelp("ISBN okundu.");
    } catch {
      if (active()) this.setHelp("Kamera kare alamadı. Fotoğraftan oku seçeneğini kullanabilirsiniz.");
    } finally {
      clearTimeout(timer);
      if (active()) {
        this.shotBusy = false;
        this.ui.shot.disabled = false;
        this.scanStarted = performance.now();
      }
    }
  }

  async readPhoto() {
    const file = this.ui.photo.files[0];
    this.ui.photo.value = "";
    if (!file || this.photoBusy) return;
    if (file.size > 25 * 1024 * 1024) {
      this.note("25 MB’tan küçük bir barkod fotoğrafı seçin.", "error");
      return;
    }
    this.stop();
    this.photoBusy = true;
    this.ui.start.disabled = true;
    this.ui.photo.disabled = true;
    this.note("Fotoğraftaki barkod okunuyor…");
    try {
      if (!await this.scanPhoto(file)) {
        this.note("Fotoğrafta kitap barkodu okunamadı. Barkodu net ve daha büyük gösteren bir fotoğraf deneyin.", "warm");
      }
    } catch {
      this.note("Fotoğraf okunamadı. JPEG veya PNG deneyin ya da ISBN’i elle girin.", "error");
    } finally {
      this.photoBusy = false;
      this.ui.start.disabled = false;
      this.ui.photo.disabled = false;
    }
  }

  stop() {
    this.revision += 1;
    clearTimeout(this.next);
    clearTimeout(this.refocusTimer);
    this.reader?.close();
    this.reader = null;
    this.track = null;
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    this.softZoom = 1;
    this.hardwareZoom = null;
    this.torchOn = false;
    this.stillCamera = null;
    this.shotBusy = false;
    this.ui.video.srcObject = null;
    this.ui.video.style.transform = "";
    this.ui.video.hidden = true;
    this.ui.mask.hidden = true;
    this.ui.placeholder.hidden = false;
    this.ui.start.hidden = false;
    this.ui.start.disabled = Boolean(this.photoBusy);
    this.ui.stop.hidden = true;
    this.ui.controls.hidden = true;
    this.ui.lensWrap.hidden = true;
    this.ui.focus.disabled = false;
    this.ui.shot.hidden = true;
    this.ui.shot.disabled = false;
    this.ui.torch.disabled = false;
    this.ui.zoom.disabled = false;
    this.ui.zoom.value = "1";
    this.ui.torch.setAttribute("aria-pressed", "false");
    this.setHelp("");
  }
}
