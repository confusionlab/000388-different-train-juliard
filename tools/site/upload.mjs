// Uploads the website's large media to Vercel Blob (store "different-trains-media", team confusionlab).
//
//   npx vercel env pull .env.local     (gives BLOB_READ_WRITE_TOKEN; the project is linked in .vercel/)
//   node tools/site/upload.mjs [--dry]
//
// Blob paths mirror the local ones, so the pages only need a different base URL (VITE_ASSET_BASE in .env.site):
//   public/train/**                      -> train/**            (the 3D coach and both quartets, train.html)
//   public/vr/media/manifest.json        -> vr/media/manifest.json
//   public/vr/media/quartet_color/**     -> vr/media/quartet_color/**   (the clip the simple vr.html demos use)
//   public/vr/env/quartet_color.jpg      -> vr/env/quartet_color.jpg
//   .work/site/out/*                     -> site/*              (the report's videos and posters, tools/site/encode.sh)
// A file already in the store with the same size is skipped.
import { put, list } from '@vercel/blob';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '../..');
const dry = process.argv.includes('--dry');
const token = process.env.BLOB_READ_WRITE_TOKEN
  || fs.readFileSync(path.join(root, '.env.local'), 'utf8').match(/^BLOB_READ_WRITE_TOKEN="?([^"\r\n]+)/m)?.[1];
if (!token) throw new Error('BLOB_READ_WRITE_TOKEN missing: run `npx vercel env pull .env.local`');

const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
  const p = path.join(dir, e.name);
  return e.isDirectory() ? walk(p) : [p];
});
const files = [];
const add = (local, remote) => files.push({ local, remote: remote.replaceAll('\\', '/') });
const pub = path.join(root, 'public');
for (const f of walk(path.join(pub, 'train'))) add(f, path.relative(pub, f));
add(path.join(pub, 'vr/media/manifest.json'), 'vr/media/manifest.json');
for (const f of walk(path.join(pub, 'vr/media/quartet_color'))) add(f, path.relative(pub, f));
add(path.join(pub, 'vr/env/quartet_color.jpg'), 'vr/env/quartet_color.jpg');
const out = path.join(root, '.work/site/out');
if (fs.existsSync(out)) for (const f of walk(out)) add(f, `site/${path.basename(f)}`);

// what is there already
const have = new Map();
let cursor;
do {
  const r = await list({ token, cursor, limit: 1000 });
  for (const b of r.blobs) have.set(b.pathname, b);
  cursor = r.hasMore ? r.cursor : undefined;
} while (cursor);

const todo = files.filter((f) => have.get(f.remote)?.size !== fs.statSync(f.local).size);
const mb = (n) => (n / 1048576).toFixed(1);
console.log(`${files.length} files, ${todo.length} to upload (${mb(todo.reduce((s, f) => s + fs.statSync(f.local).size, 0))} MB)`);
if (dry) { for (const f of todo) console.log('  ', f.remote); process.exit(0); }

let base = null, done = 0;
const queue = [...todo];
async function worker() {
  for (let f; (f = queue.shift());) {
    const size = fs.statSync(f.local).size;
    for (let attempt = 1; ; attempt++) {
      try {
        const r = await put(f.remote, fs.createReadStream(f.local), {
          access: 'public', token, addRandomSuffix: false, allowOverwrite: true,
          multipart: size > 32 * 1048576, cacheControlMaxAge: f.remote.endsWith('.json') ? 300 : 86400,
        });
        base ??= r.url.slice(0, r.url.length - f.remote.length - 1);
        console.log(`[${++done}/${todo.length}] ${f.remote} ${mb(size)} MB`);
        break;
      } catch (e) {
        if (attempt >= 4) throw e;
        console.log(`retry ${attempt} ${f.remote}: ${e.message}`);
        await new Promise((r) => setTimeout(r, 2000 * attempt));
      }
    }
  }
}
await Promise.all(Array.from({ length: 6 }, worker));
const any = base || [...have.values()][0]?.url.replace(/\/[^/]*$/, '');
console.log('done. store base URL:', base || '(nothing uploaded)', any && !base ? `(e.g. ${any})` : '');
