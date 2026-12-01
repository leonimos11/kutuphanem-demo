import createPyodideModule from "https://cdn.jsdelivr.net/pyodide/v314.0.7/full/pyodide.asm.mjs";
import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.7/full/pyodide.mjs";

const indexURL = "https://cdn.jsdelivr.net/pyodide/v314.0.7/full/";
const app = new URL("./uygulama/", self.location.href);
const prefix = app.pathname.slice(0, -1);
let starting;
let tail = Promise.resolve();

function sync(fs, populate) {
  return new Promise((resolve, reject) => {
    fs.syncfs(populate, (error) => error ? reject(error) : resolve());
  });
}

async function start() {
  const packageURL = new URL("./browser-app.zip", self.location.href);
  packageURL.search = new URL(self.location.href).search;
  const [runtime, bundle] = await Promise.all([
    loadPyodide({ indexURL, createPyodideModule }),
    fetch(packageURL, { cache: "no-cache" }),
  ]);
  if (!bundle.ok) throw new Error("Uygulama paketi bulunamadı.");
  await runtime.loadPackage(["pillow", "argon2-cffi"]);
  runtime.unpackArchive(await bundle.arrayBuffer(), "zip", { extractDir: "/app" });
  const fs = runtime.FS;
  fs.mkdir("/persist");
  fs.mount(fs.filesystems.IDBFS, {}, "/persist");
  await sync(fs, true);
  runtime.runPython("import sys; sys.path.insert(0, '/app'); import bridge");
  const bridge = runtime.pyimport("bridge");
  bridge.configure(app.hostname, prefix);
  await sync(fs, false);
  return { bridge, fs };
}

async function dispatch(event, url) {
  const request = event.request;
  starting ??= start();
  const { bridge, fs } = await starting;
  if (url.pathname === app.pathname + "hazir/") return new Response(null, { status: 204 });

  const headers = Object.fromEntries(request.headers);
  headers["x-browser-demo-host"] = url.host;
  const writing = !["GET", "HEAD", "OPTIONS"].includes(request.method);
  if (writing) {
    const client = event.clientId && await self.clients.get(event.clientId);
    const localClient = client && client.url.startsWith(app.href);
    if ((headers.origin && headers.origin !== url.origin) ||
        (!headers.origin && !localClient) || headers["sec-fetch-site"] === "cross-site") {
      return new Response("İstek doğrulanamadı.", { status: 403 });
    }
    headers.origin ??= url.origin;
  }
  const body = writing ? new Uint8Array(await request.arrayBuffer()) : new Uint8Array();
  if (body.byteLength > 14 * 1024 * 1024) return new Response("Dosya çok büyük.", { status: 413 });

  const result = bridge.serve(
    request.method, url.protocol.slice(0, -1), url.hostname,
    url.port || (url.protocol === "https:" ? "443" : "80"), prefix, url.pathname.slice(prefix.length),
    url.search.slice(1), JSON.stringify(headers), body
  );
  try {
    const [status, responseHeaders, data, changed] = result.toJs({ create_proxies: false });
    if (changed) await sync(fs, false);
    const response = new Headers(responseHeaders);
    response.set("Cache-Control", "no-store");
    const empty = request.method === "HEAD" || [204, 205, 304].includes(status);
    return new Response(empty ? null : data, { status, headers: response });
  } finally {
    result.destroy();
  }
}

self.addEventListener("install", (event) => event.waitUntil(self.skipWaiting()));
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== app.origin || !url.pathname.startsWith(app.pathname)) return;
  const response = tail.then(() => dispatch(event, url)).catch((error) => {
    console.error(error);
    const message = app.hostname === "127.0.0.1" ? String(error) : "Kütüphane açılamadı. Demo başlangıç sayfasından tekrar deneyin.";
    return new Response(message, {
      status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  });
  tail = response.then(() => undefined);
  event.respondWith(response);
});
