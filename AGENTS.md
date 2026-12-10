# Agent instructions

## Current focus: MetaHuman + Unreal Engine (from 2026-12-10)

All development effort goes to the **MetaHuman / Unreal Engine** pipeline:
`tools/unreal/` (including `tools/unreal/metahuman/`), the Unreal project, and the
bakes and exports that feed it. See `docs/UNREAL.md`.

**The web build is frozen.** Leave the website and the browser/WebXR viewers as they
are (`index.html`, `train.html`, `vr.html`, `carriage.html`, `compare.html`,
`src/report`, `src/simple`, `src/vr`, the web-only parts of `src/train`,
`tools/site`, `tools/vr`, `docs/SITE.md`, `docs/VR.md`). Do not add features, fix,
polish, redeploy, or refactor them unless the user explicitly asks for it.

### Shared code

Some modules in `src/train/` are the single procedural source for both web and Unreal
(`procplay.js`, `procplay_fingering.js`, `procplay_rigs.js`, `trainshake.js`, baked
headlessly via `tools/train3d/procplay_bake.mjs` and
`tools/train3d/trainshake_bake_adapter.js`). Changing these is in scope when the
Unreal output needs it. Keep the web build working (don't break imports or the
build), but don't spend effort tuning or verifying the result on the web side.
