# Garment pipeline, detached: build (rest-pose garments + contacts, ~30 s) then the four cloth sims in parallel (~10-25 min each).
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/cloth_sim_all.ps1 [-Player cellist] [-Tag _v1] [-End 1759] [-NoBuild] [-BuildOnly] [-Garments g_skirt,g_bodice]
#              [-Retarget <anim blend>] [-Blend <garments blend to simulate>] [-GarmentArgs "g_sleeve_l=--drop-coll=c_cello --set=pin_stiffness:1.0;g_bodice=--set=bending_stiffness:0.35"]
# -Player: cellist (default; bl_cloth_build.py, files in cloth\) or another player (bl_suit_build.py unless -Builder; files in cloth\<player>\;
#   garments g_trousers,g_jacket,g_jsleeve_l,g_jsleeve_r). The player reaches the Blender scripts as the environment variable MH_PLAYER.
# -Retarget: the scene the garments are built from (default anim/<player>_retarget.blend = the deployed animation).
# -Blend: the file the sims run on (default <cloth dir>/work/garments.blend; the cellist from round 3: cloth/work/garments_corr.blend = correctives baked in).
# -GarmentArgs: extra bl_cloth_sim.py arguments per garment (round-3 final settings: see cloth/PROGRESS.md).
# Logs: <cloth dir>/logs/sim_<garment><tag>.log, progress: <cloth dir>/cache/<garment><tag>_progress.json. Re-run after a host restart.
param([string]$Player = "cellist", [string]$Builder = "", [string]$Tag = "", [int]$End = 1759, [switch]$NoBuild, [switch]$BuildOnly, [string]$Garments = "",
      [string]$Retarget = "", [string]$Blend = "", [string]$GarmentArgs = "")
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path)
$bl = "C:/Program Files/Blender Foundation/Blender 5.2/blender.exe"
$env:MH_PLAYER = $Player
$cdir = if ($Player -eq "cellist") { "T:/unreal/metahuman/cloth" } else { "T:/unreal/metahuman/cloth/$Player" }
if (-not $Builder) { $Builder = if ($Player -eq "cellist") { "bl_cloth_build.py" } else { "bl_suit_build.py" } }
if (-not $Garments) {        # the build's own list (garments.json "export".sim: suit or dress), else the defaults
  $gj = "$cdir/work/garments.json"
  if ($Player -ne "cellist" -and (Test-Path $gj)) { $Garments = ((Get-Content $gj -Raw | ConvertFrom-Json).export.sim) -join "," }
  elseif ($Player -eq "cellist") { $Garments = "g_skirt,g_bodice,g_sleeve_l,g_sleeve_r" } else { $Garments = "g_trousers,g_jacket,g_jsleeve_l,g_jsleeve_r" }
}
if (-not $Retarget) { $Retarget = "T:/unreal/metahuman/anim/${Player}_retarget.blend" }
if (-not $Blend) { $Blend = "$cdir/work/garments.blend" }
$logs = "$cdir/logs"
New-Item -ItemType Directory -Force $logs | Out-Null
if (-not $NoBuild) {
  $p = Start-Process -FilePath $bl -ArgumentList "-b `"$Retarget`" -P `"$here/$Builder`" -- --norender" -WindowStyle Hidden -PassThru -RedirectStandardOutput "$logs/build$Tag.log" -RedirectStandardError "$logs/build${Tag}_err.log"
  $p.WaitForExit()
  "build exit $($p.ExitCode) ($Builder from $Retarget); log $logs/build$Tag.log"
}
if ($BuildOnly) { exit 0 }
$extra = @{}
foreach ($kv in $GarmentArgs.Split(";")) { if ($kv -match "^\s*(\w+)=(.*)$") { $extra[$Matches[1]] = $Matches[2] } }
foreach ($g in $Garments.Split(",")) {
  $x = if ($extra.ContainsKey($g)) { " " + $extra[$g] } else { "" }
  Start-Process -FilePath $bl -ArgumentList "-b `"$Blend`" -P `"$here/bl_cloth_sim.py`" -- $g --end $End --tag `"$Tag`"$x" -WindowStyle Hidden -RedirectStandardOutput "$logs/sim_$g$Tag.log" -RedirectStandardError "$logs/sim_$g${Tag}_err.log"
  "started $g$Tag on $Blend$x"
}
"started ($Player, tag '$Tag', end $End)"
