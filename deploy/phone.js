"use strict";

const fs = require("node:fs");
const https = require("node:https");
const http = require("node:http");
const child = require("node:child_process");
const os = require("node:os");

const profile = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const key = fs.readFileSync(profile.gate, "utf8").trim();
const maxBody = 14 * 1024 * 1024;
const hosts = new Set(profile.hosts.map((name) => name + ":" + profile.port));
const strip = new Set([
  "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
  "trailer", "transfer-encoding", "upgrade", "expect", "forwarded", "x-real-ip",
  "x-library-mobile-token", "x-library-mobile-client",
]);

function numberFor(address) {
  const octets = address.split(".").map(Number);
  if (octets.length !== 4 || octets.some((value) => !Number.isInteger(value) || value < 0 || value > 255)) {
    return null;
  }
  return octets.reduce((sum, octet) => ((sum << 8) | octet) >>> 0, 0);
}

const networkMask = numberFor(profile.netmask);
const networkPrefix = numberFor(profile.address) & networkMask;

function sameSubnet(address) {
  const peer = numberFor(address);
  return peer !== null && (peer & networkMask) === networkPrefix;
}

function allowedPeer(peer) {
  if (!sameSubnet(peer)) return false;
  if (profile.kind === "hotspot") return peer === profile.gateway || peer === profile.address;
  return peer !== profile.gateway;
}

function homeNetworkPresent() {
  const addresses = os.networkInterfaces()[profile.interface] || [];
  if (!addresses.some((item) => item.family === "IPv4" &&
      item.address === profile.address && item.netmask === profile.netmask)) return false;
  const neighbor = child.spawnSync("/usr/sbin/arp", ["-n", profile.gateway], {
    encoding: "utf8", timeout: 800,
  });
  return neighbor.status === 0 && (neighbor.stdout || "").split("\n").some((line) =>
    line.includes("(" + profile.gateway + ")") &&
    line.toLowerCase().includes(" at " + profile.gateway_mac + " on " + profile.interface + " "));
}

function headerCopy(headers) {
  const names = new Set((headers.connection || "").toLowerCase().split(",").map((name) => name.trim()));
  return Object.fromEntries(Object.entries(headers).filter(([name]) =>
    !strip.has(name) && !names.has(name) && !name.startsWith("x-forwarded-")));
}

function reject(response, code) {
  response.writeHead(code, {"Content-Type": "text/plain; charset=utf-8", "Connection": "close"});
  response.end(code === 413 ? "İstek çok büyük." : "Kütüphane bağlantısı kullanılamıyor.");
}

let atHome = homeNetworkPresent();
if (!atHome) process.exit(1);
let lastActivity = Date.now();
const sockets = new Set();

const server = https.createServer({
  key: fs.readFileSync(profile.leaf_key), cert: fs.readFileSync(profile.leaf),
  minVersion: "TLSv1.2", requestTimeout: 30_000, headersTimeout: 10_000, keepAliveTimeout: 4000,
}, (request, response) => {
  const peer = request.socket.remoteAddress || "";
  if (!atHome || !allowedPeer(peer) || !hosts.has(request.headers.host)) {
    reject(response, 403);
    return;
  }
  if (!request.url.startsWith("/") || request.url.startsWith("//") || request.headers["transfer-encoding"] ||
      Number(request.headers["content-length"] || 0) > maxBody) {
    reject(response, 413);
    return;
  }
  lastActivity = Date.now();
  if (request.method === "GET" && request.url === "/telefon-durum/") {
    response.writeHead(204, {"Cache-Control": "no-store"});
    response.end();
    return;
  }
  const headers = headerCopy(request.headers);
  headers.host = request.headers.host;
  headers["x-library-mobile-token"] = key;
  headers["x-library-mobile-client"] = peer;
  headers.connection = "close";
  const upstream = http.request({
    hostname: "127.0.0.1", port: profile.backend_port, method: request.method,
    path: request.url, headers, timeout: 28_000,
  }, (incoming) => {
    response.writeHead(incoming.statusCode, headerCopy(incoming.headers));
    incoming.pipe(response);
  });
  upstream.on("timeout", () => upstream.destroy());
  upstream.on("error", () => {
    if (response.headersSent) response.destroy();
    else reject(response, 502);
  });
  response.on("close", () => upstream.destroy());
  request.on("aborted", () => upstream.destroy());
  request.pipe(upstream);
});

server.maxConnections = 40;
server.on("connection", (socket) => {
  sockets.add(socket);
  socket.once("close", () => sockets.delete(socket));
});
server.on("error", (error) => {
  console.error("Telefon bağlantısı açılamadı:", error.code || error.message);
  process.exit(1);
});

function finish() {
  for (const socket of sockets) socket.destroy();
  server.close(() => process.exit(0));
}

server.listen(profile.port, profile.address, () => {
  console.log("Telefon HTTPS bağlantısı hazır.");
});

const watcher = setInterval(() => {
  atHome = homeNetworkPresent();
  if (!atHome || Date.now() - lastActivity > 900_000 || fs.existsSync(profile.stop)) {
    clearInterval(watcher);
    finish();
  }
}, 2_000);
process.on("SIGTERM", finish);
