# Garment pipeline, detached: build (rest-pose garments + contacts, ~30 s) then the four cloth sims in parallel (~10-25 min each).
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/cloth_sim_all.ps1 [-Tag _v1] [-End 1759] [-NoBuild] [-BuildOnly] [-Garments g_skirt,g_bodice]
#              [-Retarget <anim blend>] [-Blend <garments blend to simulate>] [-GarmentArgs "g_sleeve_l=--drop-coll=c_cello --set=pin_stiffness:1.0;g_bodice=--set=bending_stiffness:0.35"]
# -Retarget: the scene the garments are built from (default anim/cellist_retarget.blend = the deployed animation).
# -Blend: the file the sims run on (default cloth/work/garments.blend; round 3+: cloth/work/garments_corr.blend = correctives baked in).
# -GarmentArgs: extra bl_cloth_sim.py arguments per garment (round-3 final settings: see cloth/PROGRESS.md).
# Logs: T:/unreal/metahuman/cloth/logs/sim_<garment><tag>.log, progress: cloth/cache/<garment><tag>_progress.json. Re-run after a host restart.
param([string]$Tag = "", [int]$End = 1759, [switch]$NoBuild, [switch]$BuildOnly, [string]$Garments = "g_skirt,g_bodice,g_sleeve_l,g_sleeve_r",
      [string]$Retarget = "T:/unreal/metahuman/anim/cellist_retarget.blend", [string]$Blend = "T:/unreal/metahuman/cloth/work/garments.blend",
      [string]$GarmentArgs = "")
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path)
$bl = "C:/Program Files/Blender Foundation/Blender 5.2/blender.exe"
$logs = "T:/unreal/metahuman/cloth/logs"
New-Item -ItemType Directory -Force $logs | Out-Null
if (-not $NoBuild) {
  $p = Start-Process -FilePath $bl -ArgumentList "-b `"$Retarget`" -P `"$here/bl_cloth_build.py`" -- --norender" -WindowStyle Hidden -PassThru -RedirectStandardOutput "$logs/build$Tag.log" -RedirectStandardError "$logs/build${Tag}_err.log"
  $p.WaitForExit()
  "build exit $($p.ExitCode) (from $Retarget); log $logs/build$Tag.log"
}
if ($BuildOnly) { exit 0 }
$extra = @{}
foreach ($kv in $GarmentArgs.Split(";")) { if ($kv -match "^\s*(\w+)=(.*)$") { $extra[$Matches[1]] = $Matches[2] } }
foreach ($g in $Garments.Split(",")) {
  $x = if ($extra.ContainsKey($g)) { " " + $extra[$g] } else { "" }
  Start-Process -FilePath $bl -ArgumentList "-b `"$Blend`" -P `"$here/bl_cloth_sim.py`" -- $g --end $End --tag `"$Tag`"$x" -WindowStyle Hidden -RedirectStandardOutput "$logs/sim_$g$Tag.log" -RedirectStandardError "$logs/sim_$g${Tag}_err.log"
  "started $g$Tag on $Blend$x"
}
"started (tag '$Tag', end $End)"
