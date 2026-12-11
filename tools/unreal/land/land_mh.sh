#!/bin/bash
# Install / update the land in the MH project (DifferentTrains_MH, DT_Main) with the slot discipline of T:\unreal\musician\PROGRESS.md.
#   bash tools/unreal/land/land_mh.sh [stages=textures,meshes,materials,level,sequences] ["<check render jobs>"] [minutes=40]
# Waits until no other agent holds the MH slot (last CLAIM without DONE) and no Unreal process has the project open, then a 60 s gap,
# CLAIMs, backs up DT_Main + the look sublevels + the master sequences (T:\unreal\musician\landscape\backup\mh_<stamp>\), installs,
# fills the shader cache, renders the check jobs (land_render.sh, START_MAP = empty map) and writes DONE.
set -e
export MSYS_NO_PATHCONV=1 TZ=KST-9
STAGES=${1:-textures,meshes,materials,level,sequences}; JOBS=${2:-}; MIN=${3:-40}
H="$(cygpath -m "$(cd "$(dirname "$0")" && pwd)")"
P=T:/unreal/musician/PROGRESS.md; MHP="C:/Users/Kiha Ahn/Unreal/DifferentTrains_MH"
held() { grep -E "\[[a-z0-9-]+\] (CLAIM|DONE) MH project" $P | sed -E 's/.*\[([a-z0-9-]+)\] (CLAIM|DONE) MH project.*/\1 \2/' | awk '{s[$1]=$2} END {for (k in s) if (s[k]=="CLAIM" && k!="landscape") print k}'; }
busy() { powershell -NoProfile -Command "@(Get-CimInstance Win32_Process -Filter \"Name like 'UnrealEditor%'\" | Where-Object { \$_.CommandLine -like '*DifferentTrains_MH.uproject*' }).Count"; }
echo "waiting for the MH slot $(date)"
until [ -z "$(held)" ] && busy | grep -q "^0"; do sleep 30; done
sleep 60
until [ -z "$(held)" ] && busy | grep -q "^0"; do sleep 30; done
echo "- $(date '+%Y-%m-%d %H:%M') [landscape] CLAIM MH project ~$MIN min: land_mh.sh = install the 3D land (stages $STAGES: /Game/Land, sublevel DT_Land, land track + MPC_Land keys in every SEQ_*, old cards hidden) + shader fill${JOBS:+ + check renders}. Please hold MH runs until my DONE line." >> $P
trap 'echo "- $(date "+%Y-%m-%d %H:%M") [landscape] DONE MH project (land_mh.sh; ended early - see T:/unreal/musician/landscape/logs)" >> $P' ERR
B=T:/unreal/musician/landscape/backup/mh_$(date +%m%d_%H%M); mkdir -p $B/Maps $B/Seq
cp "$MHP/Content/DT/Maps/"*.umap $B/Maps/; cp -r "$MHP/Content/DT/Seq/." $B/Seq/
[ -d "$MHP/Content/Land/Maps" ] && mkdir -p $B/LandMaps && cp "$MHP/Content/Land/Maps/"*.umap $B/LandMaps/ || true
echo "backup $B"
t0=$(date +%s)
powershell -ExecutionPolicy Bypass -File "$H/land.ps1" land_install.py -Project mh -Cmd -Timeout 3600 -Set "LAND_STAGES=$STAGES" > /dev/null
tail -1 T:/unreal/musician/landscape/logs/land.log
tail -1 T:/unreal/musician/landscape/logs/land.log | grep -q "INSTALL OK" || { tail -8 T:/unreal/musician/landscape/logs/land.log; false; }
echo "install $(( $(date +%s) - t0 )) s"
JOBS=${JOBS:-Warm:Default:700-704}              # always at least one check frame (it also fills the shader cache)
LAND_SHADERS=1 bash "$H/land_render.sh" "$JOBS" review 960x540 mh "T:/unreal/musician/landscape/renders/mh_$(date +%m%d_%H%M)" | tail -3
trap - ERR
echo "- $(date '+%Y-%m-%d %H:%M') [landscape] DONE MH project (land_mh.sh)" >> $P
echo "land_mh done $(( $(date +%s) - t0 )) s"
