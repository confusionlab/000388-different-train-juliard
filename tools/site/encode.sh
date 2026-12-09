#!/bin/sh
# Encodes the report's videos -> .work/site/out/<name>.mp4 + <name>.jpg (poster), ready for tools/site/upload.mjs.
# Everything is capped at 1080p.
#   node tools/site/record.mjs flat depth pano coach_video bow_video     (footage-based shots, .work/site/rec/<shot>/)
#   powershell -File tools/unreal/dt.ps1 render -Jobs "Warm:Aisle:clip,Warm:Close:clip" -Quality review
#   powershell -File tools/unreal/dt.ps1 encode -Jobs "Warm:Aisle,Warm:Close" -Quality review
#   sh tools/site/encode.sh
# The 3D quartet comes from the Unreal renders in T:/unreal (docs/UNREAL.md); the AI-stereo wiggle from public/vr/media.
set -e
cd "$(dirname "$0")/../.."
REC=.work/site/rec
OUT=.work/site/out
mkdir -p "$OUT"
FONT="fontfile='C\:/Windows/Fonts/segoeui.ttf'"
X264="-c:v libx264 -preset slow -crf 23 -pix_fmt yuv420p -movflags +faststart"
AAC="-c:a aac -b:a 128k"
FPS=30000/1001
CAP="scale='min(1920,iw)':-2"
tag() { echo "drawtext=$FONT:text='$1':x=24:y=h-th-24:fontsize=24:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=10"; }
poster() { ffmpeg -y -loglevel error -ss "${2:-1}" -i "$OUT/$1.mp4" -frames:v 1 -vf "scale=1280:-2" -q:v 4 "$OUT/$1.jpg"; }

# a recorded shot, with the sound of the media it shows (its URL -> public/...)
shot() {
  set -- "$1" $(node -e "const m=require('./$REC/$1.json');console.log('public'+decodeURIComponent(new URL(m.media).pathname), m.t0, m.dur)")
  ffmpeg -y -loglevel error -framerate $FPS -i "$REC/$1/%04d.jpg" -ss "$3" -t "$4" -i "$2" \
    -map 0:v -map 1:a? -vf "$CAP" $X264 $AAC -shortest "$OUT/$1.mp4"
  poster "$1"
}
for s in flat depth pano coach_video; do
  if [ -f "$REC/$s.json" ]; then shot "$s"; fi
done

# AI stereo on a flat screen: the left and right eye alternating (a "wigglegram")
SP=public/vr/media/quartet_color/stereopilot_wide_sbs.mp4
ffmpeg -y -loglevel error -i "$SP" -filter_complex \
  "[0:v]split[s0][s1];[s0]crop=iw/2:ih:0:0[l];[s1]crop=iw/2:ih:iw/2:0[r];[l][r]overlay=enable='eq(mod(floor(n/5),2),1)',scale=1920:-2[v]" \
  -map "[v]" -map 0:a? $X264 $AAC "$OUT/stereo.mp4"
poster stereo 1

# the 3D quartet: Unreal renders (frames 150-299 of the 1700-frame performance)
U=T:/unreal/renders/Warm
UD=$U/Warm_Default_clip_final.mp4
UA=$U/Warm_Aisle_clip.mp4
UC=$U/Warm_Close_clip.mp4
UN=T:/unreal/renders/Noir/Noir_Default_clip_final.mp4
[ -f "$UA" ] || UA=$UD
[ -f "$UC" ] || UC=$UD
ffmpeg -y -loglevel error -i "$UA" -vf "$CAP" -map 0:v -map 0:a? $X264 $AAC "$OUT/coach_3d.mp4"
poster coach_3d 2

# hero: the source footage | the same frames in 3D (ref.mp4 holds the same 1700 frames: frame k = k / 29.97 s)
REF=public/train/quartet3d/ref.mp4
ffmpeg -y -loglevel error -ss 5.005 -t 5.005 -i "$REF" -i "$UD" -filter_complex \
  "[0:v]scale=960:540,setsar=1,$(tag 'Footage')[a];[1:v]scale=960:540,setsar=1,$(tag '3D')[b];[a][b]hstack=inputs=2[v]" \
  -map "[v]" -map 1:a? $X264 $AAC -shortest "$OUT/sbs.mp4"
poster sbs 2

# a bow close-up: keyed video | the 3D close camera
if [ -f "$REC/bow_video.json" ]; then
  ffmpeg -y -loglevel error -framerate $FPS -i "$REC/bow_video/%04d.jpg" -i "$UC" -filter_complex \
    "[0:v]scale=960:540,setsar=1,$(tag 'Keyed video')[a];[1:v]scale=960:540,setsar=1,$(tag '3D')[b];[a][b]hstack=inputs=2[v]" \
    -map "[v]" $X264 -shortest "$OUT/bow_compare.mp4"
  poster bow_compare 2
fi

# two lighting styles, the same shot and frames
ffmpeg -y -loglevel error -i "$UD" -i "$UN" -filter_complex \
  "[0:v]scale=960:540,setsar=1,$(tag 'Warm')[a];[1:v]scale=960:540,setsar=1,$(tag 'Noir')[b];[a][b]hstack=inputs=2[v]" \
  -map "[v]" -map 0:a? $X264 $AAC -shortest "$OUT/looks.mp4"
poster looks 2

# the MetaHuman pilot (cellist), Unreal, close camera
MH=T:/unreal/metahuman/renders/Warm/Warm_Close_clip_r2final.mp4
if [ -f "$MH" ]; then
  ffmpeg -y -loglevel error -i "$MH" -vf "$CAP" -map 0:v -map 0:a? $X264 $AAC "$OUT/metahuman.mp4"
  poster metahuman 3
fi
ls -la "$OUT"

# the process media
sh tools/site/encode_extra.sh
