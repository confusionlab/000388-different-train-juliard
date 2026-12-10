#!/bin/bash
# [integration] The carriage bake into the MetaHuman project's DT_Main (DifferentTrains_MH; never the main project). Detached use:
#   nohup bash tools/musician/perf/perf_unreal.sh <bake dir> [stages] > <log> 2>&1 &
# stages (comma list, default anim,scene,props,check):
#   backup  file copy of the assets this chain replaces (DT_Main + looks, /Game/DT/Seq, /Game/MH/Seq, /Game/MH/<p>/anim) into
#           T:/unreal/musician/integration/backup/mh_pre_<bake>_<stamp>/ (restore = copy back with the editor closed) + asset copies
#           A_<p>_body -> A_<p>_body_procplay (ue_perf_scene.py MH_PERF_STEP=backup); always run before anim unless SKIP_BACKUP=1
#   anim    ue_anim.py per player: <bake>/<label>_anim.json -> /Game/MH/<p>/anim/A_<p>_body
#   scene   ue_mh_scene.py per player (MetaHuman at the seat on CoachRig, SEQ_MH_<p> rebuilt with the new body animation, subsequence
#           of every SEQ_<Look>_<Camera>) + ue_cloth.py scene (garment caches: CLOTH_TAG set -> the variant cloth/motion/<p>_<bake>
#           imported by the 'cloth' stage, else the deployed caches)
#   cloth   ue_cloth.py import,materials of the re-simulated garments (cloth_sim_all.ps1 -Bake <bake> output) into /Game/MH/<p>/cloth_<bake>/
#   seats   (PLACEMENT=<placement.json>, round 2) ue_perf_seats.py: chair mesh import, players moved to the placement's seats (old actor,
#           MetaHuman, garments, hat, accessories), chairs for "chair": true, coach cameras + their SEQ keys moved with the players
#   props   ue_perf_scene.py: instrument / bow (/ endpin) actors keyed from the bake, old players hidden
#   hands   ue_hands_cam.py with targets from the bake (hand_targets.mjs, the cellist, frames HAND_FRAMES)
#   check   ue_perf_scene.py MH_PERF_STEP=check (bones vs bake, prop keys vs bake) -> <bake>/ue_scene_check.json
#   scenecheck  ue_perf_scene.py MH_PERF_STEP=scene: SEQ_Warm_Close in the editor Sequencer, bones + props in each Body frame vs the bake
# The chain claims the MH project in T:/unreal/musician/PROGRESS.md as [integration], waits for other claims / open MH editors first.
export MSYS_NO_PATHCONV=1 TZ=KST-9      # PROGRESS.md times in KST like the other agents
BAKE=${1:?bake dir}; STAGES=${2:-anim,scene,props,check}
REPO="/c/Users/Kiha Ahn/code/000388-different-train-juliard"; REPO_W="C:/Users/Kiha Ahn/code/000388-different-train-juliard"; M="$REPO/tools/unreal/metahuman"; W=T:/unreal/metahuman; P=T:/unreal/musician/PROGRESS.md
PLAYERS=${PLAYERS:-cellist violin_right violin_left viola_right}
NAME=$(basename $BAKE); HAND_FRAMES=${HAND_FRAMES:-200,1400}
CLOTH_ROOT=${CLOTH_ROOT:-$W/cloth/motion}     # the cloth_sim_all.ps1 -Bake variant folders <root>/<p>_<bake> (-Out)
cd "$M"
mh() { powershell -ExecutionPolicy Bypass -File mh.ps1 "$@"; }
st() { grep -E "$1" $W/logs/mh.log | tail -1 | cut -c1-220; }
busy() { powershell -NoProfile -Command "@(Get-CimInstance Win32_Process -Filter \"Name like 'UnrealEditor%'\" | Where-Object { \$_.CommandLine -like '*DifferentTrains_MH.uproject*' }).Count"; }
held() { grep -E "\[[a-z0-9-]+\] (CLAIM|DONE) MH project" $P | sed -E 's/.*\[([a-z0-9-]+)\] (CLAIM|DONE) MH project.*/\1 \2/' | awk '{s[$1]=$2} END {for (k in s) if (s[k]=="CLAIM" && k!="integration") print k}'; }
label() { [ $1 = cellist ] && echo cello || echo $1; }
flags() { case $1 in cellist) echo "MH_HAT=1;MH_SKIN=mh";; viola_right) echo "MH_HAT=1;MH_SKIN=clothed";; *) echo "MH_HAT=0;MH_SKIN=clothed";; esac; }
has() { [[ ",$STAGES," == *",$1,"* ]]; }
echo "start $(date) bake $BAKE stages $STAGES"
until [ -z "$(held)" ] && busy | grep -q "^0"; do sleep 30; done
echo "- $(date '+%Y-%m-%d %H:%M') [integration] CLAIM MH project ~${CLAIM_MIN:-40} min: perf_unreal.sh $NAME ($STAGES): engine bake into DT_Main (anims, SEQ_MH_*, props, garments), backups first; no main project. Please hold MH runs until my DONE line." >> $P
if has anim && [ "${SKIP_BACKUP:-0}" != 1 ] || has backup; then
  C="/c/Users/Kiha Ahn/Unreal/DifferentTrains_MH/Content"; B=T:/unreal/musician/integration/backup/mh_pre_${NAME}_$(date +%m%d_%H%M)
  mkdir -p $B/DT $B/MH; cp -r "$C/DT/Maps" "$C/DT/Seq" $B/DT/; cp -r "$C/MH/Seq" $B/MH/
  for p in $PLAYERS; do mkdir -p $B/MH/$p; cp -r "$C/MH/$p/anim" $B/MH/$p/; done
  echo "backup -> $B ($(du -sh $B | cut -f1))"
  mh ../../musician/perf/ue_perf_scene.py -Cmd -Timeout 900 -Set "MH_PERF_BAKE=$BAKE;MH_PERF_STEP=backup;MH_PERF_PLAYERS=${PLAYERS// /,}"; st "PERF SCENE (OK|FAILED)"
