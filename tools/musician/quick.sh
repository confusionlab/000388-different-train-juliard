#!/bin/bash
# Quick window loop (docs/MUSICIAN.md "Fast iteration"): bake only a short window of one player (plus a warm-up that is run but not
# written), then a review clip: Blender QA (default; no Unreal, no GPU lock) or a quick hands-lab render in Unreal (--ue).
#
#   tools/musician/quick.sh <player|kind> <score|demo> <t0> <t1> [--views t_front,lh_side] [--blender | --ue] [--cams LeftHand,Fingerboard]
#        [--warm 1] [--step 1] [--res 640x480] [--name <name>] [--out <dir>] [--procs 4] [--no-cache] [--bake-only] [-- <extra bake.mjs args>]
#   player|kind : cellist|cello, violin_right|violin, violin_left, viola_right|viola
#   score       : a score JSON, or demo = tools/musician/scores/<kind>_demo.json
#   t0 t1       : seconds on the take's 30 fps grid (frames round(t * 30)); the bake's frame numbers stay the take's in metrics
#   --views     : bl_qa.py views (t_front t_treble t_back t_bass t_player t_heel lh_front lh_side lh_top lh_under rh_front rh_side grip_z
#                 wide vh_front ...); --step 2 renders every 2nd frame
#   --ue        : handslab.ps1 -Quick on the window bake (960x540, 1 temporal sample, Lumen review, no clothes, the --cams cameras;
#                 -Project lab when tools/musician/unreal/handslab_lab.json exists, else the MH project)
# Output: T:/unreal/musician/quick/<name>/ : bake/ (anim, props, qa, metrics), <name>.mp4 (views side by side, take frame burnt in,
#         audio), <name>_strip.jpg, quick.json (timings, metrics headline). Prints the paths.
set -e
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO"
[ $# -lt 4 ] && { sed -n 2,19p "$0"; exit 2; }
WHO=$1; SCORE=$2; T0=$3; T1=$4; shift 4
VIEWS=t_front,lh_side; MODE=blender; CAMS=LeftHand,Fingerboard; WARM=1; STEP=1; RES=640x480; NAME=""; OUT=""; PROCS=4; CACHE=--cache; BAKEONLY=0
while [ $# -gt 0 ]; do case "$1" in
  --views) VIEWS=$2; shift 2;; --blender) MODE=blender; shift;; --ue) MODE=ue; shift;; --cams) CAMS=$2; shift 2;;
  --warm) WARM=$2; shift 2;; --step) STEP=$2; shift 2;; --res) RES=$2; shift 2;; --name) NAME=$2; shift 2;; --out) OUT=$2; shift 2;;
  --procs) PROCS=$2; shift 2;; --no-cache) CACHE=""; shift;; --bake-only) BAKEONLY=1; shift;; --) shift; break;;
  *) echo "unknown option $1"; exit 2;; esac; done
case "$WHO" in
  cellist|cello) P=cellist; K=cello;; violin_right|violin) P=violin_right; K=violin;; violin_left) P=violin_left; K=violin;;
  viola_right|viola) P=viola_right; K=viola;; *) echo "unknown player $WHO"; exit 2;; esac
