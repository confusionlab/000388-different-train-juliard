#!/bin/bash
# [integration] The whole carriage chain in one command (detached; ~2.5 h: bakes 10 min, garment sims 50 min, Unreal 50 min, renders 60 min):
#   nohup bash tools/musician/perf/perf_all.sh <name> [score.json] [from-stage] > T:/unreal/musician/integration/logs/perf_all_<name>.log 2>&1 &
# stages: bake (run_bake.sh + check_skin.mjs) -> cloth (cloth_sim_all.ps1 -Bake <bake> -Out $CLOTH_ROOT/<p>_<name>, four players at once,
# waits) -> unreal (perf_unreal.sh backup,anim,cloth,scene,props,hands,check,scenecheck) -> render (perf_render.sh <name>).
# Real score: score_import.py ... --align, score_from_capture.mjs --score <aligned.json>, then this with <aligned>_hinted.json.
export MSYS_NO_PATHCONV=1 TZ=KST-9
NAME=${1:?name}; SCORE=${2:-T:/unreal/musician/integration/score/carriage_transcribed.json}; FROM=${3:-bake}
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../../.." && pwd)"; REPO_W="$(cd "$REPO" && pwd -W 2>/dev/null || echo "$REPO")"
BAKE=T:/unreal/musician/integration/bake/$NAME; L=T:/unreal/musician/integration/logs; RUN=T:/unreal/musician/integration/run
export CLOTH_ROOT=${CLOTH_ROOT:-C:/Users/Kiha Ahn/Unreal/_integration_cloth}
mkdir -p $RUN $L
# run copies of the chain scripts (bash reads a script while it runs: editing the repo copy must not touch a running chain)
cp "$HERE/perf_unreal.sh" $RUN/perf_unreal_$NAME.sh; cp "$HERE/perf_render.sh" $RUN/perf_render_$NAME.sh
order="bake cloth unreal render"; go=0
for s in $order; do [ $s = $FROM ] && go=1; [ $go = 1 ] || continue
  echo "== $s $(date)"
  case $s in
    bake)  bash "$HERE/run_bake.sh" $NAME $SCORE && node "$REPO_W/tools/musician/perf/check_skin.mjs" $BAKE > $L/check_skin_$NAME.log 2>&1
           grep -q done $L/bake_$NAME/chain.log && ls $BAKE/cello_anim.json $BAKE/violin_right_anim.json $BAKE/violin_left_anim.json $BAKE/viola_right_anim.json >/dev/null || { echo "bake failed"; exit 1; } ;;
    cloth) for p in cellist violin_right violin_left viola_right; do
             powershell -NoProfile -Command "Start-Process powershell -ArgumentList '-ExecutionPolicy Bypass -File \"$REPO_W/tools/unreal/metahuman/cloth_sim_all.ps1\" -Player $p -Bake $BAKE -Out \"$CLOTH_ROOT/${p}_$NAME\"' -WindowStyle Hidden"
             sleep 20
           done
           for p in cellist violin_right violin_left viola_right; do
             until grep -q "export exit" "$CLOTH_ROOT/${p}_$NAME/logs/chain_s1.log" 2>/dev/null; do sleep 60; done; echo "cloth $p $(date)"
           done ;;
    unreal) CLOTH_TAG=_s1 CLAIM_MIN=60 bash $RUN/perf_unreal_$NAME.sh $BAKE backup,anim,cloth,scene,props,hands,check,scenecheck > $L/perf_unreal_$NAME.log 2>&1
            grep -q "PERF UNREAL DONE" $L/perf_unreal_$NAME.log || { echo "unreal chain failed"; exit 1; } ;;
    render) bash $RUN/perf_render_$NAME.sh $NAME > $L/perf_render_$NAME.log 2>&1 ;;
  esac
done
echo "PERF ALL DONE $(date)"
