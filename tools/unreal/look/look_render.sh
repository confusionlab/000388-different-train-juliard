#!/bin/bash
# [look] quick renders of DT_Main (MH project) with optional runtime overrides (ue_look_hook.py), under a [look] slot claim.
#   JOBS="Warm:Default:200-200,Warm:Close:200-200" Q=review RES=960x540 OPS=<ops.json or empty> bash look_render.sh <tag>
#   VARIANTS="a:ops_a.json b:ops_b.json"   several hook variants in one claim (one render each; '-' = no hook)
#   SPP (path tracer spatial samples, default 32), TEMPORAL, WARMUP, SHADERS=1 (fill the DDC first), CLAIM=0 (caller holds the slot)
# Output: T:/unreal/musician/look/renders/<tag>/<variant>/<Look>/... ; frames on C: (FR_ROOT) are copied there.
export MSYS_NO_PATHCONV=1
TAG=${1:?tag}; JOBS=${JOBS:-Warm:Default:200-200,Warm:Close:200-200}; Q=${Q:-review}; RES=${RES:-960x540}
REPO_W="C:/Users/Kiha Ahn/code/000388-different-train-juliard"; M="$REPO_W/tools/unreal/metahuman"; L="$REPO_W/tools/unreal/look"
P=T:/unreal/musician/PROGRESS.md; OUT=T:/unreal/musician/look/renders/$TAG; FR="C:/Users/Kiha Ahn/Unreal/_look_renders/$TAG"
mkdir -p "$OUT" "$FR"; cd "$M"
VARIANTS=${VARIANTS:-"main:${OPS:--}"}
busy() { powershell -NoProfile -Command "@(Get-CimInstance Win32_Process -Filter \"Name like 'UnrealEditor%'\" | Where-Object { \$_.CommandLine -like '*DifferentTrains_MH.uproject*' }).Count"; }
held() { grep -E "\[[a-z0-9-]+\] (CLAIM|DONE) MH project" $P | sed -E 's/.*\[([a-z0-9-]+)\] (CLAIM|DONE) MH project.*/\1 \2/' | awk '{s[$1]=$2} END {for (k in s) if (s[k]=="CLAIM" && k!="look") print k}'; }
if [ "${CLAIM:-1}" = 1 ]; then
  sleep ${GAP:-60}                       # leave the slot to other agents between my claims (their pollers need a window)
  until [ -z "$(held)" ] && busy | grep -q "^0"; do sleep 20; done
  echo "- $(date '+%Y-%m-%d %H:%M') [look] CLAIM MH project ~${MINUTES:-10} min: look_render.sh $TAG ($Q $RES, $JOBS; read-only renders of DT_Main, runtime overrides only, gpu.lock)" >> $P
fi
SH=""; [ "${SHADERS:-0}" = 1 ] && SH="-Shaders"
for v in $VARIANTS; do
  name=${v%%:*}; ops=${v#*:}
  env_set="MH_JOBS=$JOBS;MH_QUALITY=$Q;MH_RES=$RES;MH_OUTROOT=$FR/$name;MH_SPP=${SPP:-32}"
  [ -n "$TEMPORAL" ] && env_set="$env_set;MH_TEMPORAL=$TEMPORAL"; [ -n "$WARMUP" ] && env_set="$env_set;MH_WARMUP=$WARMUP"
  powershell -ExecutionPolicy Bypass -File mh.ps1 ue_mh_queue.py -Cmd -Timeout 590 -Set "$env_set" | tail -1
  cp T:/unreal/metahuman/render_queue.txt "$FR/q_$name.txt"
  if [ "$ops" != "-" ]; then export MH_RT=look MH_RT_HOOK="$L/ue_look_hook.py" LK_OPS="$(cd "$(dirname "$ops")"; pwd -W)/$(basename "$ops")"; else unset MH_RT MH_RT_HOOK LK_OPS; fi
  t0=$(date +%s)
  powershell -ExecutionPolicy Bypass -File mh_render.ps1 -Map /Engine/Maps/Entry -Res $RES $SH -Queue "$FR/q_$name.txt" -Stamp look_${TAG}_$name -Timeout ${TIMEOUT:-3600} | tail -1
  echo "variant $name render $(( $(date +%s) - t0 )) s"; SH=""
  grep -h "\[LK\]" T:/unreal/metahuman/logs/render_look_${TAG}_$name.log | cut -c1-400 | tail -4
  mkdir -p "$OUT/$name"; (cd "$FR/$name" && find . -name "*.png" -not -path "*frames_*" | while read f; do cp "$f" "$OUT/$name/$(echo ${f#./} | tr '/' '_')"; done)
done
unset MH_RT MH_RT_HOOK LK_OPS
[ "${CLAIM:-1}" = 1 ] && echo "- $(date '+%Y-%m-%d %H:%M') [look] DONE MH project (look_render.sh $TAG)" >> $P
ls "$OUT"/*/ | head -40
