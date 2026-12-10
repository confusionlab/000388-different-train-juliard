# Hands lab, one command: bake -> MH project (import, stage, sequences, cameras) -> review renders -> MP4s + contact sheet.
#   powershell -ExecutionPolicy Bypass -File tools/musician/unreal/handslab.ps1 -Round r01 [-Bake interim|latest|<dir>] [-Placements cello,violin]
#       [-Frames 200-499] [-Cams Wide,LeftHand] [-Quality final|review|pathtraced] [-Res 1280x720] [-Temporal 8] [-Score name] [-Shaders]
#       [-Character "violin=violin_right"] [-SkipBuild] [-SkipRender] [-SkipEncode] [-NoClaim]
# -Bake interim : the current procplay performance: cello = the cellist; violin = the violin_right MetaHuman ([characters]) with its own
#                 retarget; violin_cb = violin_left's clip on the cellist's body (same skeleton and hands as the cello set; optional)
#       <dir>   : a [motion] bake folder with <kind>_anim.json + <kind>_props.json (kind = cello | violin | viola; placement cello / violin)
#       latest  : the newest folder under T:\unreal\musician\motion\bake holding a *_props.json
# Output: T:\unreal\musician\renders\<round>\ (<placement>_<Cam>.mp4, <placement>_grid.mp4, contact_sheet.jpg, build.json = checks, png\)
# Slot discipline: waits while any Unreal process has DifferentTrains_MH open, then writes CLAIM / DONE lines to T:\unreal\musician\PROGRESS.md.
param([string]$Round = "", [string]$Bake = "interim", [string]$Placements = "cello,violin", [string]$Frames = "200-499", [string]$Cams = "",
      [string]$Quality = "final", [string]$Res = "1280x720", [int]$Temporal = 0, [string]$Score = "", [switch]$Shaders, [string]$Character = "",
      [switch]$SkipBuild, [switch]$SkipRender, [switch]$SkipEncode, [switch]$NoClaim, [int]$WaitMinutes = 60)
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path).Replace([char]92, [char]47)
$repo = (Resolve-Path "$here/../../..").Path.Replace([char]92, [char]47)
$mhdir = "$repo/tools/unreal/metahuman"
$cfg = Get-Content "$here/handslab.json" -Raw | ConvertFrom-Json
$mhcfg = Get-Content "$mhdir/mh_config.json" -Raw | ConvertFrom-Json
$work = $cfg.work
$progress = "T:/unreal/musician/PROGRESS.md"
if (-not $Round) { $Round = "r" + (Get-Date -Format "MMdd_HHmm") }
$out = "$($cfg.renders)/$Round"
New-Item -ItemType Directory -Force $out, "$work/logs" | Out-Null
function Say($s) { $line = "[$(Get-Date -Format 'HH:mm:ss')] $s"; Write-Output $line; Add-Content "$work/logs/handslab.log" $line }
function Note($s) { if (-not $NoClaim) { Add-Content $progress "- $(Get-Date -Format 'yyyy-MM-dd HH:mm') [unreal] $s" } }

# ---- inputs per placement
$kinds = @{ cello = "cello"; violin = "violin"; viola = "viola" }
$pl = @{}
if ($Bake -eq "interim") {
  $pl.cello = @{ anim = "T:/unreal/metahuman/anim/cellist_body_anim.json"; props = "$work/bake/interim/cellist_interim_props.json" }
  $pl.violin = @{ anim = "T:/unreal/metahuman/anim/violin_right_body_anim.json"; props = "$work/bake/interim/violin_right_interim_props.json" }
  $pl.violin_cb = @{ anim = "$work/work/rt/anim/violin_left_body_anim.json"; props = "$work/bake/interim/violin_interim_props.json" }
  if (-not $Score) { $Score = "procplay" }
} else {
  $dir = $Bake
  if ($Bake -eq "latest") {
    $dir = Get-ChildItem "T:/unreal/musician/motion/bake" -Directory | Where-Object { Get-ChildItem $_.FullName -Filter "*_props.json" } |
           Sort-Object LastWriteTime -Descending | Select-Object -First 1 | ForEach-Object { $_.FullName }
    if (-not $dir) { throw "no bake folder with *_props.json under T:/unreal/musician/motion/bake" }
  }
  $dir = $dir.Replace([char]92, [char]47)
  foreach ($k in $kinds.Keys) {
    $a = Get-ChildItem $dir -Filter "$($kinds[$k])*_anim.json" | Select-Object -First 1
    $p = Get-ChildItem $dir -Filter "$($kinds[$k])*_props.json" | Select-Object -First 1
    if ($a -and $p) { $pl[$k] = @{ anim = $a.FullName.Replace([char]92, [char]47); props = $p.FullName.Replace([char]92, [char]47) } }
  }
  if (-not $Score) { $Score = (Split-Path $dir -Leaf) -replace "[^A-Za-z0-9_]", "_" }
}
$want = $Placements.Split(",") | Where-Object { $_ -and $pl.ContainsKey($_) }
if (-not $want) { throw "no inputs for placements $Placements (have: $($pl.Keys -join ','))" }
$job = [ordered]@{ round = $Round; score = $Score; bake = $Bake; out = $out; quality = $Quality; res = $Res; placements = [ordered]@{} }
foreach ($k in $want) {
  $e = [ordered]@{ anim = $pl[$k].anim; props = $pl[$k].props }
  foreach ($kv in $Character.Split(",")) { if ($kv -match "^$k=(.+)$") { $e.character = $Matches[1] } }
  $job.placements[$k] = $e
}
if ($Frames) { $f0, $f1 = $Frames.Split("-"); $job.frames = @([int]$f0, [int]$f1) }
if ($Cams) { $job.cams = $Cams.Split(",") }
if ($Temporal -gt 0) { $job.temporal = $Temporal }
$jobFile = "$work/job_$Round.json"
[IO.File]::WriteAllText($jobFile, ($job | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding $false))   # no BOM (Python json)
Say "job $jobFile : $($want -join ',') score=$Score frames=$Frames quality=$Quality res=$Res -> $out"

