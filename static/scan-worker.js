"use strict";

importScripts("vendor/zxing/reader.js");
ZXingWASM.prepareZXingModule({
  overrides: {locateFile: (file) => new URL("vendor/zxing/" + file, self.location.href).href},
});

let detector;
let nativeAvailable = "BarcodeDetector" in self && "ImageData" in self;

async function nativeScan({width, height, data}) {
  if (!nativeAvailable) return [];
  let timer;
  try {
    const run = async () => {
      if (!detector) {
        const formats = await self.BarcodeDetector.getSupportedFormats();
        if (!formats.includes("ean_13")) throw new Error("EAN-13 desteklenmiyor.");
        detector = new self.BarcodeDetector({formats: ["ean_13"]});
      }
      return detector.detect(new self.ImageData(data, width, height));
    };
    const deadline = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("Yerleşik okuyucu zaman aşımı.")), 480);
    });
    const results = await Promise.race([run(), deadline]);
    return Array.from(results, ({rawValue}) => rawValue)
      .filter((value) => /^97[89][0-9]{10}$/.test(value) && !value.startsWith("9790") &&
        Array.from(value).reduce((total, digit, index) => total + Number(digit) * (index % 2 ? 3 : 1), 0) % 10 === 0);
  } catch {
    nativeAvailable = false;
    return [];
  } finally {
    clearTimeout(timer);
  }
}

self.addEventListener("message", async ({data: {mode, width, height, data}}) => {
  try {
    const image = {width, height, data};
    const native = mode === "live" ? await nativeScan(image) : [];
    if (native.length) {
      self.postMessage({codes: native});
      return;
    }
    const result = await ZXingWASM.readBarcodes(image, {
      formats: ["EAN13"], maxNumberOfSymbols: 6, tryHarder: true, tryRotate: true,
      tryInvert: true, eanAddOnSymbol: "Ignore",
    });
    self.postMessage({codes: result.map((item) => item.text)});
  } catch {
    self.postMessage({error: true});
  }
});
