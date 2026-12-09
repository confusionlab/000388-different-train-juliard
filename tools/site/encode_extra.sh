#!/bin/sh
# The report's process media (run by encode.sh, or on its own): depth models compared, body tracking, bow tracking,
# the bow-stroke model before / after, and two Unreal stills. -> .work/site/out/
set -e
cd "$(dirname "$0")/../.."
OUT=.work/site/out
mkdir -p "$OUT"
X264="-c:v libx264 -preset slow -crf 23 -pix_fmt yuv420p -movflags +faststart"
CAP="scale='min(1920,iw)':-2"
poster() { ffmpeg -y -loglevel error -ss "${2:-1}" -i "$OUT/$1.mp4" -frames:v 1 -vf "scale=1280:-2" -q:v 4 "$OUT/$1.jpg"; }
vid() { ffmpeg -y -loglevel error -i "$2" -map 0:v -vf "$CAP" -an $X264 "$OUT/$1.mp4"; poster "$1" "${3:-1}"; }
vid depth_models public/vr/media/quartet_color/compare_grid.mp4
vid mocap T:/dt-work/mocap/out_perf/check/overlay.mp4 3
vid bow_tracking T:/dt-work/quartet3d/perf/bow2d/overlay.mp4 3
# the bow-stroke review without its internal labels, as Before | After
FONT="fontfile='C\:/Windows/Fonts/segoeui.ttf'"
tag() { echo "drawtext=$FONT:text='$1':x=$2:y=h-th-20:fontsize=24:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=10"; }
ffmpeg -y -loglevel error -i .work/corr/bow_review_cellist_r3.mp4 -map 0:v -an   -vf "crop=1920:620:0:58,$(tag Before 24),$(tag After 984)" $X264 "$OUT/bow_model.mp4"
poster bow_model 2
ffmpeg -y -loglevel error -i T:/unreal/renders/contact_sheet.jpg -vf "scale=1920:-2" -q:v 3 "$OUT/unreal_stills.jpg"
ffmpeg -y -loglevel error -i T:/unreal/renders/Noir/stills_pathtraced/SEQ_Noir_PT_Window.0200.png -q:v 3 "$OUT/unreal_window.jpg"
ls -la "$OUT" | grep -E "depth_models|mocap|bow_tracking|bow_model|unreal_"
