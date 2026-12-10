# fingering-studio

A local web app to tune the musician engine's procedural playing (left hand, bow, holds) with every parameter on a slider,
the result re-solved and streamed into a three.js viewport within seconds, and a one-click way to hand a problem to the agents.
Design and numbers: `docs/MUSICIAN.md`, section "Fingering studio".

## Start

```
npm run studio                    # = node tools/musician/studio/server.mjs
```

* PC: http://localhost:3895
* any device on the tailnet (MacBook, iPad): **http://pc:3895** (MagicDNS) or **http://100.66.221.35:3895**

The server answers only localhost and the Tailscale range (100.64.0.0/10, fd7a:115c:a1e0::/48); everything else gets 403.
On start it loads one solver per player and solves frame 0 of each demo score (fills the once-per-take cache; a minute or two
the very first time, seconds afterwards). `STUDIO_NO_PREWARM=1` skips that; `STUDIO_PORT` changes the port.

## Use

* **Toolbar**: player, score, window (t0 – t1 seconds of the take), *Fast preview*, *Solve*, the A/B mode (Now / Before / Split /
  Ghost), *Note for agents*, *Copy prompt*.
* **Viewport**: the MetaHuman body and face, the instrument (real strings) and bow, posed by the engine frame by frame. Cameras:
  the hands-lab presets (LeftHand, Fingerboard, Thumb, BowContact, BowHand, Wide, Side) and Free (drag to orbit). Each close-up picks
  its direction per window so the target stays visible past the arms, bow and instrument (like the lab's `auto`); the View tab shows the
  choice, a near clip in front of the target (default on) and "Hide the right arm and the bow" (key h). A progress bar on the stage says
  what the solver is doing (planning, once-per-take solves and why, left-hand seed table, warm-up, frames). Overlays:
  finger contact points (bright = pressing), planned stops (rings), pressed strings, the bow's contact point.
* **Timeline**: play / frame step / scrub / loop / speed, the brain's audio in sync (muted below ½×). The lanes show fingers 1-4
  down, bow on the string and vibrato; the previous result faint underneath.
* **Params tab**: the preset (saved on the server, auto-saved 700 ms after the last change, click the name to rename), *Edit for*
  all players or this player only, and the layers. A layer with a box can be switched off as a whole (lifted fingers, keep
  fingers down, finger contact style, vibrato, pizzicato). A dot marks an overridden value (green: all players, accent: this
  player); ↺ goes back. ⏱ marks values that feed a once-per-take solve (bow grip table, instrument hold): their first re-solve takes
  ~15 s (violin) to ~1-3 min (cello). Hover a name for its meaning and code key. *Advanced* lists every other numeric field of
  every engine config object.
* **Metrics tab**: the window's metrics now vs before, with the change; the parameters that changed between the two results.
* **Agents tab**: notes inbox, *Send to Unreal* (hands-lab quick render in the background, the MP4 shows here) and *Blender QA*.
* **View tab**: overlays, auto re-solve on engine edits, *Compare with a bake* (any bake's anim JSON as "Before").
* Keys: space play, ← → frame, 1-8 cameras, b before/now, s split, Enter solve.
* The URL holds the state (player, score, window, frame, camera, preset, A/B): copy it to share an exact view.

`default` is the engine's code constants and read-only; the first change creates a new preset (`tuning-<date>`) and makes it
active. The active preset is what `bake.mjs --params active` bakes.

## Notes for agents

*Note for agents* saves `T:\unreal\musician\studio\notes\<time>_<player>\` (note.json with the state, params diff, metrics,
clicked point, comment; shot.png, shot_previous.png in A/B modes; params.json; prompt.md) and appends one line to
`T:\unreal\musician\studio\NOTES_INBOX.md`. *Copy prompt* does the same and puts a ready-to-paste brief on the clipboard (where,
what the hand is doing at that frame, the params diff, the metrics, how to reproduce with bake.mjs / quick.sh / the studio URL).
Over plain http on the iPad the browser blocks clipboard access; the prompt is then shown selected for copying.

Agents: read `NOTES_INBOX.md`; when you act on a note, append `- <date> [agent] DONE <note dir>: what changed`.

## Params files (`tools/musician/params/`)

* `schema.mjs`: every tunable (layers with labels, units, ranges, meanings; engine switches); `apply.mjs`: patches the engine's
  exported config objects before planning (copy-on-write; no file = byte-identical output).
* `presets/<name>.json`: `{ global: { values, layers, env }, players: { <player>: { values, layers } } }`, values keyed by the config
  object and path (`VIOLIN_LH.wristFlexSd`, `TIMING.hover.violin`, `GRIP.violin.index.x`), in engine units (metres, seconds,
  degrees where the engine uses degrees).
* `bake.mjs --params <file | preset name | active>` applies global + the baked player's overrides.

## Files

| file | what |
|---|---|
| `server.mjs` | HTTP server, access filter, presets API, server-sent events, solver workers, file watcher, notes, runs |
| `solver_worker.mjs` | one per player (+ one for drafts): the warm engine, params, plan cache, once-per-take cache, streamed frames |
| `web/` | `index.html`, `style.css` (crayon-web editor look), `app.js`, `panel.js` (Tweakpane layers), `viewport.js` (three.js) |
| `bl_export_assets.py` | Blender, once per character / instrument: body + face, instrument, bow meshes in the engine's frames -> `T:\unreal\musician\studio\assets` |
| `test/latency.mjs` | change -> first frame / window complete timings |
| `test/compare_bake.mjs` | studio frames vs bake.mjs for the same params (exactness) |

Re-export meshes after a character or instrument changes:
`blender -b -P tools/musician/studio/bl_export_assets.py -- [--chars cellist,...] [--kinds cello,...]`.
