"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {MessageChannel} = require("node:worker_threads");

const root = path.resolve(__dirname, "../static");
const assets = path.join(root, "vendor/zxing");
const binary = new Uint8Array(fs.readFileSync(path.join(assets, "zxing_reader.wasm")));
function makeReader(api = {}) {
  const context = vm.createContext({console, URL, WebAssembly, setTimeout, clearTimeout, TextDecoder});
  vm.runInContext(fs.readFileSync(path.join(assets, "reader.js"), "utf8"), context);
  const original = context.ZXingWASM;
  const {port1, port2} = new MessageChannel();
  context.importScripts = () => {};
  context.ZXingWASM = {
    readBarcodes: original.readBarcodes,
    prepareZXingModule({overrides}) { original.prepareZXingModule({overrides: {...overrides, wasmBinary: binary}}); },
  };
  context.self = {
    ...api,
    location: {href: "https://example.test/statik/scan-worker.js?v=3"},
    addEventListener(type, callback) { assert.equal(type, "message"); port2.on("message", (data) => callback({data})); },
    postMessage(result) { port2.postMessage(result); },
  };
  vm.runInContext(fs.readFileSync(path.join(root, "scan-worker.js"), "utf8"), context);
  return {
    read(image, mode = "photo") {
      return new Promise((resolve, reject) => {
        port1.once("message", (result) => {
          if (result.error) reject(new Error("Worker decode failed"));
          else resolve(result.codes);
        });
        port1.postMessage({...image, mode}, [image.data.buffer]);
        assert.equal(image.data.byteLength, 0);
      });
    },
    close() { port1.close(); port2.close(); },
  };
}

const book = "9780140328721";
const other = "4006381333931";
const left = ["0001101", "0011001", "0010011", "0111101", "0100011",
  "0110001", "0101111", "0111011", "0110111", "0001011"];
const parity = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
  "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"];
const invert = (bits) => Array.from(bits, (bit) => bit === "0" ? "1" : "0").join("");
const reverse = (bits) => Array.from(bits).reverse().join("");

function bars(code) {
  let bits = "101";
  for (let index = 1; index <= 6; index += 1) {
    const value = left[Number(code[index])];
    bits += parity[Number(code[0])][index - 1] === "L" ? value : reverse(invert(value));
  }
  bits += "01010";
  for (let index = 7; index <= 12; index += 1) bits += invert(left[Number(code[index])]);
  return bits + "101";
}

function frame(width, height, fill = 255) {
  return {width, height, data: new Uint8ClampedArray(width * height * 4).fill(fill)};
}

function draw(image, code, x, y, scale, height, ink = 0, vertical = false) {
  for (const [module, bit] of Array.from(bars(code)).entries()) {
    if (bit === "0") continue;
    for (let column = 0; column < scale; column += 1) {
      for (let row = 0; row < height; row += 1) {
        const left = vertical ? x + row : x + module * scale + column;
        const top = vertical ? y + module * scale + column : y + row;
        const offset = (top * image.width + left) * 4;
        image.data.fill(ink, offset, offset + 3);
        image.data[offset + 3] = 255;
      }
    }
  }
}

const defaultReader = makeReader();
const read = defaultReader.read;

class MockImageData {
  constructor(data, width, height) {
    assert.equal(data.length, width * height * 4);
  }
}

async function check() {
  const small = frame(1280, 680);
  draw(small, book, 850, 382, 2, 48, 65);
  assert.ok((await read(small)).includes(book));

  const rotated = frame(700, 980);
  draw(rotated, book, 370, 256, 3, 68, 28, true);
  assert.ok((await read(rotated)).includes(book));

  const mixed = frame(1200, 650);
  draw(mixed, other, 160, 90, 3, 110);
  draw(mixed, book, 710, 365, 3, 95);
  const codes = await read(mixed);
  assert.ok(codes.includes(book));
  assert.ok(codes.includes(other));
  assert.deepEqual(await read(frame(480, 300)), []);

  let nativeCalls = 0;
  class NativeDetector {
    static async getSupportedFormats() { return ["ean_13"]; }
    async detect() {
      nativeCalls += 1;
      if (nativeCalls > 1) throw new Error("Native decoder lost");
      return [{rawValue: "9780140328722"}, {rawValue: book}, {rawValue: other}];
    }
  }
  const alternate = makeReader({BarcodeDetector: NativeDetector, ImageData: MockImageData});
  try {
    assert.deepEqual(await alternate.read(frame(480, 300), "live"), [book]);
    assert.deepEqual(await alternate.read(frame(480, 300), "photo"), []);
    assert.equal(nativeCalls, 1);
    const fallback = frame(900, 500);
    draw(fallback, book, 400, 220, 3, 65);
    assert.ok((await alternate.read(fallback, "live")).includes(book));
    assert.equal(nativeCalls, 2);
  } finally {
    alternate.close();
  }

  const {liveCrop, liveRegion, focusPoint, cameraCapabilities, steppedZoom} = await import("../static/scan-camera.js");
  assert.deepEqual(liveCrop(1080, 1920, 360, 225, 1, true), [0, 622.5, 1080, 675]);
  assert.deepEqual(liveCrop(1080, 1920, 360, 225, 2, true), [270, 791.25, 540, 337.5]);
  assert.deepEqual(liveRegion(1080, 1920, 360, 225, 2, 2), [0, 0, 1080, 1920]);
  assert.deepEqual(focusPoint(1080, 1920, 360, 225, 2, 0, 0.5), {x: 0.25, y: 0.5});
  assert.deepEqual(focusPoint(1080, 1920, 360, 225, 1, 0.5, 0.5), {x: 0.5, y: 0.5});
  const band = liveCrop(1920, 1080, 360, 225, 1, false);
  assert.equal(band[3], 756);
  assert.ok(band[2] > 1600);
  assert.deepEqual(cameraCapabilities({}), {continuous: false, singleShot: false, zoom: null, torch: false});
  const range = {min: 1, max: 2.8, step: 0.1};
  const custom = cameraCapabilities({getCapabilities: () => ({
    focusMode: ["continuous", "single-shot"], zoom: range, torch: true,
  })});
  assert.deepEqual(custom, {continuous: true, singleShot: true, zoom: range, torch: true});
  assert.equal(steppedZoom(1.5, range), 1.5);
  assert.equal(steppedZoom(3, range), 2.8);
  assert.ok(steppedZoom(1.55, range) <= 1.55);
  console.log("EAN-13 worker: küçük, dönük ve birden fazla barkodlu kareler ile kırpma ve kamera ayarları doğrulandı.");
}

check().catch((error) => { console.error(error); process.exitCode = 1; })
  .finally(() => defaultReader.close());
