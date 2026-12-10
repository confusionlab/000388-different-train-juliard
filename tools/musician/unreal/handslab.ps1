# Hands lab, one command: bake -> MH project (import, stage, sequences, cameras) -> review renders -> MP4s, contact sheet, review page.
#   powershell -ExecutionPolicy Bypass -File tools/musician/unreal/handslab.ps1 -Round r03 -Bake latest
#   powershell -ExecutionPolicy Bypass -File tools/musician/unreal/handslab.ps1 -Round r03 -Bake latest -Stills "360,900" [-Quality pathtraced]
# Options: [-Bake interim|latest|latest:<prefix>|<dir>] [-Placements cello,violin] (default: every placement the bake has) [-Frames 200-499 | all]
#       [-Cams Wide,LeftHand] [-Quality final|review|pathtraced] [-Res 1280x720] [-Temporal 8] [-Score name] [-Clothes on|off]
#       [-Stills "f1,f2"] [-Spp 256] [-Character "violin=violin_right"] [-Shaders] [-SkipBuild] [-SkipRender] [-SkipEncode] [-NoClaim]
# -Bake interim : the current procplay performance (cello = the cellist; violin = violin_right; violin_cb = violin_left's clip on the cellist)
#       <dir>   : a [motion] bake folder: every <name>_anim.json + <name>_props.json pair is a placement (<name> = cello | violin | viola |
#                 any other name; the character is the anim JSON's "player", e.g. cellist, violin_right, viola_right, violin_left)
#       latest  : T:\unreal\musician\motion\bake\LATEST.txt if it names a folder, else the newest folder whose anim + props pair is
#                 complete (props.json parses, >= -MinFrames 300 frames so short test bakes are skipped, files untouched for 20 s);
#                 latest:<prefix> = only folders starting with <prefix>. [motion]: write the folder name into LATEST.txt after a real bake.
# -Stills : path-traced stills of the close-up cameras (LeftHand, LeftHandThumb, Fingerboard, BowContact, BowHand) at those frames, into
#           <out>\stills\ (no clips; the review page shows them next to the round's clips). Default quality pathtraced, 1920x1080, 256 spp.
# Output: T:\unreal\musician\renders\<round>\ : index.html (review page), <placement>_grid.mp4 (all cameras + audio), <placement>_<Cam>.mp4,
#         contact_sheet.jpg (6 frames x cameras, compact), build.json (checks), stills\, png\
# -Quick : a fast review of a short window bake (docs/MUSICIAN.md "Fast iteration", tools/musician/quick.sh --ue): quality review,
#          1 temporal sample, 960 x 540, no interim clothes, cameras LeftHand,Fingerboard, 8 warm-up frames, prop meshes not re-imported
#          (each of these can still be given explicitly).
# -Project mh (default) | lab | <.uproject>: lab = the separate hands-lab project (tools/musician/unreal/handslab_lab.json "project",
#          a copy of DifferentTrains_MH kept in sync by tools/musician/unreal/lab_sync.ps1) so motion reviews do not queue behind the work in
#          DifferentTrains_MH. A lab run has its own lock, build log and render queue file and writes "lab project" (not "MH project")
#          CLAIM / DONE lines; it still waits for the shared GPU lock to render.
# Slot discipline: one hands-lab run at a time (lab lock); waits while any Unreal process has DifferentTrains_MH open, then writes CLAIM /
# DONE lines to T:\unreal\musician\PROGRESS.md; the render first waits for the shared GPU lock without holding the MH claim.
param([string]$Round = "", [string]$Bake = "latest", [string]$Placements = "", [string]$Frames = "all", [string]$Cams = "",
      [string]$Quality = "final", [string]$Res = "", [int]$Temporal = 0, [string]$Score = "", [switch]$Shaders, [string]$Character = "",
      [ValidateSet("on", "off")][string]$Clothes = "on", [string]$Stills = "", [int]$Spp = 256,
      [int]$MinFrames = 300, [switch]$Quick, [string]$Project = "mh", [switch]$SkipBuild, [switch]$SkipRender, [switch]$SkipEncode, [switch]$NoClaim, [int]$WaitMinutes = 90)
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path).Replace([char]92, [char]47)
$repo = (Resolve-Path "$here/../../..").Path.Replace([char]92, [char]47)
$mhdir = "$repo/tools/unreal/metahuman"
$cfg = Get-Content "$here/handslab.json" -Raw | ConvertFrom-Json
$mhcfg = Get-Content "$mhdir/mh_config.json" -Raw | ConvertFrom-Json
$work = $cfg.work
$progress = "T:/unreal/musician/PROGRESS.md"
# ---- project: the MH project or the separate hands-lab project (own lock / log / queue)
$projPath = $mhcfg.project; $isLab = $false
if ($Project -eq "lab") { $projPath = (Get-Content "$here/handslab_lab.json" -Raw | ConvertFrom-Json).project; $isLab = $true }
elseif ($Project -and $Project -ne "mh") { $projPath = $Project; $isLab = $true }
$projName = [IO.Path]::GetFileNameWithoutExtension($projPath)
$slotName = if ($isLab) { "lab project ($projName)" } else { "MH project" }
$sfx = if ($isLab) { "_lab" } else { "" }
$hlLog = "$work/logs/hl$sfx.log"; $qFile = "$work/render_queue$sfx.txt"
$buildScript = if ($isLab) { "../../musician/unreal/hl_build_lab.py" } else { "../../musician/unreal/hl_build.py" }
if ($Quick) {
  if (-not $PSBoundParameters.ContainsKey("Quality")) { $Quality = "review" }
  if (-not $PSBoundParameters.ContainsKey("Temporal")) { $Temporal = 1 }
  if (-not $Res) { $Res = "960x540" }
  if (-not $PSBoundParameters.ContainsKey("Clothes")) { $Clothes = "off" }
  if (-not $Cams) { $Cams = "LeftHand,Fingerboard" }
}
$bakeRoot = "T:/unreal/musician/motion/bake"
if (-not $Round) { $Round = "r" + (Get-Date -Format "MMdd_HHmm") }
$out = "$($cfg.renders)/$Round"
New-Item -ItemType Directory -Force $out, "$work/logs" | Out-Null
# log / progress writes retry (another reader such as `tail -f` can hold the file for a moment) and never stop the chain
function AppendLine($path, $text) {
  for ($i = 0; $i -lt 20; $i++) {
    try { [IO.File]::AppendAllText($path, "$text`r`n"); return } catch { Start-Sleep -Milliseconds 250 }
  }
  Write-Output "(could not write to $path)"
}
function Say($s) { $line = "[$(Get-Date -Format 'HH:mm:ss')] $s"; Write-Output $line; AppendLine "$work/logs/handslab.log" $line }
function Note($s) { if (-not $NoClaim) { AppendLine $progress "- $(Get-Date -Format 'yyyy-MM-dd HH:mm') [unreal] $s" } }
$stillFrames = @()
if ($Stills) {
  $stillFrames = @($Stills.Split(",") | Where-Object { $_.Trim() } | ForEach-Object { [int]$_.Trim() })
  if (-not $PSBoundParameters.ContainsKey("Quality")) { $Quality = "pathtraced" }
  if (-not $Res) { $Res = "1920x1080" }
}
if (-not $Res) { $Res = "1280x720" }

