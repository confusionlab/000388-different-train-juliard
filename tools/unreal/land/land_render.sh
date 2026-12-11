#!/bin/bash
# Quick land renders (lab by default): queue + Movie Render Queue run + a contact sheet / mp4 per job.
#   bash tools/unreal/land/land_render.sh "<jobs>" [quality=review] [res=960x540] [project=lab|mh] [out]
#   jobs: Look:Camera:a-b[,...]   e.g. "Warm:Default:200-260,Warm:Window:200-260"
# Env: LAND_SHADERS=1 (fill the shader cache first), LAND_SPP, LAND_TEMPORAL, LAND_WARMUP, LAND_TAG, AUDIO=1 (mux the recording into the mp4).
set -e
export MSYS_NO_PATHCONV=1
JOBS=${1:?jobs}; Q=${2:-review}; RES=${3:-960x540}; PROJ=${4:-lab}; OUT=${5:-T:/unreal/musician/landscape/renders/quick_$(date +%m%d_%H%M%S)}
H="$(cygpath -m "$(cd "$(dirname "$0")" && pwd)")"; M="$H/../metahuman"
case $PROJ in lab) UP="C:/Users/Kiha Ahn/Unreal/DT_LandLab/DT_LandLab.uproject";; mh) UP="C:/Users/Kiha Ahn/Unreal/DifferentTrains_MH/DifferentTrains_MH.uproject";; *) UP=$PROJ;; esac
SET="LAND_JOBS=$JOBS;LAND_QUALITY=$Q;LAND_RES=$RES;LAND_OUT=$OUT;LAND_SPP=${LAND_SPP:-64};LAND_WARMUP=${LAND_WARMUP:-32}"
[ -n "$LAND_TEMPORAL" ] && SET="$SET;LAND_TEMPORAL=$LAND_TEMPORAL"
[ -n "$LAND_TAG" ] && SET="$SET;LAND_TAG=$LAND_TAG"
[ -n "$LAND_BUFFERS" ] && SET="$SET;LAND_BUFFERS=$LAND_BUFFERS"
[ -n "$LAND_CVARS" ] && SET="$SET;LAND_CVARS=$LAND_CVARS"
powershell -ExecutionPolicy Bypass -File "$H/land.ps1" land_queue.py -Project "$UP" -Cmd -Timeout 600 -Set "$SET" > /dev/null
tail -2 T:/unreal/musician/landscape/logs/land.log | grep -q "QUEUE OK" || { echo "queue failed"; tail -20 T:/unreal/musician/landscape/logs/land.log; exit 1; }
SH=""; [ "${LAND_SHADERS:-0}" = "1" ] && SH="-Shaders"
t0=$(date +%s)
powershell -ExecutionPolicy Bypass -File "$M/mh_render.ps1" -Project "$UP" -Map /Engine/Maps/Entry -Res $RES $SH -Queue T:/unreal/musician/landscape/render_queue.txt -Stamp land_$(date +%m%d_%H%M%S) -Timeout ${LAND_TIMEOUT:-7200}
echo "render wall time $(( $(date +%s) - t0 )) s"
PY=T:/dt-work/venv/Scripts/python.exe
for d in "$OUT"/*/; do
  n=$(ls "$d"/*.png 2>/dev/null | wc -l); [ $n -gt 0 ] || continue
  first=$(ls "$d"/*.png | head -1); base=$(basename "$first" | sed -E 's/\.[0-9]{4}\.png$//'); a=$(basename "$first" | sed -E 's/.*\.([0-9]{4})\.png$/\1/')
  if [ $n -gt 8 ]; then
    if [ "${AUDIO:-0}" = "1" ]; then
      t0a=$(awk "BEGIN{printf \"%.4f\", $((10#$a))*1001/30000}")
      ffmpeg -y -loglevel error -framerate 30000/1001 -start_number $((10#$a)) -i "$d/$base.%04d.png" -ss $t0a -i T:/unreal/metahuman/src/audio/quartet.wav -map 0:v -map 1:a -shortest -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k "${d%/}.mp4"
    else
      ffmpeg -y -loglevel error -framerate 30000/1001 -start_number $((10#$a)) -i "$d/$base.%04d.png" -c:v libx264 -crf 18 -pix_fmt yuv420p "${d%/}.mp4"
    fi
    echo "mp4 ${d%/}.mp4"
  fi
done
"$PY" -I -c "
import glob,sys
from PIL import Image
out=sys.argv[1]; ims=[]
for d in sorted(glob.glob(out+'/*/')):
  fs=sorted(glob.glob(d+'*.png'))
  if fs: ims.append(Image.open(fs[len(fs)//2]).convert('RGB'))
if ims:
  w,h=ims[0].size; cols=min(2,len(ims)); rows=(len(ims)+cols-1)//cols
  s=Image.new('RGB',(w*cols,h*rows))
  for i,im in enumerate(ims): s.paste(im.resize((w,h)),((i%cols)*w,(i//cols)*h))
  s.save(out+'/sheet.jpg',quality=88); print('sheet',out+'/sheet.jpg')
" "$OUT"
