# Garment pipeline, detached: build (rest-pose garments + contacts, ~30 s) then the four cloth sims in parallel (~10-25 min each).
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/cloth_sim_all.ps1 [-Tag _v1] [-End 1759] [-NoBuild] [-Garments g_skirt,g_bodice]
# Logs: T:/unreal/metahuman/cloth/logs/sim_<garment><tag>.log, progress: cloth/cache/<garment><tag>_progress.json. Re-run after a host restart.
param([string]$Tag = "", [int]$End = 1759, [switch]$NoBuild, [string]$Garments = "g_skirt,g_bodice,g_sleeve_l,g_sleeve_r")
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path)
$bl = "C:/Program Files/Blender Foundation/Blender 5.2/blender.exe"
$logs = "T:/unreal/metahuman/cloth/logs"
New-Item -ItemType Directory -Force $logs | Out-Null
if (-not $NoBuild) {
  $p = Start-Process -FilePath $bl -ArgumentList "-b `"T:/unreal/metahuman/anim/cellist_retarget.blend`" -P `"$here/bl_cloth_build.py`" -- --norender" -WindowStyle Hidden -PassThru -RedirectStandardOutput "$logs/build$Tag.log" -RedirectStandardError "$logs/build${Tag}_err.log"
  $p.WaitForExit()
}
foreach ($g in $Garments.Split(",")) {
  Start-Process -FilePath $bl -ArgumentList "-b `"T:/unreal/metahuman/cloth/work/garments.blend`" -P `"$here/bl_cloth_sim.py`" -- $g --end $End --tag `"$Tag`"" -WindowStyle Hidden -RedirectStandardOutput "$logs/sim_$g$Tag.log" -RedirectStandardError "$logs/sim_$g${Tag}_err.log"
}
"started (tag '$Tag', end $End)"