[ "$SCORE" = demo ] && SCORE=tools/musician/scores/${K}_demo.json
F0=$(awk "BEGIN{printf \"%d\", $T0*30+0.5}"); F1=$(awk "BEGIN{printf \"%d\", $T1*30+0.5}")
[ -z "$NAME" ] && NAME="${P}_${F0}_${F1}_$(date +%H%M%S)"
[ -z "$OUT" ] && OUT="T:/unreal/musician/quick/$NAME"
mkdir -p "$OUT"
BLENDER="C:/Program Files/Blender Foundation/Blender 5.2/blender.exe"
PY=T:/dt-work/venv/Scripts/python.exe
now() { date +%s.%N; }
el() { awk "BEGIN{printf \"%.1f\", $(now)-$1}"; }
TA=$(now)
echo "[quick] $P $K $SCORE frames $F0-$F1 (warm $WARM s) -> $OUT"
node tools/musician/bake.mjs --player $P --kind $K --score "$SCORE" --f0 $F0 --f1 $F1 --warm $WARM $CACHE --metrics-worker --name "$NAME" --out "$OUT/bake" "$@" > "$OUT/bake.log" 2>&1 || { tail -30 "$OUT/bake.log"; exit 1; }
TB=$(el $TA); echo "[quick] bake ${TB} s: $(grep -m1 baked "$OUT/bake.log")"
NF=$((F1 - F0 + 1)); TQ=0
if [ $BAKEONLY = 0 ] && [ $MODE = blender ]; then
  T=$(now)
  # frames split over $PROCS Blender processes (each imports the body once; Workbench ~0.2 s per image)
  ALL=$(seq 0 $STEP $((NF - 1)) | tr '\n' ' ')
  # one process per ~20 frames x views >= 40 images: each Blender spends ~15 s importing the body, so few frames want few processes
  N=$(echo $ALL | wc -w); NV=$(echo $VIEWS | tr ',' ' ' | wc -w); NP=$(( (N * NV + 39) / 40 )); [ $NP -gt $PROCS ] && NP=$PROCS; [ $NP -lt 1 ] && NP=1
  per=$(( (N + NP - 1) / NP )); i=0; pids=()
  rm -rf "$OUT/qa"; mkdir -p "$OUT/qa"
  for chunk in $(echo $ALL | xargs -n $per | tr ' ' ','); do
    "$BLENDER" -b -P tools/musician/bl_qa.py -- "$OUT/bake/${K}_qa.json" --frames $chunk --views $VIEWS --out "$OUT/qa" --res $RES > "$OUT/qa_$i.log" 2>&1 &
    pids+=($!); i=$((i + 1))
  done
  for p in "${pids[@]}"; do wait $p || { echo "blender failed (see $OUT/qa_*.log; out of memory if many other processes run)"; for f in "$OUT"/qa_*.log; do tail -n 4 "$f"; done; exit 1; }; done
  rm -f "$OUT"/qa/qa_sheet_*.jpg
  "$PY" tools/musician/fast/qa_media.py "$OUT" --views $VIEWS --f0 $F0 --step $STEP --name "$NAME" --label "$P $(basename "$SCORE" .json)" > "$OUT/media.log" 2>&1 || { cat "$OUT/media.log"; exit 1; }
  TQ=$(el $T); echo "[quick] Blender QA ${TQ} s ($N frames x $(echo $VIEWS | tr ',' ' ' | wc -w) views, $i processes)"
elif [ $BAKEONLY = 0 ] && [ $MODE = ue ]; then
  T=$(now)
  PROJ=mh; [ -f tools/musician/unreal/handslab_lab.json ] && PROJ=lab
  powershell -NoProfile -ExecutionPolicy Bypass -File tools/musician/unreal/handslab.ps1 -Quick -Project $PROJ -Round "q_$NAME" -Bake "$OUT/bake" -Cams "$CAMS" -Res 960x540 > "$OUT/ue.log" 2>&1 || { tail -40 "$OUT/ue.log"; exit 1; }
  TQ=$(el $T); echo "[quick] Unreal quick render ${TQ} s (T:/unreal/musician/renders/q_$NAME/index.html)"
fi
node -e "
const fs=require('fs'); const m=JSON.parse(fs.readFileSync(process.argv[1]+'/bake/${K}_metrics.json','utf8')); const h=m.headline;
const o={name:'$NAME',player:'$P',kind:'$K',score:'$SCORE',frames:[$F0,$F1],warm_s:$WARM,mode:'$MODE',views:'$VIEWS',bake_s:$TB,review_s:$TQ,total_s:+(Date.now()/1000-$TA).toFixed(1),
 once_cache:m.once_cache?.hit, ms_per_frame:m.ms_per_frame,
 headline:{stop_err_sounding_mm:h.stop_err_sounding_mm,frames_with_crossed_fingers:h.frames_with_crossed_fingers,pops:{left:h.pops.left,right:h.pops.right},finger_deg_per_frame:h.finger_deg_per_frame,lifted_finger_string_clearance_mm:h.lifted_finger_string_clearance_mm,bow_gap_mm:h.bow_gap_mm}};
fs.writeFileSync(process.argv[1]+'/quick.json',JSON.stringify(o,null,1)); console.log('[quick] metrics', JSON.stringify({stop_p95:h.stop_err_sounding_mm.p95,crossed:h.frames_with_crossed_fingers,pops:o.headline.pops}));
" "$OUT"
echo "[quick] total $(el $TA) s"
[ $MODE = blender ] && [ $BAKEONLY = 0 ] && echo "[quick] $OUT/$NAME.mp4  $OUT/${NAME}_strip.jpg"
echo "[quick] $OUT/quick.json"
