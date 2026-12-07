#!/usr/bin/env bash
# Rebuild every clip x model's VR media (+ SBS for the models listed in SBS_MODELS).
#   WORK=<dt-work dir> PY=<python with torch+opencv-contrib> bash tools/vr/build_all.sh [models...]
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="${WORK:-$REPO/../dt-work}"
PY="${PY:-$WORK/venv/Scripts/python}"
MODELS=("${@:-vda_l depthcrafter dvd da3 dav2_l depthpro}")
SBS_MODELS="${SBS_MODELS:-vda_l}"
for clip in quartet_color quartet_bw usa_1940s europe_1944; do
  for m in ${MODELS[@]}; do
    npz="$WORK/depth/$m/$clip.npz"
    [ -f "$npz" ] || { echo "skip $m/$clip (no depth)"; continue; }
    extra=""; [[ " $SBS_MODELS " == *" $m "* ]] && extra="--sbs"
    "$PY" "$REPO/tools/vr/build_vr_media.py" --clip "$WORK/clips/$clip.mp4" --depth "$npz" \
      --model "$m" --out "$REPO/public/vr/media" $extra | tail -1 | cut -c1-70
  done
done
