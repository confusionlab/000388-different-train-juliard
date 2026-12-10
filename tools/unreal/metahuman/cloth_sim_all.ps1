# Garment pipeline: build (rest-pose garments + contacts, ~30 s) then the four cloth sims in parallel (~10-25 min each).
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/cloth_sim_all.ps1 [-Player cellist] [-Tag _v1] [-End 1759] [-NoBuild] [-BuildOnly] [-Garments g_skirt,g_bodice]
#              [-Retarget <anim blend>] [-Blend <garments blend to simulate>] [-GarmentArgs "g_sleeve_l=--drop-coll=c_cello --set=pin_stiffness:1.0;g_bodice=--set=bending_stiffness:0.35"]
#              [-Post] [-Import]
# ONE COMMAND on a [motion] engine bake (anim JSON -> Blender action -> build -> sims -> fix -> check + QA -> Alembic [-> Unreal]):
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/cloth_sim_all.ps1 -Player violin_right -Bake latest [-Tag _s1] [-Import]
#   -Bake latest | <bake name> | <folder>: latest = T:\unreal\musician\motion\bake\LATEST.txt; the anim JSON is the bake's <name>_anim.json
#     whose "player" is -Player. Work folder T:\unreal\metahuman\cloth\motion\<player>_<bake>\ (work, cache, logs, qa, abc; env MH_CLOTH_DIR),
#     motion scene T:\unreal\metahuman\anim\<player>_motion_<bake>.blend (bl_motion_anim.py). The deployed garments are never touched.
#   -Body <fbx>|none: MetaHuman body for the cloth rig (cellist default: body\cellist_E_mh_body.fbx, the longer-armed body; others: the
#     retarget scene's). -Frames N: only the first N bake frames (quick test). Implies -Post (waits for the sims).
#   -Out <folder>: work folder of a variant without a bake (e.g. cloth\motion\<player>_procplay: same chain on the deployed retarget scene).
#   -Post: wait for the sims, then bl_cloth_fix.py per garment (tag <Tag>f), bl_cloth_export.py --check 50 --qa (3 frames) --abc.
#   -PostOnly: only fix + export (+ -Import) of finished sims (same -Player / -Bake or -Out / -Tag).
#   -ImportOnly: only the import stage of a finished variant (same -Player / -Bake or -Out).
#   -Import: then mh.ps1 ue_cloth.py (geometry caches + materials, 7-9 min; MH project slot: claimed / released in
#     T:\unreal\musician\PROGRESS.md as [characters-cloth]) into /Game/MH/<player>/cloth_<bake>/ (variant folder; not the carriage scene).
# -Player: cellist (default; bl_cloth_build.py, files in cloth\) or another player (bl_suit_build.py unless -Builder; files in cloth\<player>\;
#   garments g_trousers,g_jacket,g_jsleeve_l,g_jsleeve_r). The player reaches the Blender scripts as the environment variable MH_PLAYER.
# -Retarget: the scene the garments are built from (default anim/<player>_retarget.blend = the deployed animation; with -Bake the motion scene).
# -Blend: the file the sims run on (default <cloth dir>/work/garments.blend; the cellist from round 3: cloth/work/garments_corr.blend = correctives baked in).
# -GarmentArgs: extra bl_cloth_sim.py arguments per garment (round-3 final settings: see cloth/PROGRESS.md; the cellist's are the default with -Bake).
# Logs: <cloth dir>/logs/sim_<garment><tag>.log, progress: <cloth dir>/cache/<garment><tag>_progress.json. Re-run after a host restart.
# Run it detached for the long chain: Start-Process powershell -ArgumentList "-ExecutionPolicy Bypass -File ... -Bake latest" -WindowStyle Hidden
param([string]$Player = "cellist", [string]$Builder = "", [string]$Tag = "", [int]$End = -1, [switch]$NoBuild, [switch]$BuildOnly, [string]$Garments = "",
      [string]$Retarget = "", [string]$Blend = "", [string]$GarmentArgs = "",
      [string]$Bake = "", [string]$Body = "", [int]$Frames = 0, [switch]$Post, [switch]$Import, [string]$QaFrames = "", [string]$Out = "", [switch]$ImportOnly, [switch]$PostOnly, [string]$SkinnedFix = "")
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path)
$bl = "C:/Program Files/Blender Foundation/Blender 5.2/blender.exe"
$env:MH_PLAYER = $Player
$cdir = if ($Player -eq "cellist") { "T:/unreal/metahuman/cloth" } else { "T:/unreal/metahuman/cloth/$Player" }
$t00 = Get-Date
function Say($m) { $l = "{0:HH:mm:ss} {1}" -f (Get-Date), $m; $l; if ($script:chainlog) { Add-Content -Path $script:chainlog -Value $l } }
function RunBl($argline, $logname) {
  $p = Start-Process -FilePath $bl -ArgumentList $argline -WindowStyle Hidden -PassThru -RedirectStandardOutput "$logs/$logname.log" -RedirectStandardError "$logs/${logname}_err.log"
  $null = $p.Handle; $p.WaitForExit(); return $p.ExitCode
}
$bakeName = ""
if ($PostOnly) { $Post = $true }
if ($Bake) {
  $root = "T:/unreal/musician/motion/bake"
  if ($Bake -eq "latest") { $Bake = (Get-Content "$root/LATEST.txt" -Raw).Trim() }
  if (-not (Test-Path $Bake)) { $Bake = "$root/$Bake" }
  if (-not (Test-Path $Bake)) { "no bake folder $Bake"; exit 1 }
  $bakeName = Split-Path -Leaf $Bake
  $cdir = "T:/unreal/metahuman/cloth/motion/${Player}_$bakeName"
  $env:MH_CLOTH_DIR = $cdir
  if (-not $Tag) { $Tag = "_s1" }
  $Post = $true
  if (-not $Body -and $Player -eq "cellist") { $Body = "T:/unreal/metahuman/body/cellist_E_mh_body.fbx" }
  if (-not $GarmentArgs -and $Player -eq "cellist") {      # the cellist's round-3/4 final sim settings (cloth/PROGRESS.md)
    $GarmentArgs = "g_bodice=--set=bending_stiffness:0.35;g_sleeve_r=--set=tension_stiffness:12;g_sleeve_l=--drop-coll=c_cello --set=pin_stiffness:1.0,quality:8"
  }
}
if ($Out) { $cdir = $Out; $env:MH_CLOTH_DIR = $Out }     # any other variant folder (e.g. a re-sim of the procplay take next to the deployed one)
$logs = "$cdir/logs"
New-Item -ItemType Directory -Force $logs, "$cdir/work", "$cdir/cache" | Out-Null
$script:chainlog = "$logs/chain$Tag.log"
function DoImport {
  if (-not $Bake -and -not $Out) { Say "import skipped: deployed folder (run ue_cloth.py directly)"; return }
  $dst = "_" + ((Split-Path -Leaf $cdir) -replace "^${Player}_", "")     # variant asset folder cloth_<bake | variant>: never the deployed GC_*
  $pl = "T:/unreal/musician/PROGRESS.md"
  for ($w = 0; $w -lt 90; $w++) {          # wait (up to 90 min) while another agent holds an open claim on the MH project
    $last = @{}
    foreach ($l in (Get-Content $pl)) { if ($l -match "\[([\w-]+)\] (CLAIM|DONE) MH project") { $last[$Matches[1]] = $Matches[2] } }
    $held = @($last.Keys | Where-Object { $last[$_] -eq "CLAIM" })
    if ($held.Count -eq 0) { break }
    if ($w -eq 0) { Say "MH project held by $($held -join ','); waiting" }
    Start-Sleep -Seconds 60
  }
  if ($held.Count -gt 0) { Say "MH project still held by $($held -join ','): import skipped"; return }
  Add-Content -Path $pl -Value ("- {0:yyyy-MM-dd HH:mm} [characters-cloth] CLAIM MH project: ue_cloth.py import $Player cloth$dst (geometry caches + materials, ~8 min, no render)" -f (Get-Date))
  & powershell -ExecutionPolicy Bypass -File "$here/mh.ps1" ue_cloth.py -NoLock -Set "MH_PLAYER=$Player;MH_CLOTH_DIR=$cdir;MH_CLOTH_DST=$dst;MH_CLOTH_STEPS=import,materials" | ForEach-Object { Say $_ }
  Add-Content -Path $pl -Value ("- {0:yyyy-MM-dd HH:mm} [characters-cloth] DONE MH project (ue_cloth.py import $Player cloth$dst)" -f (Get-Date))
}
if ($ImportOnly) { DoImport; exit 0 }
if ($Bake -and -not $PostOnly) {
  $motion = "T:/unreal/metahuman/anim/${Player}_motion_$bakeName.blend"
  $src = if ($Retarget) { $Retarget } else { "T:/unreal/metahuman/anim/${Player}_retarget.blend" }
  $a = "-b `"$src`" -P `"$here/bl_motion_anim.py`" -- --bake `"$Bake`" --out `"$motion`" --take `"$cdir/work/take.json`""
  if ($Body -and $Body -ne "none") { $a += " --body `"$Body`"" }
  if ($Frames -gt 0) { $a += " --frames $Frames" }
  $x = RunBl $a "motion$Tag"
  Say "motion exit $x ($Bake -> $motion); log $logs/motion$Tag.log"
  if (-not (Test-Path "$cdir/work/take.json")) { Say "FAILED: no take.json"; exit 1 }
  $Retarget = $motion
}
if ($End -lt 0) {                # the take length: <cloth dir>/work/take.json (a bake) or the procplay take (1700 frames)
  $n = if (Test-Path "$cdir/work/take.json") { [int]((Get-Content "$cdir/work/take.json" -Raw | ConvertFrom-Json).n_anim) } else { 1700 }
  $End = 60 + $n - 1
}
if (-not $Builder) { $Builder = if ($Player -eq "cellist") { "bl_cloth_build.py" } else { "bl_suit_build.py" } }
if (-not $Retarget) { $Retarget = "T:/unreal/metahuman/anim/${Player}_retarget.blend" }
if (-not $Blend) { $Blend = "$cdir/work/garments.blend" }
if (-not $NoBuild -and -not $PostOnly) {
  $x = RunBl "-b `"$Retarget`" -P `"$here/$Builder`" -- --norender" "build$Tag"
  Say "build exit $x ($Builder from $Retarget); log $logs/build$Tag.log"
}
if ($BuildOnly) { exit 0 }
if (-not $Garments) {        # the build's own list (garments.json "export".sim: suit or dress), else the defaults
  $gj = "$cdir/work/garments.json"
  if ($Player -ne "cellist" -and (Test-Path $gj)) { $Garments = ((Get-Content $gj -Raw | ConvertFrom-Json).export.sim) -join "," }
  elseif ($Player -eq "cellist") { $Garments = "g_skirt,g_bodice,g_sleeve_l,g_sleeve_r" } else { $Garments = "g_trousers,g_jacket,g_jsleeve_l,g_jsleeve_r" }
}
$extra = @{}
foreach ($kv in $GarmentArgs.Split(";")) { if ($kv -match "^\s*(\w+)=(.*)$") { $extra[$Matches[1]] = $Matches[2] } }
$procs = @()
foreach ($g in $Garments.Split(",")) {
  if ($PostOnly) { break }
  $x = if ($extra.ContainsKey($g)) { " " + $extra[$g] } else { "" }
  $procs += Start-Process -FilePath $bl -ArgumentList "-b `"$Blend`" -P `"$here/bl_cloth_sim.py`" -- $g --end $End --tag `"$Tag`"$x" -WindowStyle Hidden -PassThru -RedirectStandardOutput "$logs/sim_$g$Tag.log" -RedirectStandardError "$logs/sim_$g${Tag}_err.log"
  Say "started $g$Tag on $Blend$x (end $End)"
}
if (-not $PostOnly) { Say "started ($Player, tag '$Tag', end $End)" }
if (-not $Post) { exit 0 }
foreach ($p in $procs) { $p.WaitForExit() }
Say ("sims done ({0:N1} min)" -f ((Get-Date) - $t00).TotalMinutes)
foreach ($g in $Garments.Split(",")) {        # every sim must have reached the end frame (a killed / crashed sim leaves a partial cache)
  $pj = "$cdir/cache/$g${Tag}_progress.json"
  $fr = if (Test-Path $pj) { [int]((Get-Content $pj -Raw | ConvertFrom-Json).frame) } else { -1 }
  if ($fr -ne $End) { Say "FAILED: $g$Tag stopped at frame $fr of $End"; exit 1 }
}
# post-pass: crease-aware push-out per garment (5-6 cm deep: hem / tuck / armpit vertices can be trapped up to ~4.5 cm;
# the fix never leaves a vertex deeper than the sim had it)
$fixed = "${Tag}f"
$procs = @()
foreach ($g in $Garments.Split(",")) {
  $d = if ($g -match "skirt|bodice") { " --depth 0.06" } else { " --depth 0.05" }
  $procs += Start-Process -FilePath $bl -ArgumentList "-b `"$Blend`" -P `"$here/bl_cloth_fix.py`" -- $g --in `"$Tag`" --out `"$fixed`"$d" -WindowStyle Hidden -PassThru -RedirectStandardOutput "$logs/fix_$g$fixed.log" -RedirectStandardError "$logs/fix_$g${fixed}_err.log"
}
# -SkinnedFix "g_scollar,g_lapels": the skinned pieces out of the instrument / skin as caches (bl_skinned_fix.py, [integration] round 2), in
# parallel with the garment fixes; the export then plays them (--skinned-cache)
$skc = ""
if ($SkinnedFix) {
  $procs += Start-Process -FilePath $bl -ArgumentList "-b `"$Blend`" -P `"$here/bl_skinned_fix.py`" -- --tag `"$fixed`" --end $End --objects $SkinnedFix" -WindowStyle Hidden -PassThru -RedirectStandardOutput "$logs/skfix$fixed.log" -RedirectStandardError "$logs/skfix${fixed}_err.log"
  $skc = " --skinned-cache $SkinnedFix"
}
foreach ($p in $procs) { $p.WaitForExit() }
Say "fix done -> tag $fixed"
$n = (Get-Content "$cdir/work/take.json" -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json).n_anim
if (-not $n) { $n = 1700 }
if (-not $QaFrames) { $QaFrames = "{0},{1},{2}" -f (60 + [int]($n * 0.15)), (60 + [int]($n * 0.48)), (60 + [int]($n * 0.8)) }
$x = RunBl "-b `"$Blend`" -P `"$here/bl_cloth_export.py`" -- --tag `"$fixed`" --check 50 --qa `"$($fixed.TrimStart('_'))`" $QaFrames --abc$skc" "export$fixed"
Say "export exit ${x}: check $cdir/work/check$fixed.json, QA $cdir/qa/$($fixed.TrimStart('_'))_*, Alembic $cdir/abc/"
if ($Import) { DoImport }
Say ("CHAIN DONE ({0:N1} min)" -f ((Get-Date) - $t00).TotalMinutes)
