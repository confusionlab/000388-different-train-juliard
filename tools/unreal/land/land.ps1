# The land outside the train: run one tools/unreal/land/land_*.py script in a hidden Unreal editor (same watchdog / GPU lock as mh.ps1).
#   powershell -ExecutionPolicy Bypass -File tools/unreal/land/land.ps1 <land_script.py> [-Project lab|mh|<.uproject>] [-Cmd] [-NoGpu] [-Set "K=V;K2=V2"] [-Timeout s]
# -Project: lab (default) = C:\Users\Kiha Ahn\Unreal\DT_LandLab (the landscape lab, a copy of the MH project's /Game/DT), mh = DifferentTrains_MH
#   (claim the MH slot in T:\unreal\musician\PROGRESS.md first). -Cmd: commandlet (-nullrhi, asset work only). Logs: T:/unreal/musician/landscape/logs/<script>.log
param([Parameter(Position = 0)][string]$Script, [string]$Project = "lab", [switch]$Cmd, [switch]$NoGpu, [string]$Set = "", [int]$Timeout = 2400, [int]$MaxLogMB = 300, [string]$Extra = "")
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path).Replace([char]92, [char]47)
$mhc = Get-Content "$here/../metahuman/mh_config.json" -Raw | ConvertFrom-Json
$proj = switch ($Project) { "lab" { "C:/Users/Kiha Ahn/Unreal/DT_LandLab/DT_LandLab.uproject" } "mh" { $mhc.project } default { $Project } }
$logs = "T:/unreal/musician/landscape/logs"; New-Item -ItemType Directory -Force $logs | Out-Null
foreach ($kv in $Set.Split(";")) { if ($kv -match "^(\w+)=(.*)$") { Set-Item "env:$($Matches[1])" $Matches[2] } }
$env:LAND_PROJECT = $proj
$name = [IO.Path]::GetFileNameWithoutExtension($Script)
$log = "$logs/$name.log"
$common = @("-unattended", "-nosplash", "-nopause", "-abslog=`"$log`"")
if ($Cmd) {
  $ue = Join-Path $mhc.engine "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
  $a = @("`"$proj`"", "-run=pythonscript", "-script=`"$here/$Script`"", "-nullrhi") + $common
} else {
  $ue = Join-Path $mhc.engine "Engine/Binaries/Win64/UnrealEditor.exe"
  $a = @("`"$proj`"", "-ExecutePythonScript=`"$here/$Script`"", "-RenderOffscreen", "-NoLiveCoding", "-NoSound") + $common
  if ($NoGpu) { $a += "-nullrhi" }
}
if ($Extra) { $a += $Extra }
$lock = if (-not $Cmd -and -not $NoGpu) { @("--lock", "`"$($mhc.gpu_lock)`"") } else { @() }
if (Test-Path $log) { Remove-Item $log -Force -ErrorAction SilentlyContinue }
$a = @("`"$here/../metahuman/ue_watch.py`"", "--log", "`"$log`"", "--timeout", $Timeout, "--max-mb", $MaxLogMB) + $lock + @("--", "`"$ue`"") + $a
$p = Start-Process -FilePath $mhc.python -ArgumentList ($a -join ' ') -WindowStyle Hidden -PassThru
$p.WaitForExit()
"exit $($p.ExitCode); log $log"
Select-String -Path "$logs/land.log" -Pattern "." -ErrorAction SilentlyContinue | Select-Object -Last 8 | ForEach-Object { $_.Line }
