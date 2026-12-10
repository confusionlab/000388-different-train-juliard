#!/bin/bash
# [integration] Renders of the carriage with the engine's performance (MH project DT_Main; run perf_unreal.sh first):
#   nohup bash tools/musician/perf/perf_render.sh <tag> > <log> 2>&1 &
#   STILLS (default 200,1400): path-traced stills (MH_SPP, default 128) of Warm / Noir x Close, Default, HandBow, HandNeck
#   CLIP   (default 1300-1599): Lumen 'final' clip of CLIP_CAMS (default Warm:Close,Warm:Default), encoded with the real recording
#          (T:/unreal/metahuman/src/audio/quartet.wav; frame k at k * 1001 / 30000 s)
#   quick checks (speed policy): STILL_Q=review RES=960x540 STILL_CAMS=Warm:Default,Warm:Close NO_CLIP=1 (Lumen review stills, no clip)
#   START_MAP=/Engine/Maps/Entry: start the render editor on an empty map (MRQ loads DT_Main for the job; tearing down a start-up DT_Main
#   with freshly imported geometry caches crashed twice in GeometryCache.dll, "array index 0 of size 0", rounds 1 and 2)
#   frames go to FRAMES_ROOT (C:, T: is nearly full); stills, MP4s and the review sheet to T:/unreal/musician/integration/renders/<tag>/
export MSYS_NO_PATHCONV=1 TZ=KST-9      # PROGRESS.md times in KST like the other agents
TAG=${1:?tag}; STILLS=${STILLS:-200,1400}; CLIP=${CLIP:-1300-1599}; CLIP_CAMS=${CLIP_CAMS:-Warm:Close,Warm:Default}; CLIP_Q=${CLIP_Q:-final}; SPP=${MH_SPP:-128}
STILL_Q=${STILL_Q:-pathtraced}; RES=${RES:-1920x1080}; STILL_CAMS=${STILL_CAMS:-Warm:Close,Warm:Default,Warm:HandBow,Warm:HandNeck,Noir:Close,Noir:Default,Noir:HandBow,Noir:HandNeck}
REPO="/c/Users/Kiha Ahn/code/000388-different-train-juliard"; REPO_W="C:/Users/Kiha Ahn/code/000388-different-train-juliard"; M="$REPO/tools/unreal/metahuman"; W=T:/unreal/metahuman; P=T:/unreal/musician/PROGRESS.md
FR=${FRAMES_ROOT:-C:/Users/Kiha Ahn/Unreal/_integration_renders}/$TAG; OUT=T:/unreal/musician/integration/renders/$TAG; Q=T:/unreal/musician/integration/run
PY=T:/dt-work/venv/Scripts/python.exe; AUDIO=${AUDIO:-T:/unreal/metahuman/src/audio/quartet.wav}
mkdir -p "$FR" $OUT $Q; cd "$M"
mh() { powershell -ExecutionPolicy Bypass -File mh.ps1 "$@"; }
st() { grep -E "$1" $W/logs/mh.log | tail -1 | cut -c1-220; }
busy() { powershell -NoProfile -Command "@(Get-CimInstance Win32_Process -Filter \"Name like 'UnrealEditor%'\" | Where-Object { \$_.CommandLine -like '*DifferentTrains_MH.uproject*' }).Count"; }
held() { grep -E "\[[a-z0-9-]+\] (CLAIM|DONE) MH project" $P | sed -E 's/.*\[([a-z0-9-]+)\] (CLAIM|DONE) MH project.*/\1 \2/' | awk '{s[$1]=$2} END {for (k in s) if (s[k]=="CLAIM" && k!="integration") print k}'; }
echo "start $(date) tag $TAG"
until [ -z "$(held)" ] && busy | grep -q "^0"; do sleep 30; done
echo "- $(date '+%Y-%m-%d %H:%M') [integration] CLAIM MH project ~60 min: perf_render.sh $TAG = path-traced stills (frames $STILLS: Warm/Noir Close, Default, HandBow, HandNeck) + Lumen clip $CLIP ($CLIP_CAMS) of DT_Main (renders take gpu.lock). Please hold MH runs until my DONE line." >> $P
J=""
for f in ${STILLS//,/ }; do for lc in ${STILL_CAMS//,/ }; do J="$J,$lc:$f-$f"; done; done
mh ue_mh_queue.py -Cmd -Timeout 590 -Set "MH_JOBS=${J#,};MH_QUALITY=$STILL_Q;MH_SPP=$SPP;MH_RES=$RES;MH_OUTROOT=$FR/stills"; st "QUEUE (OK|FAILED)"
cp $W/render_queue.txt $Q/q_stills_$TAG.txt
powershell -ExecutionPolicy Bypass -File mh_render.ps1 -Map ${START_MAP:-/Game/DT/Maps/DT_Main} -Res $RES -Shaders -Queue $Q/q_stills_$TAG.txt -Stamp perf_stills_$TAG -Timeout 5400
if [ "${NO_CLIP:-0}" != 1 ]; then
J=""; for lc in ${CLIP_CAMS//,/ }; do J="$J,$lc:$CLIP"; done
mh ue_mh_queue.py -Cmd -Timeout 590 -Set "MH_JOBS=${J#,};MH_QUALITY=$CLIP_Q;MH_RES=${CLIP_RES:-1920x1080};MH_OUTROOT=$FR/clip"; st "QUEUE (OK|FAILED)"
cp $W/render_queue.txt $Q/q_clip_$TAG.txt
powershell -ExecutionPolicy Bypass -File mh_render.ps1 -Map ${START_MAP:-/Game/DT/Maps/DT_Main} -Res ${CLIP_RES:-1920x1080} -Queue $Q/q_clip_$TAG.txt -Stamp perf_clip_$TAG -Timeout 7200
fi
echo "- $(date '+%Y-%m-%d %H:%M') [integration] DONE MH project (perf_render.sh $TAG)" >> $P
# ---- media (no MH slot needed)
a=${CLIP%-*}; b=${CLIP#*-}
for lc in ${CLIP_CAMS//,/ }; do
  l=${lc%:*}; c=${lc#*:}
  d=$(ls -d "$FR/clip/$l/frames_${c}$([ $CLIP_Q = review ] || echo _$CLIP_Q)" 2>/dev/null) || continue
  t0=$(awk "BEGIN{printf \"%.4f\", $a*1001/30000}")
  ffmpeg -y -loglevel error -framerate 30000/1001 -start_number $a -i "$d/SEQ_${l}_${c}.%04d.png" -ss $t0 -i $AUDIO -map 0:v -map 1:a -shortest \
    -c:v libx264 -crf 17 -pix_fmt yuv420p -c:a aac -b:a 192k $OUT/${l}_${c}_${a}-${b}.mp4 && echo "encoded $OUT/${l}_${c}_${a}-${b}.mp4"
done
find "$FR/stills" -name "*.png" -exec cp {} $OUT/ \;
"$PY" "$REPO_W/tools/musician/perf/review_sheet.py" $OUT --stills $STILLS --out $OUT/review_sheet.jpg && echo "sheet $OUT/review_sheet.jpg"
echo "PERF RENDER DONE $(date)"
