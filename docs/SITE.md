# The public website (Vercel)

The report on why the quartet is being rebuilt in 3D, with a video for each approach and links to live demos you can
open on a desktop or, on a Meta Quest 3, in VR.

* Site: Vercel project `different-trains` (team ConFusion Lab).
* Large media: Vercel Blob store `different-trains-media` (public), base URL in `.env.site` / `.env`.

## Pages

| URL | What it is |
| --- | --- |
| `/` (`index.html`, `src/report/`) | The report: text, one video per section, links to the demos |
| `/vr.html?ui=simple&...` | Approaches 1-4: flat video, depth map, AI stereo, 360° panorama (the stereo-footage viewer) |
| `/train.html?ui=simple&quartet=video` | Approach 5: keyed stereo video of the quartet in the 3D coach |
| `/train.html?ui=simple&quartet=3d` | Approach 6: the full 3D quartet |

`?ui=simple` (`src/simple/simple.js`) hides every tuning control. Each demo shows only ← Report, one button per
approach, Play / Pause, and Enter VR (only where the browser can do WebXR, e.g. the Quest browser). In VR, the trigger
plays and pauses. Without `?ui=simple` the pages are unchanged. The list of approaches (`DEMOS`) is shared by the
report and the demos' picker.

In VR, the simple pages show the headset's own controller models (WebXR input profiles), a pointer ray from each,
and a menu panel below the line of sight that follows the head lazily (`src/simple/xrmenu.js`). It has the six
approaches, Warm / Noir (train.html only), Play / Pause and Exit VR. Point at a button and pull the trigger. Thumbstick
left / right steps through the approaches. Approaches on the same page switch in place (1-4 on vr.html, 5-6 on
train.html). Crossing between the two pages navigates with `&xr=1`. Where the browser grants the session across the
navigation ('sessiongranted'), the new page enters VR by itself; otherwise Enter VR is one press away. The floor
switches of train.html are hidden on the simple page.

## Build and deploy

```
npm run build:site        # vite build --mode site -> dist/ (pages + JS only, no public/)
npm run deploy:site       # vercel deploy --prod (Vercel runs build:site itself; .vercelignore keeps the upload small)
```

`--mode site` turns off `public/` and reads `.env.site`: `VITE_ASSET_BASE` is the Blob store's base URL, and every
`/train/...` and `/vr/...` request of the demos goes there instead (`src/train/main.js`, `src/vr/main.js`). Blob serves
`Access-Control-Allow-Origin: *` and byte ranges, so WebGL video textures and seeking work cross-origin. The report's
videos come from `VITE_SITE_MEDIA` (`.env`, `<base>/site`), also in local dev.

## Media

```
npm run dev                               # the pages on http://localhost:3880 (needs the full public/ folder)
node tools/site/record.mjs [shot ...]     # the demo recordings, frame by frame -> .work/site/rec/
sh tools/site/encode.sh                   # -> .work/site/out/*.mp4 + posters (also Unreal renders from T:/unreal)
npx vercel env pull .env.local            # BLOB_READ_WRITE_TOKEN (once)
node tools/site/upload.mjs [--dry]        # demo assets + report videos -> Blob (unchanged files skipped)
```

The 3D shots are Unreal renders at quick preview quality (`dt.ps1 render -Jobs "Warm:Aisle:clip,Warm:Close:clip"
-Quality review`, about a minute), plus the existing Warm / Noir and MetaHuman clips. Only the footage-based approaches
(flat, depth, panorama, keyed video in the coach) are recorded from the web pages. Frame stepping needs fast seeks, so
record from all-keyframe copies of those clips (`ffmpeg ... -g 1`) served in place of the originals. The depth clip has
one keyframe every 8 s, so a seek there can cost a second. Several recorders can run at once, one shot each.

`record.mjs` drives the real pages under a virtual clock: each captured frame seeks the media to that frame's time
and advances the page clock by one frame, so the recordings are smooth and in sync whatever the machine speed. The
shots (camera paths, time ranges) are defined at the top of the file. `encode.sh` adds the matching sound and builds
the comparisons (keyed video | 3D bow close-up, Unreal Warm | Noir) and the AI-stereo "wigglegram" (left and right
eye alternating, so the stereo reads on a flat screen).

What the upload puts in Blob: `train/**` (coach, both quartets), `vr/media/manifest.json`,
`vr/media/quartet_color/**`, `vr/env/quartet_color.jpg`, and `site/*` (the report's videos). Paths mirror `public/`.
When the coach, the quartet or a clip changes, rerun `upload.mjs`. It replaces changed files (same path), so the pages
need no change. Blob caches binaries for a day and JSON for five minutes.
