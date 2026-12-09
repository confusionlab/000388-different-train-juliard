# Render the queue written by a ue_*.py script (T:/unreal/metahuman/render_queue.txt) with the -game Movie Render Queue run, under the GPU lock.
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/mh_render.ps1 [-Map /Game/MH/Maps/MH_Studio] [-Res 1100x1466] [-Shaders] [-Detach]
# -Shaders: first fill the derived data cache (compiles every material; needed after new materials, or the -game run draws grey defaults).
param([string]$Map = "/Game/MH/Maps/MH_Studio", [string]$Res = "1920x1080", [switch]$Shaders, [switch]$Detach)
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path).Replace([char]92, [char]47)
$cfg = Get-Content "$here/mh_config.json" -Raw | ConvertFrom-Json
$ue = Join-Path $cfg.engine "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
if ($Shaders) {
  $p = Start-Process -FilePath $ue -ArgumentList "`"$($cfg.project)`" -run=DerivedDataCache -fill -projectonly -unattended -nosplash -abslog=`"$($cfg.logs)/ddc.log`"" -WindowStyle Hidden -PassThru
  $p.WaitForExit(); "shader cache filled (exit $($p.ExitCode))"
}
$q = (Get-Content "$($cfg.work)/render_queue.txt" -Raw).Trim()
$stamp = Get-Date -Format "MMdd_HHmmss"
$rx, $ry = $Res.Split("x")
$a = @("`"$here/../gpu_run.py`"", "`"$($cfg.gpu_lock)`"", "`"$ue`"", "`"$($cfg.project)`"", $Map, "-game", "-MoviePipelineConfig=`"$q`"", "-windowed", "-resx=$rx", "-resy=$ry",
       "-RenderOffscreen", "-unattended", "-nosplash", "-notexturestreaming", "-NoSound", "-log", "-abslog=`"$($cfg.logs)/render_$stamp.log`"")
if ($Detach) { Start-Process -FilePath $cfg.python -ArgumentList ($a -join ' ') -WindowStyle Hidden; "detached; log $($cfg.logs)/render_$stamp.log"; exit 0 }
$p = Start-Process -FilePath $cfg.python -ArgumentList ($a -join ' ') -WindowStyle Hidden -PassThru
$p.WaitForExit()
"render exit $($p.ExitCode); log $($cfg.logs)/render_$stamp.log"