# ---- slot discipline: wait while another Unreal process has the MH project open, CLAIM, run, DONE (build and render separately;
#      the render first waits for the shared GPU lock WITHOUT holding the MH claim, so other agents keep the project meanwhile)
function MhBusy { @(Get-CimInstance Win32_Process -Filter "Name like 'UnrealEditor%'" | Where-Object { $_.CommandLine -match "DifferentTrains_MH" }).Count -gt 0 }
function WaitMh {
  $t0 = Get-Date
  while (MhBusy) {
    if (((Get-Date) - $t0).TotalMinutes -gt $WaitMinutes) { throw "the MH project stayed busy for $WaitMinutes min" }
    Say "MH project busy (another Unreal process), waiting"; Start-Sleep 30
  }
}
function GpuFree { & $mhcfg.python -c "import sys; from filelock import FileLock, Timeout`ntry:`n  FileLock(sys.argv[1]).acquire(timeout=0.5).lock.release()`nexcept Timeout: sys.exit(1)" $mhcfg.gpu_lock; return ($LASTEXITCODE -eq 0) }
if (-not $SkipBuild) {
  WaitMh
  Note "CLAIM MH project: handslab.ps1 $Round build ($($want -join ','), ~1 min, no GPU)"
  try {
    $mark = (Get-Item "$work/logs/hl.log" -ErrorAction SilentlyContinue).Length
    Say "build (hidden editor, no GPU)"
    & powershell -ExecutionPolicy Bypass -File "$mhdir/mh.ps1" "../../musician/unreal/hl_build.py" -NoGpu -Timeout 2400 -Set "MH_HL_JOB=$jobFile" | ForEach-Object { Say $_ }
    $hl = Get-Content "$work/logs/hl.log" -Raw
    if ($mark) { $hl = $hl.Substring([Math]::Min($mark, $hl.Length)) }
    if ($hl -notmatch "HL BUILD OK") { Say ($hl.Split("`n") | Select-Object -Last 40 | Out-String); throw "build failed (see $work/logs/hl.log and $($mhcfg.logs)/hl_build.log)" }
    Say "build OK"
  } finally { Note "DONE MH project: handslab.ps1 $Round build" }
}
if (-not $SkipRender) {
  $t0 = Get-Date
  while (-not (GpuFree)) {
    if (((Get-Date) - $t0).TotalMinutes -gt 240) { throw "gpu.lock busy for 4 h" }
    Say "GPU lock held by another render, waiting"; Start-Sleep 60
  }
  WaitMh
  $a = @("-ExecutionPolicy", "Bypass", "-File", "$mhdir/mh_render.ps1", "-Map", $cfg.map, "-Res", $Res, "-Queue", "$work/render_queue.txt", "-Stamp", "hl_$Round", "-Timeout", "7200")
  if ($Shaders) { $a += "-Shaders" }
  Note "CLAIM MH project: handslab.ps1 $Round render (-game, read-only; $($want -join ','), frames $Frames, ~10-30 min)"
  try {
    Say "render (GPU lock) $($a -join ' ')"
    & powershell @a | ForEach-Object { Say $_ }
  } finally { Note "DONE MH project: handslab.ps1 $Round render" }
}
if (-not $SkipEncode) {
  Say "encode"
  & $mhcfg.python "$here/hl_encode.py" $out | ForEach-Object { Say $_ }
}
Say "outputs in $out"