fi
if has anim; then
  for p in $PLAYERS; do
    mh ue_anim.py -Cmd -Timeout 1800 -Set "MH_PLAYER=$p;MH_ANIM_JSON=$BAKE/$(label $p)_anim.json"; st "ANIM (OK|FAILED)"
  done
fi
if has cloth; then
  for p in $PLAYERS; do
    mh ue_cloth.py -NoLock -Timeout 1800 -Set "MH_PLAYER=$p;MH_CLOTH_DIR=$CLOTH_ROOT/${p}_$NAME;MH_CLOTH_DST=_$NAME;MH_CLOTH_STEPS=import,materials"; st "CLOTH (OK|FAILED)"
  done
fi
if has seats; then
  [ -n "$PLACEMENT" ] || { echo "seats: PLACEMENT not set"; exit 1; }
  mh ../../musician/perf/ue_perf_seats.py -Cmd -Timeout 900 -Set "MH_SEATS_STEP=chair;MH_SEATS_TO=$PLACEMENT"; st "PERF SEATS (OK|FAILED)"
  mh ../../musician/perf/ue_perf_seats.py -NoGpu -Timeout 900 -Set "MH_SEATS_STEP=apply;MH_SEATS_TO=$PLACEMENT"; st "PERF SEATS (OK|FAILED)"
fi
if has scene; then
  for p in $PLAYERS; do
    mh ue_mh_scene.py -NoLock -Timeout 900 -Set "MH_PLAYER=$p;$(flags $p);DT_SRC=$W/src"; st "SCENE (OK|FAILED)"
    if [ -n "$CLOTH_TAG" ]; then
      mh ue_cloth.py -NoLock -Timeout 900 -Set "MH_PLAYER=$p;MH_CLOTH_DIR=$CLOTH_ROOT/${p}_$NAME;MH_CLOTH_DST=_$NAME;MH_CLOTH_STEPS=scene"; st "CLOTH (OK|FAILED)"
    else
      mh ue_cloth.py -NoLock -Timeout 900 -Set "MH_PLAYER=$p;MH_CLOTH_STEPS=scene"; st "CLOTH (OK|FAILED)"
    fi
  done
fi
if has props; then
  mh ../../musician/perf/ue_perf_scene.py -NoGpu -Timeout 1800 -Set "MH_PERF_BAKE=$BAKE;MH_PERF_STEP=props;MH_PERF_PLAYERS=${PLAYERS// /,}"; st "PERF SCENE (OK|FAILED)"
fi
if has hands; then
  node "$REPO_W/tools/musician/perf/hand_targets.mjs" $BAKE $BAKE/hands_targets.json --label cello --frames $HAND_FRAMES ${PLACEMENT:+--placement $PLACEMENT}
  mh ue_hands_cam.py -NoLock -Timeout 900 -Set "MH_HANDS=$BAKE/hands_targets.json;MH_HAND_LOOKS=Warm,Noir"; st "HAND|OK|FAILED"
fi
if has check; then
  mh ../../musician/perf/ue_perf_scene.py -Cmd -Timeout 900 -Set "MH_PERF_BAKE=$BAKE;MH_PERF_STEP=check;MH_PERF_PLAYERS=${PLAYERS// /,}"; st "PERF SCENE (OK|FAILED)"
fi
if has scenecheck; then      # the real scene: SEQ_Warm_Close evaluated by the editor's Sequencer -> <bake>/ue_scene_scene.json
  mh ../../musician/perf/ue_perf_scene.py -NoGpu -Timeout 900 -Set "MH_PERF_BAKE=$BAKE;MH_PERF_STEP=scene;MH_PERF_PLAYERS=${PLAYERS// /,}"; st "PERF SCENE (OK|FAILED)"
fi
echo "- $(date '+%Y-%m-%d %H:%M') [integration] DONE MH project (perf_unreal.sh $NAME $STAGES)" >> $P
echo "PERF UNREAL DONE $(date)"
