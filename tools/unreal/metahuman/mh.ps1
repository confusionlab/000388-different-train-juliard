# MetaHuman pilot: run one of the ue_*.py scripts of this folder inside the DifferentTrains_MH project.
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/mh.ps1 <script.py> [-Cmd] [-NoGpu] [-Detach] [-Set "KEY=VAL;KEY2=VAL2"]
# Default: the full editor, hidden (UnrealEditor.exe -ExecutePythonScript -RenderOffscreen), under the shared GPU lock. Several MetaHuman
#   calls need Slate (notifications) and a GPU (texture synthesis, bakes), so the commandlet crashes on them.
# -Cmd: the commandlet (UnrealEditor-Cmd -run=pythonscript -nullrhi), for quick scripts that only touch assets. -NoGpu: editor with -nullrhi.
# -Set: environment variables for the script. Logs: T:/unreal/metahuman/logs/<script>.log (engine) and mh.log (our own lines).
param([Parameter(Position = 0)][string]$Script, [switch]$Cmd, [switch]$NoGpu, [switch]$Detach, [string]$Set = "", [string]$Extra = "")
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path).Replace([char]92, [char]47)
$cfg = Get-Content "$here/mh_config.json" -Raw | ConvertFrom-Json
New-Item -ItemType Directory -Force $cfg.logs | Out-Null
foreach ($kv in $Set.Split(";")) { if ($kv -match "^(\w+)=(.*)$") { Set-Item "env:$($Matches[1])" $Matches[2] } }
$name = [IO.Path]::GetFileNameWithoutExtension($Script)
$log = "$($cfg.logs)/$name.log"
$common = @("-unattended", "-nosplash", "-nopause", "-abslog=`"$log`"")
if ($Cmd) {
  $ue = Join-Path $cfg.engine "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
  $a = @("`"$($cfg.project)`"", "-run=pythonscript", "-script=`"$here/$Script`"", "-nullrhi") + $common
} else {
  $ue = Join-Path $cfg.engine "Engine/Binaries/Win64/UnrealEditor.exe"
  $a = @("`"$($cfg.project)`"", "-ExecutePythonScript=`"$here/$Script`"", "-RenderOffscreen", "-NoLiveCoding", "-NoSound") + $common
  if ($NoGpu) { $a += "-nullrhi" }
}
if ($Extra) { $a += $Extra }
$exe = $ue
if (-not $Cmd -and -not $NoGpu) { $exe = $cfg.python; $a = @("`"$here/../gpu_run.py`"", "`"$($cfg.gpu_lock)`"", "`"$ue`"") + $a }
if ($Detach) { Start-Process -FilePath $exe -ArgumentList ($a -join ' ') -WindowStyle Hidden; "detached; log $log"; exit 0 }
$p = Start-Process -FilePath $exe -ArgumentList ($a -join ' ') -WindowStyle Hidden -PassThru
$p.WaitForExit()
"exit $($p.ExitCode); log $log"
