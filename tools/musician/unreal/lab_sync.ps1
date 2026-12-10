# Keep the separate hands-lab project (handslab_lab.json) in step with DifferentTrains_MH: run it after [characters] / [instrument] change
# MetaHumans, garments, instruments or materials in the MH project (handslab.ps1 -Project lab runs it itself when the MH project changed
# since the last sync).
#   powershell -ExecutionPolicy Bypass -File tools/musician/unreal/lab_sync.ps1 [-Force] [-DryRun] [-NoWait]
# -NoWait: if a project is open, skip this sync (the lab keeps its last synced state) instead of waiting - handslab.ps1 uses it
# "mirror" folders are made identical to the MH project (robocopy /MIR: the lab never writes there); "update" folders only get newer files
# (robocopy /E /XO, nothing deleted). The lab's own generated assets (/Game/Musician/Anim, Seq, Render, Maps) are never touched.
# Waits while an Unreal process has either project open (a half-saved package must not be copied). Log: T:/unreal/musician/unreal/logs/lab_sync.log
param([switch]$Force, [switch]$DryRun, [switch]$NoWait, [int]$WaitMinutes = 60)
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path)
$cfg = Get-Content "$here/handslab_lab.json" -Raw | ConvertFrom-Json
$src = $cfg.source.Replace("/", "\"); $dst = (Split-Path -Parent $cfg.project).Replace("/", "\")
$logf = "T:\unreal\musician\unreal\logs\lab_sync.log"; $stamp = "$dst\.lab_sync_stamp"
function Say($s) { $l = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $s"; Write-Output $l; [IO.File]::AppendAllText($logf, "$l`r`n") }
$srcName = [IO.Path]::GetFileName($src); $dstName = [IO.Path]::GetFileNameWithoutExtension($cfg.project)
function Busy { @(Get-CimInstance Win32_Process -Filter "Name like 'UnrealEditor%'" | Where-Object { $_.CommandLine -match [regex]::Escape($srcName) -or $_.CommandLine -match [regex]::Escape($dstName) }).Count -gt 0 }
# changed since the last sync? (newest file time in the synced folders vs the stamp)
$last = if (Test-Path $stamp) { (Get-Item $stamp).LastWriteTime } else { [datetime]::MinValue }
$dirs = @($cfg.mirror) + @($cfg.update)
$newest = ($dirs | ForEach-Object { Get-ChildItem "$src\$($_.Replace('/', '\'))" -Recurse -File -ErrorAction SilentlyContinue } | Measure-Object LastWriteTime -Maximum).Maximum
if (-not $Force -and $newest -and $newest -le $last) { Say "lab in sync (MH project unchanged since $last)"; exit 0 }
$t0 = Get-Date
while (Busy) {
  if ($NoWait) { Say "an Unreal process has the MH or the lab project open: sync skipped, the lab keeps its last synced state"; exit 0 }
  if (((Get-Date) - $t0).TotalMinutes -gt $WaitMinutes) { throw "an Unreal process kept a project open for $WaitMinutes min" }
  Say "an Unreal process has the MH or the lab project open, waiting"; Start-Sleep 20
}
$t = Get-Date
$common = @("/R:2", "/W:2", "/MT:16", "/NP", "/NDL", "/NJH")
if ($DryRun) { $common += "/L" }
foreach ($d in $cfg.mirror) { $w = $d.Replace("/", "\"); robocopy "$src\$w" "$dst\$w" /MIR @common | Select-String -Pattern "^\s+(Files|Bytes) :" | ForEach-Object { Say "mirror $d $($_.Line.Trim())" } }
foreach ($d in $cfg.update) { $w = $d.Replace("/", "\"); robocopy "$src\$w" "$dst\$w" /E /XO @common | Select-String -Pattern "^\s+(Files|Bytes) :" | ForEach-Object { Say "update $d $($_.Line.Trim())" } }
if (-not $DryRun) { [IO.File]::WriteAllText($stamp, (Get-Date -Format s)); (Get-Item $stamp).LastWriteTime = $t }
Say "sync done in $([int]((Get-Date) - $t).TotalSeconds) s$(if ($DryRun) { ' (dry run)' })"
