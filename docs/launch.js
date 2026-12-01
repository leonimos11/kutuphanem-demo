const status = document.getElementById("loading");
const retry = document.getElementById("retry");
const build = "browser-10";

async function openLibrary() {
  retry.hidden = true;
  status.textContent = "Örnek kütüphane hazırlanıyor. Hesap ve kitaplar bu tarayıcıda saklanır.";
  try {
    const script = new URL("./library-worker.js?v=" + build, location.href).href;
    await navigator.serviceWorker.register(script, { type: "module" });
    await navigator.serviceWorker.ready;
    if (navigator.serviceWorker.controller?.scriptURL !== script) {
      await new Promise((resolve) => {
        const changed = () => {
          if (navigator.serviceWorker.controller?.scriptURL !== script) return;
          navigator.serviceWorker.removeEventListener("controllerchange", changed);
          resolve();
        };
        navigator.serviceWorker.addEventListener("controllerchange", changed);
        changed();
      });
    }
    const response = await fetch("./uygulama/hazir/", { signal: AbortSignal.timeout(100000) });
    if (response.status !== 204) throw new Error(await response.text());
    window.location.replace("./uygulama/");
  } catch (error) {
    console.error(error);
    status.textContent = "Kütüphane açılamadı. Yeniden deneyebilirsin.";
    retry.hidden = false;
  }
}

retry.addEventListener("click", () => window.location.reload());
openLibrary();
