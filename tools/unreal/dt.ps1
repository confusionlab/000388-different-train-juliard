# Different Trains / Unreal: one entry point for export, build and render.
#   powershell -File tools/unreal/dt.ps1 export  [-Work T:/dt-work/quartet3d/perf] [-Clip procplay]   Blender: coach + players -> T:/unreal/src, audio, small textures
#                                                     (-Clip: export <player>_<clip> instead of <player>_human, e.g. the procedural bake)
#   powershell -File tools/unreal/dt.ps1 build   [-Stages import,materials,scene,sequences]
#      + the MetaHuman cellist (round 4): whenever the stages include scene or sequences (or name `metahuman`) and the project has
#        Content/MH/built, tools/unreal/metahuman/ue_mh_scene.py + ue_cloth.py (scene) run afterwards in the editor (mh.ps1 -Project):
#        she replaces the old cellist (who keeps only cello and bow), garments + face + body in SEQ_MH_cellist, subsequenced into every
#        SEQ_*, all riding CoachRig. -NoMetaHuman skips it. Assets: tools/unreal/metahuman/port_main.py (docs/UNREAL.md).
#   powershell -File tools/unreal/dt.ps1 shaders                                        compile all materials (run after `build` when materials changed)
#   powershell -File tools/unreal/dt.ps1 render  -Jobs "Warm:Default:still,Noir:Close:still,Warm:Default:clip" [-Quality review|final|pathtraced] [-Res 1920x1080] [-Detach]
# Logs: T:/unreal/logs. Everything is resumable: rerun the same command.
param(
  [Parameter(Position = 0)][string]$Cmd = "build",
  [string]$Stages = "import,materials,scene,sequences",
  [string]$Work = "T:/dt-work/quartet3d/perf",
  [string]$Jobs = "Warm:Default:still",
  [string]$Quality = "review",
  [string]$Res = "1920x1080",
  [string]$Only = "",
  [string]$Clip = "",
  [switch]$NoMetaHuman,
  [switch]$Detach
)
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path) -replace '\\', '/'   # forward slashes: the commandlet unescapes "\t", "\0"
$repo = Split-Path -Parent (Split-Path -Parent $here)
$cfg = Get-Content "$here/dt_config.json" -Raw | ConvertFrom-Json
$ue = Join-Path $cfg.engine "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
$logs = "T:/unreal/logs"
New-Item -ItemType Directory -Force $logs, $cfg.src, $cfg.renders | Out-Null
function Run($exe, $argList, $log) {   # native call with stdout + stderr in a log (stderr text must not become a PowerShell error)
  $q = ($argList | ForEach-Object { if ($_ -match '\s' -and $_ -notmatch '^".*"$' -and $_ -notmatch '="') { '"' + $_ + '"' } else { $_ } }) -join ' '
  $p = Start-Process -FilePath $exe -ArgumentList $q -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
  $null = $p.Handle; $p.WaitForExit()   # not -Wait: that also waits for helper processes the engine leaves behind (UnrealTraceServer)
  return $p.ExitCode
}
function Note($s) { Add-Content -Encoding utf8 "T:/unreal/PROGRESS.md" ("- {0} {1}" -f (Get-Date -Format "MM-dd HH:mm"), $s) }

