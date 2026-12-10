# Render the queue written by a ue_*.py script (T:/unreal/metahuman/render_queue.txt) with the -game Movie Render Queue run, under the GPU lock.
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/mh_render.ps1 [-Map /Game/MH/Maps/MH_Studio] [-Res 1100x1466] [-Shaders] [-Detach]
# -Shaders: first fill the derived data cache (compiles every material; needed after new materials, or the -game run draws grey defaults).
# Watchdog (ue_watch.py): -Timeout seconds (default 3600), -MaxLogMB (default 200). -Extra: more engine arguments. -Stamp: log name. -Queue: queue file.
param([string]$Map = "/Game/MH/Maps/MH_Studio", [string]$Res = "1920x1080", [switch]$Shaders, [switch]$Detach, [int]$Timeout = 3600, [int]$MaxLogMB = 200, [string]$Extra = "", [string]$Project = "", [string]$Stamp = "", [string]$Queue = "")
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path).Replace([char]92, [char]47)
$cfg = Get-Content "$here/mh_config.json" -Raw | ConvertFrom-Json
# -Project main = the main project DifferentTrains (../dt_config.json "project"; the ported MetaHuman, round 4 task 6), or a .uproject path
if ($Project -eq "main") { $Project = (Get-Content "$here/../dt_config.json" -Raw | ConvertFrom-Json).project }
if ($Project) { $cfg.project = $Project }
$ue = Join-Path $cfg.engine "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
if ($Shaders) {
  $p = Start-Process -FilePath $cfg.python -ArgumentList "`"$here/ue_watch.py`" --log `"$($cfg.logs)/ddc.log`" --timeout 3600 --max-mb 400 -- `"$ue`" `"$($cfg.project)`" -run=DerivedDataCache -fill -projectonly -unattended -nosplash -abslog=`"$($cfg.logs)/ddc.log`"" -WindowStyle Hidden -PassThru
  $p.WaitForExit(); "shader cache filled (exit $($p.ExitCode))"
}
# -Queue: a file holding the queue asset path (default <work>/render_queue.txt; the hands lab writes its own, tools/musician/unreal)
$qf = if ($Queue) { $Queue } else { "$($cfg.work)/render_queue.txt" }
$q = (Get-Content $qf -Raw).Trim()
$stamp = if ($Stamp) { $Stamp } else { Get-Date -Format "MMdd_HHmmss" }
$rx, $ry = $Res.Split("x")
$rlog = "$($cfg.logs)/render_$stamp.log"
$a = @("`"$here/ue_watch.py`"", "--log", "`"$rlog`"", "--timeout", $Timeout, "--max-mb", $MaxLogMB, "--lock", "`"$($cfg.gpu_lock)`"", "--", "`"$ue`"", "`"$($cfg.project)`"", $Map, "-game", "-MoviePipelineConfig=`"$q`"", "-windowed", "-resx=$rx", "-resy=$ry",
       "-RenderOffscreen", "-unattended", "-nosplash", "-notexturestreaming", "-NoSound", "-log", "-abslog=`"$rlog`"")
if ($Extra) { $a += $Extra }
if ($Detach) { Start-Process -FilePath $cfg.python -ArgumentList ($a -join ' ') -WindowStyle Hidden; "detached; log $rlog"; exit 0 }
$p = Start-Process -FilePath $cfg.python -ArgumentList ($a -join ' ') -WindowStyle Hidden -PassThru
$p.WaitForExit()
"render exit $($p.ExitCode); log $rlog"
