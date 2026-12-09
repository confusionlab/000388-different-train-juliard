# Re-run the whole quartet capture (GEM-X via RGB MoCap CLI + shared-world placement).
#   powershell -ExecutionPolicy Bypass -File T:\dt-work\mocap\scripts\run_quartet.ps1 -Source T:\dt-work\gs\seg\quartet_gs.mp4 -Tag hd -Out T:\dt-work\mocap\out
# -Source : 1920x1080 clip, static camera, <= 60 s / 1800 frames (GEM-X limit in RGB MoCap; split longer clips and run once per part with a new -Tag).
# -Clicks : SAM 2 click prompts valid for frame 0 of -Source (people 1-4 + their instruments 5-8, order of people_clicks.json).
# -ClickRef: the video the clicks were made on, if it is not -Source (clicks are moved by optical flow); pass '' to use them as they are.
param(
  [string]$Source = 'T:\dt-work\gs\seg\quartet_gs.mp4',
  [string]$Tag = 'hd',
  [string]$Out = 'T:\dt-work\mocap\out',
  [string]$Clicks = 'C:\Users\Kiha Ahn\code\000388-different-train-juliard\tools\train3d\people_clicks.json',
  [string]$ClickRef = 'T:\dt-work\gs\seg\eye_L.mp4',
  [string]$Labels = ''
)
$ErrorActionPreference = 'Stop'
$root = 'T:\dt-work\mocap'; $app = "$root\toyxyz_RGBMocap"; $s = "$root\scripts"; $w = "$root\work\$Tag"
$py = 'C:\Users\Kiha Ahn\code\dt-work\venv\Scripts\python.exe'
$gen = (Get-Content "$app\.setup\gemx-runtime.json" | ConvertFrom-Json).generation
$gpy = "$app\runtime_gemx\$gen\Scripts\python.exe"
$blender = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
$people = 'cellist', 'violin_left', 'viola_right', 'violin_right'
New-Item -ItemType Directory -Force "$w\incam", "$w\app_export", "$root\projects" | Out-Null
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed ($LASTEXITCODE)" } }
# 1. per-person SAM 2 masks on the source view
if (-not $Labels) {
  $Labels = "$w\labels.mp4"
  $ref = @(); if ($ClickRef) { $ref = '--ref', $ClickRef }
  & $py 'C:\Users\Kiha Ahn\code\000388-different-train-juliard\tools\train3d\composite_masks.py' $Source $Clicks $Labels @ref --preview "$w\labels_preview.jpg"; Check 'SAM 2 masks'
}
# 2. one video per musician with everybody else painted out (GEM-X captures one person per video); stamped at exactly 30 fps
# (resumable: finished steps are kept; delete $w to redo)
if (-not (Test-Path "$w\iso\mask_boxes.npz")) { & $py "$s\isolate.py" $Source $Labels "$w\iso"; Check 'isolate' }
Set-Location $app
foreach ($p in $people) {
  $proj = "$root\projects\${Tag}_$p"
  if ((Test-Path "$w\incam\${Tag}_$p.npz") -and (Test-Path "$w\app_export\$p.bvh") -and (Test-Path "$w\app_export\$p.fbx")) { "skip $p (done)"; continue }
  # 3. GEM-X reconstruction (static camera, native 77-joint SOMA skeleton with fingers)
  .\RGBMoCapCLI.cmd reconstruct "$w\iso\iso_$p.mp4" --model gemx --project $proj --no-correction --json; Check "reconstruct $p"
  $res = (Get-ChildItem "$proj\gemx\results" -Directory | Sort-Object LastWriteTime | Select-Object -Last 1).FullName
  # 4. same inference again, keeping the camera-space root pose and 2D keypoints the app does not save
  & $gpy -I -X utf8 -B "$s\gemx_incam.py" $app "$res\input.mp4" "$w\incam\${Tag}_$p.npz"; Check "incam $p"
  # 5. native exports
  .\RGBMoCapCLI.cmd export $proj --model gemx --format bvh --output "$w\app_export\$p.bvh" --overwrite --json; Check "bvh $p"
  .\RGBMoCapCLI.cmd export $proj --model gemx --format fbx --rest-pose t --output "$w\app_export\$p.fbx" --overwrite --json; Check "fbx $p"
}
# 6. shared world placement (BVH root rewrite, npz, camera.json, placement.json), 7. FBX / blend / glb, 8. verification renders
& $py "$s\place.py" "$root\projects" "$w\incam" "$w\app_export" $Out --prefix "${Tag}_"; Check 'place'
& $blender -b --factory-startup --python "$s\fbx_place.py" -- "$w\app_export" $Out; Check 'blender'
foreach ($p in $people) { Copy-Item "$w\app_export\$p.fbx" "$Out\$p\${p}_native_rollout.fbx" -Force; Copy-Item "$w\app_export\$p.bvh" "$Out\$p\${p}_native_rollout.bvh" -Force }
Remove-Item "$Out\_A_*.npy", "$Out\quartet.blend1" -ErrorAction SilentlyContinue
& $py "$s\check_outputs.py" $Out $Source; Check 'check'
