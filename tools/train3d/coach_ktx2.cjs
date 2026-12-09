// Encode PNG/JPG images as KTX2 (UASTC 4x4 + RDO + zstd, mipmapped) with the Basis Universal WASM encoder
// (tools/train3d/coach_basis, from github.com/BinomialLLC/basis_universal webgl/encoder/build; Apache 2.0).
//   node tools/train3d/coach_ktx2.cjs [--linear] [--rdo 1.0] in.png out.ktx2 [in2.png out2.ktx2 ...]
const fs = require('fs');
const path = require('path');
const BASIS = require('./coach_basis/basis_encoder.cjs');
const args = process.argv.slice(2);
let linear = false, rdo = 1.0, clampMips = false, fast = false;
const pairs = [];
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--linear') linear = true;
  else if (args[i] === '--srgb') linear = false;
  else if (args[i] === '--clamp') clampMips = true;
  else if (args[i] === '--fast') { fast = true; rdo = 0; }
  else if (args[i] === '--rdo') rdo = +args[++i];
  else { pairs.push([args[i], args[i + 1], linear, rdo, clampMips]); i++; }
}
BASIS({ wasmBinary: fs.readFileSync(path.join(__dirname, 'coach_basis/basis_encoder.wasm')) }).then((M) => {
  M.initializeBasis();
  for (const [src, dst, lin, q, clamp] of pairs) {
    const t0 = Date.now();
    const data = new Uint8Array(fs.readFileSync(src));
    const enc = new M.BasisEncoder();
    const type = 1; // PNG (ldr_image_type.cPNGImage)
    enc.setSliceSourceImage(0, data, 0, 0, type);
    enc.setCreateKTX2File(true);
    enc.setKTX2UASTCSupercompression(true);
    enc.setKTX2AndBasisSRGBTransferFunc(!lin);
    enc.setUASTC(true);
    enc.setPackUASTCFlags(fast ? M.cPackUASTCLevelFaster : M.cPackUASTCLevelDefault);
    if (q > 0) { enc.setRDOUASTC(true); enc.setRDOUASTCQualityScalar(q); }
    enc.setPerceptual(!lin);
    enc.setMipSRGB(!lin);
    enc.setMipGen(true);
    enc.setMipWrapping(!clamp);
    enc.setCheckForAlpha(true);
    enc.setDebug(false);
    enc.setComputeStats(false);
    const out = new Uint8Array(Math.max(data.length * 4, 64 << 20));
    const n = enc.encode(out);
    enc.delete();
    if (!n) { console.error('encode failed', src); process.exitCode = 1; continue; }
    fs.mkdirSync(path.dirname(dst), { recursive: true });
    fs.writeFileSync(dst, Buffer.from(out.buffer, 0, n));
    console.log(`${path.basename(dst)} ${(n / 1048576).toFixed(2)} MB in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
  }
});
