#!/bin/bash
# The whole land chain: plan -> Blender geometry -> Unreal install -> (optional) quick render.
#   bash tools/unreal/land/land_chain.sh [project=lab|mh] [stages=meshes,materials,level,sequences] ["<render jobs>"] [out]
# PLAN=0 / BLEND=0 skip those steps; BLEND_ONLY="terrain,..." builds only some groups. In the MH project claim the slot first.
set -e
export MSYS_NO_PATHCONV=1
PROJ=${1:-lab}; STAGES=${2:-meshes,materials,level,sequences}; JOBS=${3:-}; OUT=${4:-T:/unreal/musician/landscape/renders/chain_$(date +%m%d_%H%M%S)}
H="$(cygpath -m "$(cd "$(dirname "$0")" && pwd)")"
PY=T:/dt-work/venv/Scripts/python.exe; BL="C:/Program Files/Blender Foundation/Blender 5.2/blender.exe"
t0=$(date +%s)
if [ "${PLAN:-1}" = "1" ]; then "$PY" -I "$H/land_plan.py" | head -2; fi
if [ "${BLEND:-1}" = "1" ]; then "$BL" -b --factory-startup -P "$H/bl_land_build.py" -- ${BLEND_ONLY:+--only $BLEND_ONLY} 2>&1 | grep -E "DONE|Traceback|Error" ; fi
echo "plan + blender $(( $(date +%s) - t0 )) s"
case $PROJ in lab) UP="C:/Users/Kiha Ahn/Unreal/DT_LandLab/DT_LandLab.uproject";; mh) UP="C:/Users/Kiha Ahn/Unreal/DifferentTrains_MH/DifferentTrains_MH.uproject";; *) UP=$PROJ;; esac
powershell -ExecutionPolicy Bypass -File "$H/land.ps1" land_install.py -Project "$UP" -Cmd -Timeout 3600 -Set "LAND_STAGES=$STAGES" > /dev/null
tail -1 T:/unreal/musician/landscape/logs/land.log
tail -1 T:/unreal/musician/landscape/logs/land.log | grep -q "INSTALL OK" || { tail -6 T:/unreal/musician/landscape/logs/land.log; echo "chain FAILED"; exit 1; }
echo "install $(( $(date +%s) - t0 )) s"
if [ -n "$JOBS" ]; then LAND_SHADERS=1 bash "$H/land_render.sh" "$JOBS" review 960x540 "$PROJ" "$OUT" | tail -2; fi
echo "chain $(( $(date +%s) - t0 )) s"
