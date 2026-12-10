# MetaHuman pilot: run one of the ue_*.py scripts of this folder inside the DifferentTrains_MH project.
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/mh.ps1 <script.py> [-Cmd] [-NoGpu] [-Detach] [-Set "KEY=VAL;KEY2=VAL2"]
# Default: the full editor, hidden (UnrealEditor.exe -ExecutePythonScript -RenderOffscreen), under the shared GPU lock. Several MetaHuman
#   calls need Slate (notifications) and a GPU (texture synthesis, bakes), so the commandlet crashes on them.
# -Cmd: the commandlet (UnrealEditor-Cmd -run=pythonscript -nullrhi), for quick scripts that only touch assets. -NoGpu: editor with -nullrhi.
# -NoLock: GPU editor run WITHOUT the shared gpu.lock - only for short non-render asset work (body, conform, rig, assembly, exports) while a
#   long render holds the lock; never for renders or bakes.
# -Set: environment variables for the script. Logs: T:/unreal/metahuman/logs/<script>.log (engine) and mh.log (our own lines).
# Every run goes through ue_watch.py: -Timeout seconds (default 1800) and a log cap -MaxLogMB (default 200) kill the process tree.
param([Parameter(Position = 0)][string]$Script, [switch]$Cmd, [switch]$NoGpu, [switch]$NoLock, [switch]$Detach, [string]$Set = "", [string]$Extra = "", [string]$Project = "", [int]$Timeout = 1800, [int]$MaxLogMB = 200)
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path).Replace([char]92, [char]47)
$cfg = Get-Content "$here/mh_config.json" -Raw | ConvertFrom-Json
# -Project main = the main project DifferentTrains (../dt_config.json "project"; the ported MetaHuman, round 4 task 6), or a .uproject path
if ($Project -eq "main") { $Project = (Get-Content "$here/../dt_config.json" -Raw | ConvertFrom-Json).project }
if ($Project) { $cfg.project = $Project }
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
$exe = $cfg.python
$lock = if (-not $Cmd -and -not $NoGpu -and -not $NoLock) { @("--lock", "`"$($cfg.gpu_lock)`"") } else { @() }
if (Test-Path $log) { Remove-Item $log -Force -ErrorAction SilentlyContinue }
$a = @("`"$here/ue_watch.py`"", "--log", "`"$log`"", "--timeout", $Timeout, "--max-mb", $MaxLogMB) + $lock + @("--", "`"$ue`"") + $a
if ($Detach) { Start-Process -FilePath $exe -ArgumentList ($a -join ' ') -WindowStyle Hidden; "detached; log $log"; exit 0 }
$p = Start-Process -FilePath $exe -ArgumentList ($a -join ' ') -WindowStyle Hidden -PassThru
$p.WaitForExit()
"exit $($p.ExitCode); log $log"
