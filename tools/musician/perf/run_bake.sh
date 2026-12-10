#!/bin/bash
# [integration] The carriage bake of all four players (tools/musician/perf/bake_perf.mjs in parallel) + the capsule cross-check.
#   bash tools/musician/perf/run_bake.sh <name> [score.json] [git rev, default HEAD]
# The engine runs from a snapshot of the COMMITTED engine (git archive <rev> -> T:/unreal/musician/integration/engine/<sha>), so other
# agents' uncommitted edits in the shared checkout never get into a bake. Output T:/unreal/musician/integration/bake/<name>/, logs
# T:/unreal/musician/integration/logs/bake_<name>/. Then: node tools/musician/perf/check_skin.mjs <bake dir> (real-skin check).
NAME=${1:?name}; SCORE=${2:-T:/unreal/musician/integration/score/carriage_transcribed.json}; REV=${3:-HEAD}
REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
SHA=$(git -C "$REPO" rev-parse --short $REV); ENG=T:/unreal/musician/integration/engine/$SHA
OUT=T:/unreal/musician/integration/bake/$NAME; LOG=T:/unreal/musician/integration/logs/bake_$NAME
if [ ! -d $ENG ]; then mkdir -p $ENG && git -C "$REPO" archive $REV src/musician src/train tools/musician | tar -x -C $ENG; fi
mkdir -p $OUT $LOG; cd $ENG || exit 1
echo "start $(date) engine $SHA score $SCORE" > $LOG/chain.log
for p in cellist violin_right violin_left viola_right; do
  node tools/musician/perf/bake_perf.mjs --player $p --score $SCORE --out $OUT ${STYLE:+--style $STYLE} > $LOG/$p.log 2>&1 &
done
wait
node tools/musician/perf/check_perf.mjs $OUT --score $SCORE > $LOG/check.log 2>&1
echo "done $(date)" >> $LOG/chain.log
