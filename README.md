# 000388-different-train-juliard
Different Train Juliard · Project Manager UUID: 05610BFE-1768-429C-A67D-12547B3EBD58

## Website

The report on rebuilding the quartet in 3D, with videos and live demos (desktop, or VR on Meta Quest 3), is the
site's front page (`index.html`). It is hosted on Vercel, and its large media are in Vercel Blob. `npm run deploy:site` publishes it.
See docs/SITE.md.

## The carriage model

A modeled, empty Edwardian passenger carriage based on the four images in
assets/train-interiors/. Dark walnut panelling, olive velvet, brass sconces,
rounded sash windows, compartment mirrors, woven luggage racks, leather cases,
a Persian runner, and a raised ivory clerestory.

## Stereoscopic VR footage (Quest 3 / Vision Pro)

The quartet clips and the 1940s archival train footage are converted to
head-tracked stereo with local depth models (RTX 5090). Six models were compared,
and the results play in the browser with WebXR:

    npm install
    npm run dev:vr      # then open https://<PC-IP>:3881/vr.html in the headset browser

The depth comparison is at /compare.html. docs/VR.md covers the pipeline, the
headset steps, the model comparison, and how to rebuild everything.

For comparison, StereoPilot is also included. It is a depth-free model that generates the right-eye
video directly from the source, with no depth map in between. It appears in the viewer's model list as
"StereoPilot direct" (stereo only, no 6DoF), with an optional SeedVR2 AI-upscaled right eye.
See "Direct stereo without a depth map" in docs/VR.md. The viewer also has edge treatments
(hard / soft cloudy blur / Gaussian splat particles) and backdrops (void / extended edge colour /
360° environment); see "Presentation effects".

## The quartet in a 3D carriage (VR)

train.html puts the green-screen quartet into a photoreal 3D railway coach. The musicians are keyed with
CorridorKey (chairs removed with SAM 2) and made stereoscopic with StereoPilot wide. The coach is built in
Blender, with Cycles-baked lighting. On the headset, open https://<PC-IP>:3881/train.html. See docs/TRAIN.md.

## Open the model

All deliverables are in public/models/:

| File | Contents |
| --- | --- |
| train-interior.blend | Editable Blender 5.2 scene, packed textures, lighting, and five cameras |
| train-interior.glb | Complete portable PBR scene with embedded textures and separate named modules |
| carriage-shell.glb | Carriage structure without seats or loose furnishings |
| seat-module.glb | One standalone two-person bench at its local origin |
| seat-module.obj / .mtl | One independent UV-mapped bench with material assignments |
| modular-seat-obj.zip | The OBJ, MTL, and every texture they reference, with relative paths preserved |
| scene-manifest.json | Dimensions, measured triangle counts, material maps, and camera locations |

The sixteen benches are independent objects under Seats_Modular, sharing one
mesh datablock. They are never joined into Train_Shell. Duplicate and position a
bench to change the seating layout. Every bench includes its walnut frame, turned
legs, brass shoes and handles, velvet upholstery, piping, buttons, and small tacks.
The prototype's pivot is at floor center. Blender uses metres, Z up, carriage
length along Y, and seat forward along local -Y. The GLBs use Y up and seat
forward along +Z.

Structural groups separate the floor, left/right walls, roof, end walls, and
compartment dividers. Lamps, racks, and luggage remain independently selectable.
The countryside is a separate backdrop group, not part of the train shell.

## Texture work

public/textures/ contains twelve original imagegen textures: walnut panels,
figured walnut trim, olive velvet, a Persian runner, aged brass, ivory paint,
brown leather, carved walnut, frosted glass, oak floorboards, woven canvas,
and countryside. The complete generation prompts are in
assets/material-generation.json.

Eleven surface materials also have 1024px tangent-space normal and roughness maps,
baked in Blender from the generated surface scans. Normal maps and roughness are
non-color data. The full-color source scans are retained as PNGs; the GLBs embed
JPEG textures at quality 90. Clear glazing and silver mirrors use physical
transmission/metallic shaders. The native scene packs all 34 texture images.

Tufting, padded silhouettes, curved seat ends, window openings and mouldings,
lamp shades, handles, brackets, net cords, straps and buckles are actual geometry.
Texture mapping supplies material grain, fabric pile, patina, woven patterns,
and small carved ornament. The seat backs and cushions avoid redundant hidden
surfaces; repeated seats share their geometry.

## Explore locally

Use Node 20.19+:

    npm install
    npm run dev

Open http://localhost:3880/carriage.html. Interior camera presets, a carriage cutaway, and
an isolated seat view make the assembly inspectable. Drag to orbit, right-drag to
pan, and scroll to zoom. Focus the canvas and use W/A/S/D to move. The sidebar
can hide the roof, near wall, dividers, or seats, show wireframes, and preview or
download every generated texture. Nearby mirrors have real-time planar
reflections; the full native scene has Cycles reflections.

public/renders/ contains actual Blender renders, separate from the original
imagegen concept photographs. The viewer's rendered-view gallery opens them.
The Three.js viewer uses real-time lighting; the Cycles renders show the native
scene's lighting and reflections.

## Rebuild and verify

Use Blender 5.2, with the generated textures already present:

    blender --background --factory-startup --python tools/build_scene.py
    blender --background --factory-startup public/models/train-interior.blend \
      --python tools/render_scene.py -- --all
    blender --background --factory-startup public/models/train-interior.blend \
      --python tools/verify_blender.py
    npm run verify
    npm run build

An additional browser check uses the installed Google Chrome:

    npm run verify:browser

It exercises the camera presets, assembly controls, material preview, render
gallery, all downloads, rapid mode changes, pointer orbit, and a mobile layout.

On this Mac the executable is
/Applications/Blender/Blender.app/Contents/MacOS/Blender.
The builder runs in an independent background Blender process. It reuses the
existing generated textures and their baked maps. Deleting only the derived
normal and roughness PNGs causes them to be baked again.

Verification checks the binary glTF files with Khronos's validator, embedded
texture buffers, UVs and normals, sixteen distinct placed seat nodes sharing one
mesh, shell/seat separation, relative OBJ material paths, all material maps,
native packed textures, and actual model renders.
