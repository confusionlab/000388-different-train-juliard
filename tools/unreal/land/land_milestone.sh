#!/bin/bash
# Milestone renders of the land in the MH project (slot claim / DONE like land_mh.sh):
#   bash tools/unreal/land/land_milestone.sh <tag>
# CLIPS (default Warm:Default:0-1699,Warm:Window:0-1699) Lumen review 1280x720 + the recording -> mp4;
# STILLS (default Warm/Noir x Default/Window at 720 and 1340) path-traced 1280x720, LAND_SPP 64.
# Frames on C: (FR), mp4 / stills / sheet to T:/unreal/musician/landscape/renders/<tag>/.
set -e
export MSYS_NO_PATHCONV=1
TAG=${1:?tag}; CLIPS=${CLIPS:-Warm:Default:0-1699,Warm:Window:0-1699}
STILLS=${STILLS:-Warm:Default:720-720,Warm:Window:720-720,Noir:Default:720-720,Warm:Default:1340-1340,Warm:Window:1340-1340,Noir:Default:1340-1340}
H="$(cygpath -m "$(cd "$(dirname "$0")" && pwd)")"; P=T:/unreal/musician/PROGRESS.md
FR="C:/Users/Kiha Ahn/Unreal/_land_renders/$TAG"; OUT=T:/unreal/musician/landscape/renders/$TAG; mkdir -p "$FR" $OUT
held() { grep -E "\[[a-z0-9-]+\] (CLAIM|DONE) MH project" $P | sed -E 's/.*\[([a-z0-9-]+)\] (CLAIM|DONE) MH project.*/\1 \2/' | awk '{s[$1]=$2} END {for (k in s) if (s[k]=="CLAIM" && k!="landscape") print k}'; }
busy() { powershell -NoProfile -Command "@(Get-CimInstance Win32_Process -Filter \"Name like 'UnrealEditor%'\" | Where-Object { \$_.CommandLine -like '*DifferentTrains_MH.uproject*' }).Count"; }
until [ -z "$(held)" ] && busy | grep -q "^0"; do sleep 30; done; sleep 60
until [ -z "$(held)" ] && busy | grep -q "^0"; do sleep 30; done
echo "- $(date '+%Y-%m-%d %H:%M') [landscape] CLAIM MH project ~150 min: land_milestone.sh $TAG = land MILESTONE renders of DT_Main (read-only): Lumen review 1280x720 $CLIPS with the recording + path-traced stills ($STILLS). Please hold MH runs until my DONE line." >> $P
trap 'echo "- $(date "+%Y-%m-%d %H:%M") [landscape] DONE MH project (land_milestone.sh $TAG; ended early)" >> $P' ERR
t0=$(date +%s)
AUDIO=1 LAND_WARMUP=32 LAND_TIMEOUT=${LAND_TIMEOUT:-20000} bash "$H/land_render.sh" "$CLIPS" review 1280x720 mh "$FR/clips" | tail -4
echo "clips $(( $(date +%s) - t0 )) s"; t1=$(date +%s)
LAND_SPP=${LAND_SPP:-64} LAND_WARMUP=16 bash "$H/land_render.sh" "$STILLS" pathtraced 1280x720 mh "$FR/stills" | tail -2
echo "stills $(( $(date +%s) - t1 )) s"
trap - ERR
echo "- $(date '+%Y-%m-%d %H:%M') [landscape] DONE MH project (land_milestone.sh $TAG)" >> $P
cp "$FR"/clips/*.mp4 $OUT/ 2>/dev/null || true
find "$FR/stills" -name "*.png" -exec cp {} $OUT/ \;
ls -la $OUT