# ---- lab lock: one hands-lab run at a time (the [motion] agent and [unreal] both run this); released when this process ends
$lockPath = "$work/handslab$sfx.lock"
$lock = $null
$t0 = Get-Date
while (-not $lock) {
  try { $lock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None') }
  catch {
    if (((Get-Date) - $t0).TotalMinutes -gt 240) { throw "hands lab lock busy for 4 h ($lockPath)" }
    Say "another handslab.ps1 run holds $lockPath, waiting"; Start-Sleep 30
  }
}
$lockInfo = [Text.Encoding]::UTF8.GetBytes("pid $PID round $Round since $(Get-Date -Format s)`n"); $lock.SetLength(0); $lock.Write($lockInfo, 0, $lockInfo.Length); $lock.Flush()

try {
# ---- inputs per placement
function BakeOk($d, $minFrames = 0) {
  # complete when every *_props.json has its *_anim.json, both untouched for 20 s, and props parse with frames (>= minFrames: auto-latest
  # skips short test bakes)
  $props = @(Get-ChildItem $d -Filter "*_props.json" -ErrorAction SilentlyContinue)
  if (-not $props) { return $false }
  foreach ($p in $props) {
    $a = Join-Path $d ($p.Name -replace "_props\.json$", "_anim.json")
    if (-not (Test-Path $a)) { return $false }
    if (((Get-Date) - (Get-Item $a).LastWriteTime).TotalSeconds -lt 20 -or ((Get-Date) - $p.LastWriteTime).TotalSeconds -lt 20) { return $false }
    try { $j = Get-Content $p.FullName -Raw | ConvertFrom-Json; if (-not $j.frames -or [int]$j.frames -lt $minFrames) { return $false } } catch { return $false }
  }
  return $true
}
$pl = [ordered]@{}
$audioFallback = ""
if ($Bake -eq "interim") {
  $pl.cello = @{ anim = "T:/unreal/metahuman/anim/cellist_body_anim.json"; props = "$work/bake/interim/cellist_interim_props.json" }
  $pl.violin = @{ anim = "T:/unreal/metahuman/anim/violin_right_body_anim.json"; props = "$work/bake/interim/violin_right_interim_props.json" }
  $pl.violin_cb = @{ anim = "$work/work/rt/anim/violin_left_body_anim.json"; props = "$work/bake/interim/violin_interim_props.json" }
  if (-not $Score) { $Score = "procplay" }
  if (-not $Placements) { $Placements = "cello,violin" }
} else {
  $dir = $Bake
  if ($Bake -like "latest*") {
    $prefix = if ($Bake -match "^latest:(.+)$") { $Matches[1] } else { "" }
    $dir = $null
    $ptr = "$bakeRoot/LATEST.txt"
    if (-not $prefix -and (Test-Path $ptr)) {
      $c = (Get-Content $ptr -Raw).Trim()
      if ($c -and -not [IO.Path]::IsPathRooted($c)) { $c = "$bakeRoot/$c" }
      if ($c -and (Test-Path $c) -and (BakeOk $c)) { $dir = $c; Say "bake from LATEST.txt: $c" }
    }
    if (-not $dir) {
      $dir = Get-ChildItem $bakeRoot -Directory | Where-Object { $_.Name -like "$prefix*" } | Sort-Object LastWriteTime -Descending |
             Where-Object { BakeOk $_.FullName $MinFrames } | Select-Object -First 1 | ForEach-Object { $_.FullName }
    }
    if (-not $dir) { throw "no complete bake folder (anim + props pair) under $bakeRoot matching '$prefix*'" }
  }
  $dir = (Resolve-Path $dir).Path.Replace([char]92, [char]47)
  foreach ($p in (Get-ChildItem $dir -Filter "*_props.json" | Sort-Object Name)) {
    $name = $p.Name -replace "_props\.json$", ""
    $a = "$dir/${name}_anim.json"
    if (Test-Path $a) { $pl[$name] = @{ anim = $a; props = $p.FullName.Replace([char]92, [char]47); kind = ($name -split "_")[0]; character_from_anim = $true } }
  }
  if (-not $Score) { $Score = (Split-Path $dir -Leaf) -replace "[^A-Za-z0-9_]", "_" }
}
$want = if ($Placements) { @($Placements.Split(",") | Where-Object { $_ -and $pl.Contains($_) }) } else { @($pl.Keys) }
if (-not $want) { throw "no inputs for placements '$Placements' (have: $($pl.Keys -join ','))" }
$job = [ordered]@{ round = $Round; score = $Score; bake = $Bake; out = $out; quality = $Quality; res = $Res; clothes = ($Clothes -eq "on"); placements = [ordered]@{} }
foreach ($k in $want) {
  $e = [ordered]@{}
  foreach ($kv in $pl[$k].GetEnumerator()) { $e[$kv.Key] = $kv.Value }
  foreach ($kv in $Character.Split(",")) { if ($kv -match "^$k=(.+)$") { $e.character = $Matches[1] } }
  $job.placements[$k] = $e
}
if ($Frames -and $Frames -ne "all") { $f0, $f1 = $Frames.Split("-"); $job.frames = @([int]$f0, [int]$f1) }
if ($Cams) { $job.cams = $Cams.Split(",") }
if ($Temporal -gt 0) { $job.temporal = $Temporal }
if ($stillFrames) { $job.stills = $stillFrames; $job.spp = $Spp }
if ($Quick) { $job.warmup = 8; $job.reimport_meshes = $false; $job.quick = $true }
if ($isLab) { $job.project = $projPath }
$jobFile = "$work/job_$Round$(if ($stillFrames) { '_stills' }).json"
[IO.File]::WriteAllText($jobFile, ($job | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding $false))   # no BOM (Python json)
Say "job $jobFile : $($want -join ',') score=$Score frames=$Frames quality=$Quality res=$Res clothes=$Clothes stills=$Stills -> $out"

# ---- slot discipline
function MhBusy { @(Get-CimInstance Win32_Process -Filter "Name like 'UnrealEditor%'" | Where-Object { $_.CommandLine -match [regex]::Escape("$projName.uproject") }).Count -gt 0 }
function WaitMh {
  $t0 = Get-Date
  while (MhBusy) {
    if (((Get-Date) - $t0).TotalMinutes -gt $WaitMinutes) { throw "the $slotName stayed busy for $WaitMinutes min" }
    Say "$slotName busy (another Unreal process), waiting"; Start-Sleep 30
  }
}
function GpuFree { & $mhcfg.python -c "import sys; from filelock import FileLock, Timeout`ntry:`n  FileLock(sys.argv[1]).acquire(timeout=0.5).lock.release()`nexcept Timeout: sys.exit(1)" $mhcfg.gpu_lock; return ($LASTEXITCODE -eq 0) }
$what = if ($stillFrames) { "stills $Stills" } else { "clips" }
if (-not $SkipBuild) {
  if ($Project -eq "lab") { & powershell -NoProfile -ExecutionPolicy Bypass -File "$here/lab_sync.ps1" -NoWait | ForEach-Object { Say "lab sync: $_" } }
  WaitMh
  Note "CLAIM $($slotName): handslab.ps1 $Round build ($($want -join ','), $what, ~1-2 min, no GPU)"
  try {
    $mark = (Get-Item $hlLog -ErrorAction SilentlyContinue).Length
    Say "build (hidden editor, no GPU)"
    & powershell -ExecutionPolicy Bypass -File "$mhdir/mh.ps1" $buildScript -NoGpu -Timeout 2400 -Project $projPath -Set "MH_HL_JOB=$jobFile;MH_HL_LOG=$hlLog;MH_HL_QFILE=$qFile" | ForEach-Object { Say $_ }
    $hl = Get-Content $hlLog -Raw
    if ($mark) { $hl = $hl.Substring([Math]::Min($mark, $hl.Length)) }
    if ($hl -notmatch "HL BUILD OK") { Say ($hl.Split("`n") | Select-Object -Last 40 | Out-String); throw "build failed (see $hlLog and $($mhcfg.logs)/$([IO.Path]::GetFileNameWithoutExtension($buildScript)).log)" }
    Say "build OK"
  } finally { Note "DONE $($slotName): handslab.ps1 $Round build" }
}
if (-not $SkipRender) {
  $t0 = Get-Date
  while (-not (GpuFree)) {
    if (((Get-Date) - $t0).TotalMinutes -gt 240) { throw "gpu.lock busy for 4 h" }
    Say "GPU lock held by another render, waiting"; Start-Sleep 60
  }
  WaitMh
  $a = @("-ExecutionPolicy", "Bypass", "-File", "$mhdir/mh_render.ps1", "-Map", $cfg.map, "-Res", $Res, "-Queue", $qFile, "-Project", $projPath, "-Stamp", "hl_$Round$(if ($stillFrames) { '_stills' })", "-Timeout", "7200")
  if ($Shaders) { $a += "-Shaders" }
  $pngDir = if ($stillFrames) { "$out/stills" } else { "$out/png" }
  function PngCount { @(Get-ChildItem $pngDir -Recurse -Filter "*.png" -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $renderStart }).Count }
  for ($try = 1; $try -le 2; $try++) {
    if ($try -gt 1) { Say "render produced no frames (process died at load?); waiting for the project and retrying once"; Start-Sleep 60; WaitMh }
    $renderStart = Get-Date
    Note "CLAIM $($slotName): handslab.ps1 $Round render (-game, read-only; $($want -join ','), $what, frames $Frames, quality $Quality)"
    try {
      Say "render (GPU lock) $($a -join ' ')"
      & powershell @a | ForEach-Object { Say $_ }
    } finally { Note "DONE $($slotName): handslab.ps1 $Round render" }
    $nPng = PngCount
    Say "rendered $nPng images"
    if ($nPng -gt 0) { break }
  }
  if ($nPng -eq 0) { throw "the render produced no images twice (see $($mhcfg.logs)/render_hl_$Round*.log)" }
}
if (-not $SkipEncode) {
  Say "encode + review page"
  & $mhcfg.python "$here/hl_encode.py" $out | ForEach-Object { Say $_ }
}
Say "outputs in $out (review page $out/index.html)"
} finally {
  $lock.Close()
}