if ($Cmd -eq "export") {
  if ($Only -eq "" -or $Only -eq "coach") {
    $rc = Run $cfg.blender @("--background", "--factory-startup", "--python", "$here/blender_export_coach.py", "--", "--out", "$($cfg.src)/coach") "$logs/export_coach.log"
    if ($rc -ne 0) { throw "coach export failed, see $logs/export_coach.log" }
  }
  if ($Only -eq "" -or $Only -eq "players") {
    $pargs = @("--background", "--factory-startup", "--python", "$here/blender_export_players.py", "--", "--work", $Work, "--out", "$($cfg.src)/players")
    if ($Clip -ne "") { $pargs += @("--clip", $Clip) }
    $rc = Run $cfg.blender $pargs "$logs/export_players.log"
    if ($rc -ne 0) { throw "players export failed, see $logs/export_players.log" }
    $audio = Join-Path $repo $cfg.audio_source
    $seg = Join-Path $Work "seg/audio.wav"
    New-Item -ItemType Directory -Force "$($cfg.src)/audio" | Out-Null
    $in = $audio; if (($Work -notmatch "quartet3d/perf$") -and (Test-Path $seg)) { $in = $seg }
    & ffmpeg -y -v error -i $in -ar 48000 -ac 2 -c:a pcm_s16le "$($cfg.src)/audio/quartet.wav"
  }
  if ($Only -eq "" -or $Only -eq "textures") { & $cfg.python "$here/prep_textures.py" --out "$($cfg.src)/gen" }
  Note "export done ($Work)"
}
elseif ($Cmd -eq "build") {
  $st = $Stages.Split(",") | Where-Object { $_ }
  $hasMH = Test-Path (Join-Path (Split-Path -Parent $cfg.project) "Content/MH/built")
  $doMH = (-not $NoMetaHuman) -and $hasMH -and (($st -contains "metahuman") -or ($st -contains "scene") -or ($st -contains "sequences"))
  $env:DT_STAGES = ($st | Where-Object { $_ -ne "metahuman" }) -join ","
  if ($env:DT_STAGES) {
    $log = "$logs/build_ue.log"
    Run $ue @($cfg.project, "-run=pythonscript", "-script=`"$here/ue_build.py`"", "-unattended", "-nullrhi", "-nosplash") $log | Out-Null
    $tail = Get-Content $cfg.log -Tail 400 | Select-String "===|BUILD|FAILED|Traceback|Error" | Select-Object -Last 30
    $tail | ForEach-Object { $_.Line }
  }
  if ($doMH) {
    # the MetaHuman cellist (assets ported by tools/unreal/metahuman/port_main.py): actor + SEQ_MH_cellist, then the garment caches
    # + the other players' MetaHumans when ported (Content/MH/built/MHC_<p>): carriage variant BP_MHC_<p>_Clothed, head accessory if any
    $mhps = "$here/metahuman/mh.ps1"
    $mhBuilt = Join-Path (Split-Path -Parent $cfg.project) "Content/MH/built"
    $mhPlayers = @(@{p = "cellist"; set = "MH_SKIN=mh;MH_HAT=1" }, @{p = "violin_right"; set = "MH_SKIN=clothed;MH_HAT=0" },
                   @{p = "violin_left"; set = "MH_SKIN=clothed;MH_HAT=0" }, @{p = "viola_right"; set = "MH_SKIN=clothed;MH_HAT=1" })
    foreach ($m in $mhPlayers) {
      if (-not (Test-Path (Join-Path $mhBuilt "MHC_$($m.p)"))) { continue }
      & powershell -NoProfile -ExecutionPolicy Bypass -File $mhps ue_mh_scene.py -Project $cfg.project -Timeout 900 -Set "DT_SRC=$($cfg.src);MH_PLAYER=$($m.p);$($m.set)"
      & powershell -NoProfile -ExecutionPolicy Bypass -File $mhps ue_cloth.py -Project $cfg.project -Timeout 900 -Set "DT_SRC=$($cfg.src);MH_PLAYER=$($m.p);MH_CLOTH_STEPS=scene"
    }
    $mhl = Get-Content "T:/unreal/metahuman/logs/mh.log" -Tail 200 | Select-String "SCENE (OK|FAILED)|CLOTH (OK|FAILED)|train motion:" | Select-Object -Last 12
    $mhl | ForEach-Object { $_.Line }
  }
  Note "build stages $Stages : $((Get-Content $cfg.log -Tail 1))$(if ($doMH) { ' + MetaHuman players' })"
}
elseif ($Cmd -eq "shaders") {
  # compile every material into the derived data cache (the -game render does not wait for shaders) and list materials that fail
  Run $ue @($cfg.project, "-run=DerivedDataCache", "-fill", "-projectonly", "-unattended", "-nosplash") "$logs/ddc.log" | Out-Null
  $bad = Select-String -Path "$logs/ddc.log" -Pattern "Failed to compile Material" -Context 0, 2 | Select-Object -First 10
  if ($bad) { $bad | ForEach-Object { $_.Line; $_.Context.PostContext } } else { "all materials compiled" }
  Note "shader cache filled"
}
elseif ($Cmd -eq "render") {
  $env:DT_JOBS = $Jobs; $env:DT_QUALITY = $Quality; $env:DT_RES = $Res
  Run $ue @($cfg.project, "-run=pythonscript", "-script=`"$here/ue_render_queue.py`"", "-unattended", "-nullrhi", "-nosplash") "$logs/render_queue.log" | Out-Null
  $q = (Get-Content "$($cfg.src)/render_queue.txt" -Raw).Trim()
  if (-not $q) { throw "no render queue written, see $logs/render_queue.log" }
  $stamp = Get-Date -Format "MMdd_HHmmss"
  $rx, $ry = $Res.Split("x")
  $args = @("`"$($cfg.project)`"", "/Game/DT/Maps/DT_Main", "-game", "-MoviePipelineConfig=`"$q`"", "-windowed", "-resx=$rx", "-resy=$ry",
            "-RenderOffscreen", "-unattended", "-nosplash", "-notexturestreaming", "-log", "-abslog=`"$logs/render_$stamp.log`"")
  Note "render start: $Jobs ($Quality, $Res) -> log render_$stamp.log"
  if ($Detach) {
    Start-Process -FilePath $ue -ArgumentList $args -WindowStyle Hidden
    "detached; log $logs/render_$stamp.log"
  } else {
    # hold the shared GPU lock while rendering (the capture / look-dev pipelines take the same lock)
    $largs = @("`"$here/gpu_run.py`"", "`"$($cfg.gpu_lock)`"", "`"$ue`"") + $args
    $p = Start-Process -FilePath $cfg.python -ArgumentList $largs -WindowStyle Hidden -PassThru
    $null = $p.Handle; $p.WaitForExit()
    "render exit code $($p.ExitCode); log $logs/render_$stamp.log"
    Note "render finished (exit $($p.ExitCode)): $Jobs"
  }
}
elseif ($Cmd -eq "encode") {
  # PNG frames of rendered clips -> H.264 with the matching piece of the audio:  dt.ps1 encode -Jobs "Warm:Default,Noir:Default" [-Quality review]
  foreach ($j in $Jobs.Split(",")) {
    $look, $cam = $j.Split(":")
    $tag = ""; if ($Quality -ne "review") { $tag = "_$Quality" }
    $dir = "$($cfg.renders)/$look/clip_$cam$tag"
    $first = (Get-ChildItem $dir -Filter "*.png" | Sort-Object Name | Select-Object -First 1).Name
    $n = [int]($first.Split(".")[-2])
    $t = "{0:F4}" -f ($n * 1001 / 30000)
    $count = (Get-ChildItem $dir -Filter "*.png").Count
    $d = "{0:F4}" -f ($count * 1001 / 30000)
    $out = "$($cfg.renders)/$look/${look}_${cam}_clip$tag.mp4"
    & ffmpeg -y -v error -framerate 30000/1001 -start_number $n -i "$dir/SEQ_${look}_${cam}.%04d.png" -ss $t -t $d -i "$($cfg.src)/audio/quartet.wav" `
      -c:v libx264 -crf 14 -preset slow -pix_fmt yuv420p -c:a aac -b:a 192k -shortest $out
    "$out ($count frames)"
  }
}
else { throw "unknown command $Cmd" }
